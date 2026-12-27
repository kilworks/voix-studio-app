"""Build Voix Studio for Windows, from a clean checkout, into a folder ready to hand over.

    python scripts/build_windows.py --gpu-python <venv with CUDA torch>/python.exe \
        --cpu-python <venv with CPU torch>/python.exe --gpl-sources gpl-sources-0.7.3.tar.gz \
        --out <folder> --models <downloaded models> [--work <folder for caches>] [--priority-low]

Both venvs need backend/requirements.txt, requirements-nodeps.txt and pyinstaller. Bun, Rust and git
must be on the PATH. Produces the NSIS installer, the GPU pack the installer's app accepts (pinned by
sha256), the licences, the sources of the exact commit and a short read-me in French and English.
"""

import argparse
import ctypes
import hashlib
import os
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
TARGET = "x86_64-pc-windows-msvc"
PIECE = 1_800_000_000  # bytes; GitHub refuses a release file of 2 GiB or more

parser = argparse.ArgumentParser()
parser.add_argument("--gpu-python", required=True, type=Path)
parser.add_argument("--cpu-python", required=True, type=Path)
parser.add_argument("--gpl-sources", required=True, type=Path)
parser.add_argument("--out", required=True, type=Path)
parser.add_argument("--models", required=True, type=Path, help="folder with the downloaded models, for the last trial")
parser.add_argument("--work", type=Path, default=SRC / "build-work")
parser.add_argument("--priority-low", action="store_true", help="idle priority, 8 threads")
args = parser.parse_args()

if args.priority_low:  # inherited by every compiler
    kernel = ctypes.windll.kernel32
    kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x40)
    kernel.SetProcessAffinityMask(kernel.GetCurrentProcess(), 0xFF)

for name in ("tmp", "pyi", "cargo", "target"):
    (args.work / name).mkdir(parents=True, exist_ok=True)
