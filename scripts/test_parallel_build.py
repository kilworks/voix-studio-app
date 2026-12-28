"""The build script without building: small stand-ins for the compilers, a real run of build_windows.py."""

import gzip
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import parallel_build as build  # noqa: E402
import starter_voices  # noqa: E402

PY = sys.executable


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for name, stand_in in (("say", mock.Mock()), ("memory_gb", lambda free=False: 32.0)):
            patch = mock.patch.object(build, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)


class StepsTest(Case):
    def order(self, jobs):
        """Two free steps and one that needs both; what happened, in order."""
        seen = []

        def work(name):
            def go(step):
                seen.append(f"+{name}")
                time.sleep(0.3)
                seen.append(f"-{name}")
            return go

        steps = build.Steps(jobs, self.root / "logs")
        steps.add("last", work("c"), after=["one", "two"])
        steps.add("one", work("a"))
        steps.add("two", work("b"))
        steps.run()
        return seen

    def test_free_steps_overlap_and_the_last_one_waits(self):
        seen = self.order(4)
        self.assertEqual(set(seen[:2]), {"+a", "+b"})
        self.assertEqual(seen[4:], ["+c", "-c"])

    def test_one_job_means_one_at_a_time(self):
        self.assertEqual(self.order(1), ["+a", "-a", "+b", "-b", "+c", "-c"])

    def test_a_failure_stops_the_others_and_says_where_to_look(self):
        beat = self.root / "beat.txt"
        # it ends by itself: if stopping is broken, the test fails and still leaves nothing behind
        child = f"import time\nfor _ in range(400):\n open({str(beat)!r}, 'a').write('x'); time.sleep(0.05)"
        parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"

        def fails(step):
            while not beat.exists():  # the other step is really at work, in a program started by its program
                time.sleep(0.05)
            step.run([PY, "-c", "print('the reason'); raise SystemExit(3)"], self.root, os.environ)

        steps = build.Steps(4, self.root / "logs")
        steps.add("long one", lambda step: step.run([PY, "-c", parent], self.root, os.environ))
        steps.add("bad one", fails)
        steps.add("never", lambda step: (self.root / "never").touch(), after=["long one"])
        with self.assertRaises(SystemExit) as stopped:
            steps.run()
        for expected in ("« bad one »", "bad-one.log", "the reason", "exit code 3"):
            self.assertIn(expected, str(stopped.exception))
        size = beat.stat().st_size
        time.sleep(0.5)
        self.assertEqual(beat.stat().st_size, size, "the other program still runs")
        self.assertFalse((self.root / "never").exists())

    def test_a_pc_short_of_memory_stops_the_build_once(self):
        beat, starts = self.root / "beat.txt", []
        code = f"import time\nfor _ in range(400):\n open({str(beat)!r}, 'a').write('x'); time.sleep(0.05)"

        def heavy(step):
            starts.append(1)
            step.run([PY, "-c", code], self.root, os.environ)

        steps = build.Steps(2, self.root / "logs", free=lambda: 1.9 if beat.exists() else 8.0)
        steps.add("heavy one", heavy)
        steps.add("never", lambda step: starts.append(2), after=["heavy one"])
        with self.assertRaises(SystemExit) as stopped:
            steps.run()
        self.assertIn("1.9 GB of memory left", str(stopped.exception))
        self.assertIn("« heavy one »", str(stopped.exception))
        size = beat.stat().st_size
        time.sleep(0.5)
        self.assertEqual((beat.stat().st_size, starts), (size, [1]))

    def test_steps_at_once_follow_the_memory(self):
        self.assertEqual([build.default_jobs(gb) for gb in (7.8, 15.8, 31.2)], [1, 2, 4])


