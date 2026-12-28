"""What build_windows.py needs to use every core: steps side by side, the pack compressed in blocks, kept results.

No project code in here and no dependency, so scripts/test_parallel_build.py can try all of it in seconds.
"""

import collections
import ctypes
import fnmatch
import hashlib
import json
import os
import shutil
import struct
import subprocess
import tarfile
import threading
import time
import zlib
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

NO_WINDOW = 0x08000000
PREVIOUS = "voix-studio-previous"  # the last delivery, for the moment it is replaced
BLOCK = 4 << 20  # bytes compressed at a time


def say(*words):
    # one write: several steps speak at the same time
    print(" ".join(map(str, (time.strftime("%H:%M:%S"), *words))) + "\n", end="", flush=True)


def memory_gb(free=False) -> float:
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    *((name, ctypes.c_ulonglong) for name in ("free", "page", "page_free", "virt", "virt_free", "ext"))]

    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return (status.free if free else status.total) / 2**30


def default_jobs(memory: float) -> int:
    """Steps at once. A PC sold with 16 GB reports a little less, and must keep room for its other programs."""
    return 1 if memory < 12 else 2 if memory < 24 else 4


# ---- the folder handed over ------------------------------------------------------------------------------------------

DELIVERY = "voix-studio-delivery.json"  # what this script put in the folder: the only files it may ever remove
OURS = ("Voix Studio*.exe", "voix-studio-*", "gpl-sources-*", "LICENSE.txt", "GPL-3.0.txt", "README.txt",
        "Voix.Studio_starter-voices.zip", "starter-voices.sha256.txt")


def _state(file):
    info = file.stat()
    return [info.st_size, info.st_mtime_ns]


def delivered(out: Path) -> list[str]:
    """The files of the last delivery still in ``out``. Refuses a folder where another file could pass for one."""
    listed = json.loads((out / DELIVERY).read_text(encoding="utf-8")) if (out / DELIVERY).exists() else {}
    if wrong := [name for name in listed if Path(name).name != name or name == DELIVERY
                 or not any(fnmatch.fnmatch(name, ours) for ours in OURS)]:
        raise SystemExit(f"{out / DELIVERY} names files this script never makes: {', '.join(wrong)}. Nothing was touched.")
    mine = [name for name, state in listed.items() if (out / name).is_file() and _state(out / name) == state]
    others = {f.name for names in OURS for f in out.glob(names) if f.is_file()} - {*mine, DELIVERY}
    if others:
        raise SystemExit(f"{out} holds files this script did not make, or changed since: {', '.join(sorted(others))}. "
                         "Move them, or choose another --out.")
    return mine + [DELIVERY] * bool(listed)


def deliver(ready: Path, out: Path):
    """Put the files of ``ready`` in the place of the last delivery: all of them, or none."""
    old, new = delivered(out), sorted(ready.iterdir())
    (ready / DELIVERY).write_text(json.dumps({f.name: _state(f) for f in new}, indent=1), encoding="utf-8")
    aside = out / PREVIOUS
    aside.mkdir()
    moved = []
    try:
        for source, place in [(out / name, aside / name) for name in old] + [
                (file, out / file.name) for file in (*new, ready / DELIVERY)]:
            source.rename(place)  # never over a file: Windows refuses it
            moved.append((source, place))
    except BaseException:
        for source, place in reversed(moved):
            place.rename(source)
        aside.rmdir()
        raise
    shutil.rmtree(aside)


# ---- steps ----------------------------------------------------------------------------------------------------------

class Failed(Exception):
    pass


class Step:
    """Handed to the function of a step: runs its commands, everything they print goes to the log of the step."""

    def __init__(self, steps, name, log):
        self.steps, self.name, self.log = steps, name, log

    def run(self, command, cwd, env):
        command = list(map(str, command))
        with self.log.open("ab") as out:
            out.write(f"=== {time.strftime('%H:%M:%S')} {' '.join(command)}\n".encode())
            out.flush()
            with self.steps.lock:  # nothing may start once a step has failed
                if self.steps.stopped:
                    raise Failed("stopped")
                process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                           stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
                self.steps.running.add(process)
            code = process.wait()
            with self.steps.lock:
                self.steps.running.discard(process)
        if code:
            raise Failed(f"exit code {code}")


