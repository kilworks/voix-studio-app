"""Build Voix Studio for Windows, from a clean checkout, into a folder ready to hand over.

    python scripts/build_windows.py --gpu-python <venv with CUDA torch>/python.exe \
        --cpu-python <venv with CPU torch>/python.exe --gpl-sources gpl-sources-0.7.3.tar.gz \
        --out <folder> --models <downloaded models> [--work <folder for caches>] [--jobs <steps at once>] \
        [--priority-low] [--starter-voices <folder>]

Both venvs need backend/requirements.txt, requirements-nodeps.txt and pyinstaller. Bun, Rust and git
must be on the PATH. Produces the NSIS installer, the GPU pack the installer's app accepts (pinned by
sha256), the licences, the sources of the exact commit and a short read-me in French and English.

The two engines, the small MCP program and the application are built side by side, each in its own folder of --work
with its own log (<work>/logs). The graphics pack follows its engine; the installer, which holds everything else,
comes last. Without --gpu-python there is no graphics pack: the application says it runs on the processor and accepts
no graphics engine. A step that fails, or less than 2 GB of free memory, stops everything. An engine is kept for the
next run only if the commit, its Python and the voice encoder are the same (parallel_build.py). To rebuild everything:
another --work, or delete it.

Everything is prepared and checked in a folder inside --out, then takes the place of the last delivery at once: a build
that fails leaves that one as it was, or nothing. Only files this script put in --out are ever removed.
"""

import argparse
import atexit
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import parallel_build as build
import starter_voices
from parallel_build import say

SRC = Path(__file__).resolve().parent.parent
TARGET = "x86_64-pc-windows-msvc"
PACK, PRINTS = "Voix.Studio_starter-voices.zip", "starter-voices.sha256.txt"
PIECE = 1_800_000_000  # bytes; GitHub refuses a release file of 2 GiB or more

parser = argparse.ArgumentParser()
parser.add_argument("--gpu-python", type=Path, help="without it: processor only, no graphics pack")
parser.add_argument("--cpu-python", required=True, type=Path)
parser.add_argument("--gpl-sources", required=True, type=Path)
parser.add_argument("--out", required=True, type=Path)
parser.add_argument("--models", required=True, type=Path, help="folder with the downloaded models, for the last trial")
parser.add_argument("--work", type=Path, default=SRC / "build-work")
parser.add_argument("--jobs", type=int, default=build.default_jobs(build.memory_gb()),
                    help="steps at once: 1, 2 or 4 according to the memory of this PC (here %(default)s)")
parser.add_argument("--priority-low", action="store_true", help="every core, but after the programs in use")
parser.add_argument("--starter-voices", type=Path, help="folder made by starter_voices.py clean; without it: no voice included")
args = parser.parse_args()
if args.jobs < 1:
    parser.error("--jobs starts at 1")
args.out, args.work = args.out.resolve(), args.work.resolve()  # the steps do not run from here
threads = os.cpu_count()

if args.priority_low:  # inherited by every compiler
    kernel = ctypes.windll.kernel32
    # below normal, not idle: idle also slows the disk, the server archive then took five times longer
    kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), 0x4000)

if args.out.is_relative_to(SRC) and subprocess.run(["git", "check-ignore", "-q", str(args.out)], cwd=SRC).returncode:
    parser.error("--out inside the repository would count as a modified source: choose a folder elsewhere")
args.out.mkdir(parents=True, exist_ok=True)
ready = args.out / "voix-studio-in-progress"
for left, what in ((args.out / build.PREVIOUS, "the delivery before it"), (ready, "a build that was not finished")):
    if left.exists():
        raise SystemExit(f"The last run was interrupted, {left} may hold files of {what}: "
                         "look at them, move them or delete them, then run it again.")
ready.mkdir()
atexit.register(shutil.rmtree, ready, ignore_errors=True)