class PackTest(Case):
    LIMIT = 5_000_000

    def setUp(self):
        super().setUp()
        self.engine, self.out = self.root / "engine", self.root / "out"
        (self.engine / "_internal/deep").mkdir(parents=True)
        self.out.mkdir()
        dice = random.Random(1)
        self.files = {"server.exe": dice.randbytes(3_000_000), "_internal/deep/big.dll": dice.randbytes(9_000_000),
                      "_internal/text.py": b"print('hello')\n" * 700_000, "_internal/empty": b""}
        for name, data in self.files.items():
            (self.engine / name).write_bytes(data)
        (self.out / "voix-studio-gpu.tar.gz.part9").write_bytes(b"left by an earlier build")
        self.pin = build.write_pack(self.engine, self.out, "voix-studio-gpu.tar.gz", self.LIMIT, 4)
        self.pieces = [self.out / name for name, _, _ in self.pin["parts"]]
        self.whole = self.root / "whole.tar.gz"
        self.whole.write_bytes(b"".join(piece.read_bytes() for piece in self.pieces))

    def found(self, folder):
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def test_the_pin_describes_the_pieces(self):
        self.assertEqual(sorted(self.pieces), sorted(self.out.iterdir()))
        self.assertGreater(len(self.pieces), 2)
        for (_, size, digest), piece in zip(self.pin["parts"], self.pieces):
            self.assertEqual((size, digest), (piece.stat().st_size, hashlib.sha256(piece.read_bytes()).hexdigest()))
            self.assertLessEqual(size, self.LIMIT)
        self.assertEqual((self.pin["size"], self.pin["sha256"]),
                         (self.whole.stat().st_size, hashlib.sha256(self.whole.read_bytes()).hexdigest()))

    def test_every_reader_gets_the_engine_back(self):
        with tarfile.open(self.whole, "r:gz") as tar:  # the application
            tar.extractall(self.root / "a", filter="data")
        with self.whole.open("rb") as handle, tarfile.open(fileobj=handle, mode="r|gz") as tar:  # check_gpu_pack.py
            tar.extractall(self.root / "b", filter="data")
        (self.root / "c").mkdir()
        subprocess.run([Path(os.environ["SYSTEMROOT"]) / "System32/tar.exe", "-xzf", self.whole, "-C", self.root / "c"], check=True)
        for folder in "abc":
            self.assertEqual(self.found(self.root / folder), self.files, folder)
        gzip.decompress(self.whole.read_bytes())  # checks the CRC and the length at the end

    def test_the_code_of_the_application_installs_it(self):
        try:
            from backend.routes.cuda import _extract
            from backend.services import gpu_setup
        except ImportError as missing:
            self.skipTest(f"needs the Python of the project: {missing}")
        pinned = (self.pin["sha256"], self.pin["size"], [tuple(part) for part in self.pin["parts"]])
        archive, handles = self.root / "assembled", [(p.name, p.open("rb")) for p in self.pieces]
        try:
            with mock.patch.object(gpu_setup, "expected", lambda: pinned):
                self.assertEqual(gpu_setup.assemble(handles, archive), self.pin["sha256"])
        finally:
            for _, handle in handles:
                handle.close()
        _extract(archive, self.root / "installed")
        self.assertEqual(self.found(self.root / "installed"), self.files)

    def test_a_stopped_build_stops_the_pack(self):
        with self.assertRaises(build.Failed):
            build.write_pack(self.engine, self.out, "x.tar.gz", self.LIMIT, 2, lambda: True)