class Steps:
    FLOOR = 2.0  # GB of memory left to the other programs of this PC

    def __init__(self, jobs: int, logs: Path, free=lambda: memory_gb(free=True)):
        self.jobs, self.logs, self.free, self.todo = jobs, logs, free, []
        self.lock, self.running, self.stopped = threading.Lock(), set(), False
        logs.mkdir(parents=True, exist_ok=True)

    def add(self, name, work, after=()):
        self.todo.append((name, work, set(after)))

    def stop(self):
        with self.lock:
            self.stopped = True
            for process in self.running:  # with what it started: compilers have children
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                               creationflags=NO_WINDOW)

    def _one(self, name, work):
        log = self.logs / f"{name.replace(' ', '-')}.log"
        log.write_bytes(b"")
        started = time.monotonic()
        say("start", name)
        try:
            work(Step(self, name, log))
        except BaseException as error:
            with log.open("a", encoding="utf-8") as out:
                out.write(f"\n{type(error).__name__}: {error}\n")
            raise
        say("done ", name, f"{time.monotonic() - started:.0f} s")

    def run(self):
        """Every step as soon as what it needs is there, ``jobs`` at a time.

        The first failure stops all of them, and so does a PC short of memory. Nothing is tried again by itself:
        a build that starts over fills the memory again.
        """
        todo, done, active = list(self.todo), set(), {}
        with ThreadPoolExecutor(self.jobs) as pool:
            try:
                while todo or active:
                    for item in [item for item in todo if item[2] <= done][: self.jobs - len(active)]:
                        todo.remove(item)
                        active[pool.submit(self._one, item[0], item[1])] = item[0]
                    if not active:
                        raise SystemExit(f"steps waiting for something that does not exist: {[t[0] for t in todo]}")
                    if (free := self.free()) < self.FLOOR:
                        raise SystemExit(f"BUILD STOPPED: {free:.1f} GB of memory left, under {self.FLOOR:.0f} GB, "
                                         f"during « {', '.join(active.values())} ». Close other programs, then run "
                                         "it again.")
                    for future in wait(active, timeout=0.5, return_when=FIRST_COMPLETED).done:
                        name = active.pop(future)
                        if future.exception():
                            log = self.logs / f"{name.replace(' ', '-')}.log"
                            tail = "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-15:])
                            raise SystemExit(f"BUILD STOPPED: step « {name} » failed. Its log: {log}\n{tail}")
                        done.add(name)
            except BaseException:
                self.stop()
                raise


# ---- the graphics pack ----------------------------------------------------------------------------------------------

def _deflate(block) -> bytes:
    """Whole on its own and ended on a byte, so blocks made on several cores follow each other in one gzip stream."""
    squeeze = zlib.compressobj(1, zlib.DEFLATED, -15)
    return squeeze.compress(block) + squeeze.flush(zlib.Z_SYNC_FLUSH)


class _Pieces:
    """Ordered bytes in; pieces of ``limit`` bytes out, with the sha256 of each and of the whole."""

    def __init__(self, out: Path, name: str, limit: int):
        self.out, self.name, self.limit = out, name, limit
        self.whole, self.size, self.parts, self.file = hashlib.sha256(), 0, [], None
        self.pool = ThreadPoolExecutor(2)

    def write(self, data):
        view = memoryview(data)
        while len(view):
            if self.file is None:
                self.piece, self.used = hashlib.sha256(), 0
                self.file = (self.out / f"{self.name}.part{len(self.parts) + 1}").open("wb")
            now, view = view[: self.limit - self.used], view[self.limit - self.used :]
            hashing = [self.pool.submit(digest.update, now) for digest in (self.whole, self.piece)]
            self.file.write(now)
            for job in hashing:
                job.result()
            self.used += len(now)
            self.size += len(now)
            if self.used == self.limit:
                self.cut()

    def cut(self):
        if self.file:
            self.file.close()
            self.parts.append([Path(self.file.name).name, self.used, self.piece.hexdigest()])
            self.file = None

    def close(self):
        if self.file:
            self.file.close()
        self.pool.shutdown()