args.out.mkdir(parents=True, exist_ok=True)
env = dict(os.environ, TEMP=str(args.work / "tmp"), TMP=str(args.work / "tmp"),
           PYINSTALLER_CONFIG_DIR=str(args.work / "pyi"), CARGO_HOME=str(args.work / "cargo"),
           CARGO_TARGET_DIR=str(args.work / "target"), CARGO_BUILD_JOBS="8", KMP_AFFINITY="disabled",
           PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", CUDA_VISIBLE_DEVICES="-1")


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def run(command, cwd):
    say("===", " ".join(map(str, command)))
    subprocess.run(list(map(str, command)), cwd=cwd, env=env, check=True, creationflags=0x08000000)


def git(*words):
    return subprocess.run(["git", *words], cwd=SRC, env=env, capture_output=True, text=True, check=True).stdout.strip()


def sidecar(name):
    shutil.copy2(SRC / "backend/dist" / f"{name}.exe", SRC / "tauri/src-tauri/binaries" / f"{name}-{TARGET}.exe")


head = git("rev-parse", "HEAD")
dirty = git("status", "--porcelain")
say("commit", head, "| modified files before the build:", repr(dirty))
if dirty:
    raise SystemExit("Commit first: the sources handed over must be the ones compiled.")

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

# GPU server first: the CPU server and the application must know the sha256 of the pack
# The pack cannot hold its own sha256: one left by an earlier build would make its engine call itself outdated.
(SRC / "backend/gpu_pack.py").unlink(missing_ok=True)
(SRC / "backend/build_commit.py").write_text(f'COMMIT = "{head}"\n', encoding="utf-8")
run([args.gpu_python, "build_binary.py", "--cuda"], SRC / "backend")
pack = args.work / "voix-studio-gpu.tar.gz"  # kept whole for tests; GitHub only takes files under 2 GiB
say("GPU pack")
with tarfile.open(pack, "w:gz", compresslevel=1) as tar:
    for item in (SRC / "backend/dist/voix-studio-server-cuda").iterdir():
        tar.add(item, arcname=item.name)
digest, parts = hashlib.sha256(), []
for old in args.out.glob("voix-studio-gpu.tar.gz*"):
    old.unlink()
with pack.open("rb") as handle:
    number = 0
    while first := handle.read(1 << 20):
        number += 1
        piece, part = hashlib.sha256(), args.out / f"{pack.name}.part{number}"
        with part.open("wb") as out:
            block, written = first, 0
            while block:
                out.write(block)
                piece.update(block)
                digest.update(block)
                written += len(block)
                block = handle.read(1 << 20) if written < PIECE else b""
        parts.append((part.name, written, piece.hexdigest()))
        say("delivered piece", part.name, written)
pin = (f'"""The only GPU pack this build accepts (written by the build)."""\n\nSHA256 = "{digest.hexdigest()}"\n'
       f"SIZE = {pack.stat().st_size}\nPARTS = {parts!r}\n")
(SRC / "backend/gpu_pack.py").write_text(pin, encoding="utf-8", newline="\n")
say("pack", pack.stat().st_size, digest.hexdigest())

run([args.cpu_python, "build_binary.py"], SRC / "backend")
sidecar("voix-studio-server")
run([args.cpu_python, "build_binary.py", "--shim"], SRC / "backend")
sidecar("voicebox-mcp")
env["VOIX_GPU_PACK_SHA256"] = digest.hexdigest()
run([bun, "run", "tauri", "build", "--bundles", "nsis", "--config", '{"bundle":{"createUpdaterArtifacts":false}}'],
    SRC / "tauri")
setup = next((args.work / "target/release/bundle/nsis").glob("*.exe"))
shutil.copy2(setup, args.out / setup.name)
say("installer", setup.name, setup.stat().st_size)

say("commit", head, "| modified files after the build:", repr(git("status", "--porcelain")))
for old in args.out.glob("voix-studio-sources-*"):
    old.unlink()
archive = args.out / f"voix-studio-sources-{head[:7]}.tar.gz"
git("archive", "--format=tar.gz", "--prefix=voix-studio/", f"--add-virtual-file=voix-studio/BUILD_COMMIT.txt:{head}",
    f"--add-virtual-file=voix-studio/backend/gpu_pack.py:{pin}", "-o", str(archive), "HEAD")
shutil.copy2(SRC / "LICENSE", args.out / "LICENSE.txt")
shutil.copy2(SRC / "legal/GPL-3.0.txt", args.out / "GPL-3.0.txt")
shutil.copy2(args.gpl_sources, args.out / "gpl-sources-0.7.3.tar.gz")
(args.out / "README.txt").write_text(f"""Voix Studio (a modified copy of Voicebox 0.7.3)

1. Run {setup.name}. Windows may say "Windows protected your PC" (unsigned file):
   "More info" then "Run anyway". No administrator rights.
2. With an NVIDIA card: also download ALL the voix-studio-gpu.tar.gz.part* files and keep them next to the
   installer (or in Downloads). The application checks them and installs them in one click, on the first
   screen. Then close it and open it again. Do not rename or open them.
3. The voice model is downloaded on first use (about 4.5 GB). Nothing else leaves the PC.
All audio it makes is synthetic speech: it carries a watermark and the notice.
Licences: LICENSE.txt (MIT), GPL-3.0.txt, sources: {archive.name} and gpl-sources-0.7.3.tar.gz.
Built from commit: {head}
""", encoding="utf-8", newline="\r\n")
for item in sorted(args.out.iterdir()):
    say("delivered", item.name, item.stat().st_size)
run([args.cpu_python, "scripts/verify_build.py", head, args.out,
     SRC / "tauri/src-tauri/binaries" / f"voix-studio-server-{TARGET}.exe",
     SRC / "backend/dist/voix-studio-server-cuda/voix-studio-server-cuda.exe", args.models], SRC)
say("DONE")