class HeldTest(Case):
    def test_an_open_file_and_a_running_program_are_seen(self):
        free, opened, program = (self.root / name for name in ("free", "opened", "program.exe"))
        free.touch(), opened.touch()
        shutil.copy2(Path(os.environ["SYSTEMROOT"]) / "System32/ping.exe", program)
        running = subprocess.Popen([program, "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL, creationflags=build.NO_WINDOW)
        try:
            with opened.open("rb"):
                self.assertEqual(build.held([free, opened, program, self.root / "absent"], 0.5), [opened, program])
        finally:
            running.kill()
            running.wait()
        self.assertEqual(build.held([free, opened, program], 2), [])


class DeliverTest(Case):
    def test_a_replacement_that_fails_half_way_is_undone(self):
        out, ready = self.root / "out", self.root / "out/ready"
        for text in ("old", "new"):
            ready.mkdir(parents=True)
            for name in ("LICENSE.txt", "README.txt"):
                (ready / name).write_text(text)
            if text == "old":
                build.deliver(ready, out)
                ready.rmdir()
        before = {f.name: f.read_bytes() for f in out.iterdir() if f.is_file()}
        with (ready / "README.txt").open("rb"), self.assertRaises(PermissionError):  # Windows cannot move an open file
            build.deliver(ready, out)
        self.assertEqual({f.name: f.read_bytes() for f in out.iterdir() if f.is_file()}, before)
        self.assertFalse((out / build.PREVIOUS).exists())
        (ready / build.DELIVERY).unlink()
        build.deliver(ready, out)
        self.assertEqual((out / "README.txt").read_text(), "new")


    def test_a_list_naming_other_files_is_refused(self):
        out, ready = self.root / "out", self.root / "out/ready"
        ready.mkdir(parents=True)
        (ready / "README.txt").write_text("new")
        for file in (self.root / "precious.txt", out / "notes.txt"):
            file.write_text("mine")
            name = os.path.relpath(file, out)
            (out / build.DELIVERY).write_text(json.dumps({name: build._state(file)}))
            with self.assertRaises(SystemExit) as refused:
                build.deliver(ready, out)
            self.assertIn(name, str(refused.exception))
            self.assertEqual(file.read_text(), "mine")
        self.assertFalse((out / "README.txt").exists())


BUILD_BINARY = '''
import sys, time
from pathlib import Path
folder = Path(sys.argv[sys.argv.index("--folder") + 1])
name = "cuda" if "--cuda" in sys.argv else "shim" if "--shim" in sys.argv else "cpu"
(Path(__file__).parent.parent.parent / "calls" / name).touch()  # one file each: they run at the same time
if (Path(__file__).parent.parent.parent / f"break-{name}").exists(): sys.exit("no room for " + name)
out = {"cuda": "voix-studio-server-cuda/voix-studio-server-cuda.exe", "shim": "voicebox-mcp.exe", "cpu": "voix-studio-server.exe"}[name]
(folder / "dist" / out).parent.mkdir(parents=True, exist_ok=True)
(folder / "dist" / out).write_text("engine " + name)
'''
BUN = '''
import json, os, sys
from pathlib import Path
added = json.loads(sys.argv[sys.argv.index("--config") + 1])["bundle"].get("resources", {}) if "--config" in sys.argv else {}
if "build" in sys.argv: assert "--no-bundle" in sys.argv and not added
if "bundle" in sys.argv:
    here = Path("src-tauri")
    nsis = Path(os.environ["CARGO_TARGET_DIR"]) / "release/bundle/nsis"
    nsis.mkdir(parents=True, exist_ok=True)
    script = nsis.parent.parent / "nsis/x64/installer.nsi"
    script.parent.mkdir(parents=True, exist_ok=True)
    lines = [] if Path("../../no-pin").exists() else ['File /a "/oname=gpu_pack.json" "x"']
    assert all((here / source).is_file() for source in added)
    if not Path("../../no-voices").exists():
        lines += ['File /a "/oname=' + target.replace("/", os.sep) + '" "x"' for target in added.values()]
    script.write_text(chr(10).join(lines))
    if Path("../../change-a-source").exists(): Path("keep").write_text("changed during the build")
    (nsis / f"Voix Studio_{Path('../version').read_text()}.exe").write_text("|".join(p.read_text() for p in
        [*sorted((here / "binaries").glob("*.exe")), here / "gen/gpu_pack.json"]))
'''


class WholeRunTest(Case):
    """build_windows.py itself, in a repository made for the test."""

    def setUp(self):
        super().setUp()
        self.repo, self.out = self.root / "repo", self.root / "out"
        files = {"backend/build_binary.py": BUILD_BINARY, "LICENSE": "x", "legal/GPL-3.0.txt": "x", "version": "setup",
                 "scripts/cpu-torch.txt": "", "scripts/verify_build.py": "",
                 "scripts/check_gpu_pack.py": "import sys; assert sys.argv[1:]; print('checked', *sys.argv[1:])",
                 "backend/hardware_rules.json": (HERE.parent / "backend/hardware_rules.json").read_text(encoding="utf-8"), "tauri/keep": "one\n",
                 "backend/huggingface_hub.py": "def hf_hub_download(*a): return __file__",
                 ".gitignore": "backend/assets/\nbackend/build_commit.py\ntauri/src-tauri/\n__pycache__/\n"}
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(textwrap.dedent(text), encoding="utf-8")
        for name in ("build_windows.py", "parallel_build.py", "starter_voices.py"):
            shutil.copy2(HERE / name, self.repo / "scripts" / name)
        with (self.repo / "scripts/parallel_build.py").open("a", encoding="utf-8") as script:
            script.write("\n\ndef memory_gb(free=False):  # not the memory of the PC running the tests\n    return 32.0\n")
        (self.root / "gpl.tar.gz").write_bytes(b"x")
        (self.root / "bin").mkdir()
        (self.root / "bin/fake_bun.py").write_text(textwrap.dedent(BUN), encoding="utf-8")
        (self.root / "bin/bun.cmd").write_text(f'@"{PY}" "{self.root / "bin/fake_bun.py"}" %*\n')
        subprocess.run([PY, "-m", "venv", "--without-pip", self.root / "venv"], check=True)
        self.python = self.root / "venv/Scripts/python.exe"
        promised = json.loads(files["backend/hardware_rules.json"])["packs"]["cu128"]
        self.torch = self.root / "venv/Lib/site-packages/torch.py"  # the version and the cards the table promises
        self.torch.write_text(f"""__version__ = {promised['torch']!r}
class _C: _cuda_getArchFlags = staticmethod(lambda: {' '.join(promised['architectures'])!r})
""")
        self.git("init", "-q")
        self.commit()

    def git(self, *words):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *words],
                       cwd=self.repo, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")

    def build(self, graphics=True, voices=None):
        """(exit code, what it printed, the engines it really built)"""
        calls = self.root / "calls"
        shutil.rmtree(calls, ignore_errors=True)
        calls.mkdir()
        env = dict(os.environ, PATH=f"{self.root / 'bin'};{os.environ['PATH']}", PYTHONUTF8="1")  # read as UTF-8 below
        done = subprocess.run([PY, "scripts/build_windows.py", *(["--gpu-python", self.python] if graphics else []), "--cpu-python", self.python,
                               "--gpl-sources", self.root / "gpl.tar.gz", "--out", self.out, "--models", self.root,
                               "--work", self.root / "work", *(["--starter-voices", voices] if voices else [])], cwd=self.repo, env=env, capture_output=True, encoding="utf-8",
                              errors="replace")
        return done.returncode, done.stdout + done.stderr, sorted(call.name for call in calls.iterdir())

    def test_a_torch_the_table_does_not_promise_is_refused_before_anything_is_built(self):
        self.torch.write_text(self.torch.read_text().replace("+cu128", "+cu126"))
        code, text, made = self.build()
        self.assertEqual((code, made), (1, []), text)
        self.assertIn("hardware_rules.json promises", text)

    def test_a_build_then_what_is_kept_and_what_is_not(self):
        everything = ["cpu", "cuda", "shim"]
        code, text, made = self.build()
        self.assertEqual((code, made), (0, everything), text)
        self.assertIn("checked", (self.root / "work/logs/graphics-pack.log").read_text(errors="replace"))
        installer = (self.out / "Voix Studio_setup.exe").read_text()
        pin = json.loads(installer.split("|")[-1])
        self.assertTrue(installer.startswith("engine shim|engine cpu|"), installer)
        self.assertEqual(hashlib.sha256((self.out / pin["parts"][0][0]).read_bytes()).hexdigest(), pin["sha256"])
        with tarfile.open(next(self.out.glob("voix-studio-sources-*"))) as tar:
            self.assertEqual(json.load(tar.extractfile("voix-studio/backend/gpu_pack.json")), pin)

        self.git("config", "core.autocrlf", "true")
        (self.repo / "tauri/keep").write_bytes(b"one\r\n")  # what Cargo does to its schemas: other line ends only
        self.assertEqual(self.build()[::2], (0, []), "nothing changed, nothing to build")
        (self.root / "venv/Lib/site-packages/added.py").write_text("")
        self.assertEqual(self.build()[2], everything, "a package changed")
        (self.root / "work/processor-server/dist/voix-studio-server.exe").write_text("ENGINE cpu")  # same size
        self.assertEqual(self.build()[2], ["cpu"], "its result was touched")
        (self.repo / "tauri/keep").write_text("a source changed")
        self.commit()
        self.assertEqual(self.build()[2], everything, "another commit")

    def test_sources_not_committed_are_refused(self):
        for name in ("tauri/keep", "new file.txt"):
            (self.repo / name).write_text("changed")
            code, text, made = self.build()
            self.assertEqual((code, made), (1, []), text)
            self.assertIn("Commit first", text)
            self.git("add", "-A")
            self.git("commit", "-qm", "x")

    def folder(self):
        return {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in self.out.rglob("*") if f.is_file()}

    def delivery(self, version="0.7.3"):
        """A first build, beside a file of somebody else, then a new version ready to be built."""
        (self.repo / "version").write_text(version)
        self.commit()
        code, text, _ = self.build()
        self.assertEqual(code, 0, text)
        (self.out / "notes.txt").write_text("mine")
        (self.repo / "version").write_text("0.7.4")
        self.commit()
        return self.folder()

    def test_a_failed_build_leaves_the_last_delivery_whole(self):
        before = self.delivery()
        (self.root / "no-pin").touch()  # the installer fails, the graphics pack is already made
        code, text, _ = self.build()
        self.assertEqual(code, 1, text)
        self.assertEqual(self.folder(), before)

    def test_a_failed_final_check_delivers_nothing(self):
        (self.repo / "scripts/verify_build.py").write_text("raise SystemExit('a model does not load')")
        self.commit()
        code, text, _ = self.build()
        self.assertEqual(code, 1)
        self.assertEqual(self.folder(), {})
        for expected in ("« final check »", "a model does not load"):
            self.assertIn(expected, text)

    def test_a_new_version_takes_the_place_of_the_last_one(self):
        self.delivery()
        code, text, _ = self.build(graphics=False)
        self.assertEqual(code, 0, text)
        self.assertEqual([f.name for f in self.out.glob("*.exe")], ["Voix Studio_0.7.4.exe"])
        self.assertEqual(len(list(self.out.glob("voix-studio-sources-*"))), 1)
        self.assertEqual(list(self.out.glob("voix-studio-gpu*")), [], "pieces no installer asks for")
        self.assertEqual((self.out / "notes.txt").read_text(), "mine")

    def test_a_source_modified_during_the_build_is_refused(self):
        before = self.delivery()
        (self.root / "change-a-source").touch()
        code, text, _ = self.build()
        self.assertEqual(code, 1, text)
        self.assertIn("tauri/keep", text)
        self.assertNotIn("DONE", text)
        self.assertEqual(self.folder(), before)

    def test_a_file_it_did_not_make_is_never_replaced(self):
        self.out.mkdir()
        (self.out / "README.txt").write_text("somebody else's")
        code, text, made = self.build()
        self.assertEqual((code, made), (1, []), text)
        self.assertIn("README.txt", text)
        self.assertEqual((self.out / "README.txt").read_text(), "somebody else's")

    def test_a_folder_left_by_an_interrupted_run_is_never_erased(self):
        for name in ("voix-studio-in-progress", build.PREVIOUS):
            kept = self.out / name / "kept.txt"
            kept.parent.mkdir(parents=True)
            kept.write_text("mine")
            code, text, made = self.build()
            self.assertEqual((code, made), (1, []), text)
            self.assertIn(name, text)
            self.assertEqual(kept.read_text(), "mine")
            shutil.rmtree(kept.parent)

    def test_a_failed_step_is_named_and_not_kept(self):
        (self.root / "break-cpu").touch()
        code, text, _ = self.build()
        self.assertEqual(code, 1)
        for expected in ("« processor server »", "processor-server.log", "no room for cpu"):
            self.assertIn(expected, text)
        self.assertFalse((self.out / "Voix Studio_setup.exe").exists())
        (self.root / "break-cpu").unlink()
        code, text, made = self.build()
        self.assertEqual(code, 0, text)
        self.assertIn("cpu", made)

    def test_without_a_graphics_python_the_build_is_for_the_processor(self):
        code, text, made = self.build(graphics=False)
        self.assertEqual((code, made), (0, ["cpu", "shim"]), text)
        pin = json.loads((self.out / "Voix Studio_setup.exe").read_text().split("|")[-1])
        self.assertEqual(pin, {"sha256": "", "size": 0, "parts": []})
        self.assertEqual(list(self.out.glob("voix-studio-gpu*")), [])

    def test_the_included_voices(self):
        voices = self.root / "voices"
        voices.mkdir()
        for name in ("Guard", "Guard (calm)"):
            sound = (1, 2, 24000, 0, "NONE", "not compressed"), b"\1\0" * 2400
            (voices / f"{name}.voicebox.zip").write_bytes(starter_voices.voice_bytes(name, "en", "qwen-tts-0.6B", "Hold.", *sound))
        pack, prints = self.out / "Voix.Studio_starter-voices.zip", self.out / "starter-voices.sha256.txt"
        code, text, _ = self.build(graphics=False, voices=voices)
        self.assertEqual(code, 0, text)
        with zipfile.ZipFile(pack) as archive:
            self.assertEqual(archive.namelist(), ["Guard (calm).voicebox.zip", "Guard.voicebox.zip"])
        self.assertFalse((self.repo / "tauri/src-tauri/gen/starter-voices").exists())
        self.assertEqual(starter_voices.read_list(prints), starter_voices.fingerprints(starter_voices.check(voices)))

        (self.root / "no-voices").touch()
        code, text, _ = self.build(graphics=False, voices=voices)
        self.assertEqual(code, 1)
        self.assertIn("does not hold these included voices: Guard", text)

        (voices / "notes.txt").touch()
        code, text, made = self.build(graphics=False, voices=voices)
        self.assertEqual((code, made), (1, []), text)
        self.assertIn("notes.txt", text)

        code, text, _ = self.build(graphics=False)
        self.assertEqual(code, 0, text)
        self.assertIn("included voices: none", text)
        self.assertFalse(pack.exists() or prints.exists(), "of the earlier build")

    def test_an_installer_without_the_pin_is_refused(self):
        (self.root / "no-pin").touch()
        code, text, _ = self.build()
        self.assertEqual(code, 1)
        self.assertIn("« installer »", text)
        self.assertIn("does not hold the gpu_pack.json", text)
        self.assertFalse((self.out / "Voix Studio_setup.exe").exists())

    def test_a_delivered_file_held_open_stops_it_before_any_work(self):
        self.out.mkdir()
        held = self.out / "voix-studio-gpu.tar.gz.part1"
        held.touch()
        with held.open("rb"):
            code, text, made = self.build()
        self.assertEqual((code, made), (1, []), text)
        self.assertIn(held.name, text)


if __name__ == "__main__":
    unittest.main()