class _Squeezer:
    """The file tarfile writes to: blocks are compressed on ``threads`` cores and come out in order."""

    def __init__(self, pieces: _Pieces, threads: int):
        self.pieces, self.block, self.raw, self.crc = pieces, bytearray(), 0, 0
        self.pool, self.crc_lane = ThreadPoolExecutor(threads), ThreadPoolExecutor(1)
        self.waiting, self.room = collections.deque(), threads * 2  # the memory used stays under room * BLOCK
        pieces.write(b"\x1f\x8b\x08\x00\0\0\0\0\x04\xff")

    def tell(self):
        return self.raw + len(self.block)

    def write(self, data):
        self.block += data
        if len(self.block) >= BLOCK:
            self.send()
        return len(data)

    def send(self):
        block, self.block = self.block, bytearray()
        self.raw += len(block)
        self.waiting.append((self.pool.submit(_deflate, block), self.crc_lane.submit(self.check, block)))
        while len(self.waiting) > self.room:
            self.take()

    def check(self, block):
        self.crc = zlib.crc32(block, self.crc)

    def take(self):
        squeezed, checked = self.waiting.popleft()
        self.pieces.write(squeezed.result())
        checked.result()

    def finish(self):
        self.send()
        while self.waiting:
            self.take()
        self.pieces.write(b"\x03\x00" + struct.pack("<II", self.crc, self.raw & 0xFFFFFFFF))
        self.pieces.cut()

    def close(self):
        self.pool.shutdown(cancel_futures=True)
        self.crc_lane.shutdown(cancel_futures=True)
        self.pieces.close()


def write_pack(folder: Path, out: Path, name: str, limit: int, threads: int, stopped=lambda: False) -> dict:
    """``folder`` as one ordinary .tar.gz (a single gzip member), cut in ``out/name.partN``. Returns its pin."""
    for old in out.glob(f"{name}*"):
        old.unlink()
    pieces = _Pieces(out, name, limit)
    squeezer = _Squeezer(pieces, threads)

    def go_on(member):
        if stopped():
            raise Failed("stopped")
        return member

    try:
        with tarfile.open(fileobj=squeezer, mode="w", copybufsize=1 << 20) as tar:
            for item in sorted(folder.iterdir()):
                tar.add(item, arcname=item.name, filter=go_on)
        squeezer.finish()
    finally:
        squeezer.close()
    return {"sha256": pieces.whole.hexdigest(), "size": pieces.size, "parts": pieces.parts}


# ---- results kept from one build to the next ------------------------------------------------------------------------

def listing(folder: Path) -> str:
    """Changes as soon as a file of the folder is added, removed, resized or written again."""
    digest = hashlib.sha256()
    for path, folders, files in os.walk(folder):
        folders[:] = sorted(name for name in folders if name != "__pycache__")
        for name in sorted(files):
            file = os.path.join(path, name)
            about = os.stat(file)
            digest.update(f"{os.path.relpath(file, folder)}|{about.st_size}|{about.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def kept(stamp: Path, key: str, output: Path) -> bool:
    """Was ``output`` made from exactly ``key``, and is it still as it was left?"""
    try:
        return json.loads(stamp.read_text(encoding="utf-8")) == {"key": key, "output": listing(output)}
    except (OSError, ValueError):
        return False


def keep(stamp: Path, key: str, output: Path):
    stamp.write_text(json.dumps({"key": key, "output": listing(output)}), encoding="utf-8")


# ---- files held by another program ----------------------------------------------------------------------------------

def held(paths, patience=3.0) -> list:
    """The files another program has open. An antivirus lets go within a moment, so a busy file is asked again."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                                   ctypes.c_ulong, ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]

    def busy(path):
        # read, write and delete, shared with nobody: refused if anyone has it open, a running program included
        handle = kernel.CreateFileW(str(path), 0xC0010000, 0, None, 3, 0, None)
        if handle != ctypes.c_void_p(-1).value:
            kernel.CloseHandle(handle)
            return False
        return ctypes.get_last_error() not in (2, 3)  # not there: nothing to hold

    end = time.monotonic() + patience
    left = [path for path in paths if busy(path)]
    while left and time.monotonic() < end:
        time.sleep(0.3)
        left = [path for path in left if busy(path)]
    return left