def environment(name):
    """Two PyInstaller at once would empty each other's cache and temporary files."""
    own = args.work / name
    for folder in (own / "tmp", own / "pyi", args.work / "cargo", args.work / "target"):
        folder.mkdir(parents=True, exist_ok=True)
    return dict(os.environ, TEMP=str(own / "tmp"), TMP=str(own / "tmp"), PYINSTALLER_CONFIG_DIR=str(own / "pyi"),
                CARGO_HOME=str(args.work / "cargo"), CARGO_TARGET_DIR=str(args.work / "target"),
                CARGO_BUILD_JOBS=str(min(threads, max(2, int(build.memory_gb(free=True))))), KMP_AFFINITY="disabled",
                PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", CUDA_VISIBLE_DEVICES="-1")


env = environment("common")


def run(command, cwd):
    say("===", " ".join(map(str, command)))
    # without a window, what it prints is lost unless it is given where to print
    subprocess.run(list(map(str, command)), cwd=cwd, env=env, check=True, creationflags=build.NO_WINDOW,
                   stdout=sys.stdout, stderr=sys.stderr)


def git(*words):
    return subprocess.run(["git", *words], cwd=SRC, env=env, capture_output=True, text=True, check=True).stdout.strip()


BINARIES = SRC / "tauri/src-tauri/binaries"
GPU, CPU, SHIM = (args.work / name for name in ("graphics-engine", "processor-server", "mcp-program"))
gpu_engine = GPU / "dist/voix-studio-server-cuda"
target = args.work / "target/release"

def modified():
    """By content: Cargo writes tracked schemas again with other line ends, which git status calls a change."""
    return git("diff", head, "--name-only") + git("ls-files", "--others", "--exclude-standard")


head = git("rev-parse", "HEAD")
dirty = modified()
say("commit", head, "| modified files before the build:", repr(dirty))
if dirty:
    raise SystemExit("Commit first: the sources handed over must be the ones compiled.")

# A pack built with another torch installs fine and then refuses cards the table promises (RTX 50 with cu126).
pack_rule = json.loads((SRC / "backend/hardware_rules.json").read_text(encoding="utf-8"))["packs"]["cu128"]
found = args.gpu_python and json.loads(subprocess.run(
    [args.gpu_python, "-c", "import json, torch; print(json.dumps([torch.__version__, torch._C._cuda_getArchFlags().split()]))"],
    env=env, capture_output=True, text=True, check=True).stdout)
if args.gpu_python and found != [pack_rule["torch"], pack_rule["architectures"]]:
    raise SystemExit(f"--gpu-python has {found}, backend/hardware_rules.json promises {pack_rule}")
# found out now, not when the step that writes the file fails
replaced = [file for folder, names in ((args.out, "*"), (BINARIES, "*"), (target, "*.exe"),
                                       (target / "bundle/nsis", "*.exe"),
                                       (GPU / "dist", "**/*"), (CPU / "dist", "**/*"), (SHIM / "dist", "**/*"))
            for file in folder.glob(names) if file.is_file()]
if busy := build.held(replaced):
    raise SystemExit("Another program has these files open, close it first:\n" + "\n".join(map(str, busy)))

voices = starter_voices.check(args.starter_voices) if args.starter_voices else {}
say(f"included voices: {len(voices)}" if voices else
    "included voices: none. The application works the same, people add their own (--starter-voices, see VOICES.md)")
build.delivered(args.out)  # refuses a folder with files it could not replace


def refuse_changes():
    if changed := modified():
        raise SystemExit(f"BUILD REFUSED: sources modified during the build: {changed!r}. Nothing was delivered.")


# exact versions, or a build made another day takes the latest torch and ships a server that cannot load a model
pins = [l for l in (SRC / "scripts/cpu-torch.txt").read_text(encoding="utf-8").split() if "==" in l]
run([args.cpu_python, "-c", "import importlib.metadata as m, sys; "
     "wrong = [p for p in sys.argv[1:] if m.version(p.split('==')[0]) != p.split('==')[1]]; "
     "sys.exit('install scripts/cpu-torch.txt first, wrong: ' + ', '.join(wrong) if wrong else 0)", *pins], SRC)

bun = shutil.which("bun")
run([bun, "install", "--frozen-lockfile", "--ignore-scripts"], SRC)
for folder in ("tauri/src-tauri/gen", "tauri/src-tauri/binaries", "backend/assets"):
    (SRC / folder).mkdir(parents=True, exist_ok=True)
for name in ("Assets.car", "voicebox.icns"):  # macOS assets the Tauri config lists
    (SRC / "tauri/src-tauri/gen" / name).touch()
# the small voice encoder (MIT weights) ships inside the server
run([args.cpu_python, "-c",
     "import shutil,huggingface_hub as h; "
     "shutil.copy2(h.hf_hub_download('ResembleAI/chatterbox','ve.safetensors'),'assets/ve.safetensors')"],
    SRC / "backend")

(SRC / "backend/build_commit.py").write_text(f'COMMIT = "{head}"\n', encoding="utf-8")
for name in ("voix-studio-server", "voicebox-mcp"):  # Tauri wants them to exist; the installer takes the real ones
    (BINARIES / f"{name}-{TARGET}.exe").touch()
PIN = SRC / "tauri/src-tauri/gen/gpu_pack.json"
PIN.write_text("", encoding="utf-8")
pin = {} if args.gpu_python else {"sha256": "", "size": 0, "parts": []}


def engine(folder, python, *options):
    """Build one engine, unless the one of the last run was made from the same things and nobody touched it."""
    def work(step):
        stamp = folder / "made-from.json"
        prefixes = subprocess.run([python, "-c", "import sys; print(sys.prefix); print(sys.base_prefix)"], env=env,
                                  capture_output=True, text=True, check=True, creationflags=build.NO_WINDOW).stdout
        # shortcut: a package installed in place (pip -e) is not looked into, list its folder here if one is ever used
        key = json.dumps([head, options, [build.listing(Path(line)) for line in prefixes.splitlines()],
                          hashlib.sha256((SRC / "backend/assets/ve.safetensors").read_bytes()).hexdigest()])
        if build.kept(stamp, key, folder / "dist"):
            say("kept ", step.name, "(same commit, same Python)")
            return
        stamp.unlink(missing_ok=True)
        step.run([python, "build_binary.py", "--folder", folder, *options], SRC / "backend", environment(folder.name))
        build.keep(stamp, key, folder / "dist")
    return work


def pack(step):
    pin.update(build.write_pack(gpu_engine, ready, "voix-studio-gpu.tar.gz", PIECE, threads, lambda: steps.stopped))
    # the pieces themselves, not the Python they were made from: this is what people download
    step.run([sys.executable, "scripts/check_gpu_pack.py", *sorted(ready.glob("voix-studio-gpu.tar.gz.part*"))], SRC, env)


def tauri(*command, resources=None):
    bundle = {"createUpdaterArtifacts": False} | ({"resources": resources} if resources else {})
    return [bun, "run", "tauri", *command, "--config", json.dumps({"bundle": bundle})]


def installer(step):
    PIN.write_text(json.dumps(pin), encoding="utf-8")
    shutil.copy2(PIN, BINARIES / "gpu_pack.json")  # for the last check, which starts the server from there
    for folder, name in ((CPU, "voix-studio-server"), (SHIM, "voicebox-mcp")):
        shutil.copy2(folder / "dist" / f"{name}.exe", BINARIES / f"{name}-{TARGET}.exe")
    for old in (target / "bundle/nsis").glob("*.exe"):
        old.unlink()
    script = target / "nsis/x64/installer.nsi"
    script.unlink(missing_ok=True)
    # Tauri loses the drive of an absolute path: the voices pass through a folder git ignores, only for this step
    passing = SRC / "tauri/src-tauri/gen" / starter_voices.FOLDER
    shutil.rmtree(passing, ignore_errors=True)
    passing.mkdir()
    try:
        for name, data in voices.items():
            (passing / name).write_bytes(data)
        files = {f"gen/{starter_voices.FOLDER}/{name}": f"{starter_voices.FOLDER}/{name}" for name in voices}
        step.run(tauri("bundle", "--bundles", "nsis", resources=files), SRC / "tauri", env)
    finally:
        shutil.rmtree(passing, ignore_errors=True)
    # without this file the application refuses every graphics engine: no installer rather than that one
    if '"/oname=gpu_pack.json"' not in script.read_text(encoding="utf-8-sig") or json.loads(PIN.read_text(encoding="utf-8")) != pin:
        raise build.Failed("the installer does not hold the gpu_pack.json of this build (tauri.conf.json, resources)")
    written = script.read_text(encoding="utf-8-sig").replace("\\", "/")
    if absent := [name for name in voices if f'"/oname={starter_voices.FOLDER}/{name}"' not in written]:
        raise build.Failed("the installer does not hold these included voices: " + ", ".join(absent))


say("steps at once:", args.jobs, "| cores:", threads, "| logs:", args.work / "logs")
steps = build.Steps(args.jobs, args.work / "logs")
if args.gpu_python:
    steps.add("graphics engine", engine(GPU, args.gpu_python, "--cuda"))
    steps.add("graphics pack", pack, after=["graphics engine"])
steps.add("processor server", engine(CPU, args.cpu_python))
steps.add("application", lambda step: step.run(tauri("build", "--no-bundle"), SRC / "tauri", environment("application")))
steps.add("mcp program", engine(SHIM, args.cpu_python, "--shim"))
steps.add("installer", installer, after=["processor server", "mcp program", "application",
                                         *(["graphics pack"] if args.gpu_python else [])])
steps.run()
refuse_changes()
say("pack", pin["size"], pin["sha256"] or "none: processor only")
setup = next((target / "bundle/nsis").glob("*.exe"))
shutil.copy2(setup, ready / setup.name)
say("installer", setup.name, setup.stat().st_size)
if voices:
    starter_voices.pack(args.starter_voices, ready / PACK)
    starter_voices.write_list(args.starter_voices, ready / PRINTS)

archive = ready / f"voix-studio-sources-{head[:7]}.tar.gz"
git("archive", "--format=tar.gz", "--prefix=voix-studio/", f"--add-virtual-file=voix-studio/BUILD_COMMIT.txt:{head}",
    f"--add-virtual-file=voix-studio/backend/gpu_pack.json:{json.dumps(pin)}", "-o", str(archive), head)
shutil.copy2(SRC / "LICENSE", ready / "LICENSE.txt")
shutil.copy2(SRC / "legal/GPL-3.0.txt", ready / "GPL-3.0.txt")
shutil.copy2(args.gpl_sources, ready / "gpl-sources-0.7.3.tar.gz")
graphics = """2. With an NVIDIA card: also download ALL the voix-studio-gpu.tar.gz.part* files and keep them next to the
   installer (or in Downloads). The application checks them and installs them in one click, on the first
   screen. Then close it and open it again. Do not rename or open them.""" if args.gpu_python else """\
2. The voices are made by the processor. With an NVIDIA card (GTX 900 or newer), one button on the first screen, or
   in Settings, GPU, downloads the official PyTorch from pytorch.org (about 2.8 GB) and uses the card. If the card
   fails, the processor takes over. AMD and Intel cards are not used."""
included = f"""The {len(voices)} included voice profiles are shared with the speakers' agreement for free use. They are not under the
MIT licence of the code: see VOICES.md in the sources.
""" if voices else ""
(ready / "README.txt").write_text(f"""Voix Studio (a modified copy of Voicebox 0.7.3)

1. Run {setup.name}. Windows may say "Windows protected your PC" (unsigned file):
   "More info" then "Run anyway". No administrator rights.
{graphics}
3. The voice model is downloaded on first use (about 4.5 GB). Nothing else leaves the PC.
All audio it makes is synthetic speech: it carries a watermark and the notice.
{included}Licences: LICENSE.txt (MIT), GPL-3.0.txt, sources: {archive.name} and gpl-sources-0.7.3.tar.gz.
Built from commit: {head}
""", encoding="utf-8", newline="\r\n")
last = build.Steps(1, args.work / "logs")  # it loads the models: watched like the rest
last.add("final check", lambda step: step.run(
    [args.cpu_python, "scripts/verify_build.py", head, ready, BINARIES / f"voix-studio-server-{TARGET}.exe",
     gpu_engine / "voix-studio-server-cuda.exe" if args.gpu_python else "none", args.models], SRC, env))
last.run()
print((args.work / "logs/final-check.log").read_text(encoding="utf-8", errors="replace"), flush=True)
refuse_changes()
build.deliver(ready, args.out)
for name in build.delivered(args.out):
    say("delivered", name, (args.out / name).stat().st_size)
say("DONE")
