"""Download the official PyTorch for the card of this PC, check it, try it, and only then put it in place.

Nothing is hosted by us: the address, the size and the sha256 of each package are in hardware_rules.json.
"""

import hashlib
import http.client
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from .. import nvidia_torch
from . import gpu_setup
from ..config import get_data_dir
from ..utils.problems import technical

logger = logging.getLogger(__name__)

MARGIN = 500 << 20  # left free on the disk
TRIES = 6  # in a row without a single byte; each gain starts the count again
WORKING = ("download", "check", "unpack", "try")
CODES = {  # of a Failure -> of backend/codes.py, written in the log
    "network": "ENGINE_DOWNLOAD_CUT", "disk": "DISK", "damaged": "ENGINE_FILE_DAMAGED", "no_card": "ENGINE_SEES_NO_CARD",
    "no_memory": "GPU_MEMORY", "library": "ENGINE_LIBRARY_MISSING", "refused": "ENGINE_FAILED", "crashed": "ENGINE_START_CRASHED",
}


class Failure(Exception):
    """``code`` is « network », « disk », « damaged », « no_card », « no_memory », « library » or « refused »."""

    def __init__(self, code: str, gigabytes: float | None = None, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code, self.gigabytes, self.detail = code, gigabytes, detail


def last_error(printed: str) -> tuple[str, str]:
    """(« library » or « refused », what a traceback ends on, without the folders) for the error report."""
    lines = [line for line in printed.splitlines() if re.match(r"[\w.]*(Error|Exception)\b", line)]
    line = lines[-1] if lines else ""
    missing = re.search(r"WinError (126|127|193)\b|DLL load failed|Error loading|ModuleNotFoundError|ImportError", line)
    files = re.findall(r"[\w.-]+\.(?:dll|pyd)\b", line)
    return "library" if missing else "refused", " ".join([technical(Exception(line)), *files]) if line else "it said nothing"


class Stopped(Exception):
    pass


class _OnlyPyTorch(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, address):
        _check_address(address)
        return super().redirect_request(request, fp, code, message, headers, address)


def _check_address(address: str) -> None:
    parts = urlsplit(address)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".pytorch.org"):
        raise Failure("network")


_open = urllib.request.build_opener(_OnlyPyTorch).open
_lock = threading.Lock()
_stop = threading.Event()
_state: dict = {"stage": None, "done": 0, "error": None, "gigabytes": None}


def _partial(pack: str) -> Path:
    place = nvidia_torch.folder(get_data_dir(), pack)
    return place.with_name(place.name + ".part")


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def status(pack: str) -> dict:
    wheel, place = nvidia_torch.PACKS[pack], nvidia_torch.folder(get_data_dir(), pack)
    return {
        **_state,
        "size": wheel["size"],
        "unpacked": wheel["unpacked"],
        "partial": _size(_partial(pack)),
        "installed": nvidia_torch.installed(get_data_dir()) is not None,
        "stopped": (place / nvidia_torch.STOPPED).exists(),
    }


def log_set_aside() -> None:
    """At startup: why the engine is not used, when its own start failed. The log did not exist yet then."""
    for pack in nvidia_torch.PACKS:
        try:
            said = (nvidia_torch.folder(get_data_dir(), pack) / nvidia_torch.STOPPED).read_text("utf-8", "replace")
        except OSError:  # none was set aside
            continue
        code, detail = last_error(said) if said else ("crashed", "the last start ended while torch was loading")
        logger.error("Graphics engine set aside, the processor is used. %s: %s", CODES[code], detail)


def needed(pack: str) -> int:
    """Bytes that must be free now: the rest of the package, then its content next to it."""
    wheel = nvidia_torch.PACKS[pack]
    return wheel["size"] - min(_size(_partial(pack)), wheel["size"]) + wheel["unpacked"] + MARGIN


def _missing(pack: str) -> float:
    """Gigabytes to free before going on, 0 when there is enough room."""
    short = needed(pack) - shutil.disk_usage(get_data_dir()).free
    return max(round(short / 1e9 + 0.05, 1), 0)


def begin(pack: str) -> bool:
    """False when it is already running."""
    with _lock:
        if _state["stage"] in WORKING:
            return False
        _stop.clear()
        _state.update(stage="download", done=_size(_partial(pack)), error=None, gigabytes=None)
        threading.Thread(target=_run, args=(pack,), daemon=True).start()
        return True


def cancel() -> None:
    """Asked by the person: stop and leave nothing on the disk. A cut keeps what was received, to go on later."""
    _stop.set()


def _run(pack: str) -> None:
    fresh = nvidia_torch.folder(get_data_dir(), pack)
    fresh = fresh.with_name(fresh.name + ".new")
    try:
        _install(pack, fresh)
        _state.update(stage="ready")
    except Stopped:
        _partial(pack).unlink(missing_ok=True)
        _state.update(stage=None, done=0)
    except Failure as failure:
        _failed(pack, failure.code, failure.detail, failure.gigabytes)
    except Exception as error:
        _failed(pack, "refused", f"{type(error).__name__}: {technical(error)}")
    finally:
        shutil.rmtree(fresh, ignore_errors=True)


def _failed(pack: str, code: str, detail: str, gigabytes: float | None = None) -> None:
    wheel = nvidia_torch.PACKS[pack]
    detail = (f"step {_state['stage']}, torch {wheel['torch']}, received {_size(_partial(pack))} of {wheel['size']} bytes, "
              f"free disk {shutil.disk_usage(get_data_dir()).free / 1e9:.1f} GB. {detail}").strip()
    logger.error("Graphics engine not installed. %s: %s", CODES[code], detail, exc_info=True)
    _state.update(stage="failed", error=code, gigabytes=gigabytes)


def _delete(place: Path) -> None:
    aside = place.with_name(place.name + ".old")
    try:
        shutil.rmtree(aside, ignore_errors=True)
        place.rename(aside)  # at once, or not at all: never half an engine under its name
    except OSError:
        logger.exception("The engine %s could not be deleted, it stays set aside", place.name)
        return
    shutil.rmtree(aside, ignore_errors=True)  # what is still held goes with the next installation


def _install(pack: str, fresh: Path) -> None:
    wheel, place, partial = nvidia_torch.PACKS[pack], nvidia_torch.folder(get_data_dir(), pack), _partial(pack)
    place.parent.mkdir(parents=True, exist_ok=True)
    if (place / nvidia_torch.STOPPED).exists():  # complete, but set aside at a start: one more try, no download
        _state["stage"] = "try"
        try:
            _try(place)
        except Failure as failure:
            if failure.code in ("library", "refused"):  # its files may be damaged: the next click downloads them again
                _delete(place)
            raise
        (place / nvidia_torch.STOPPED).unlink()
        return
    shutil.rmtree(fresh, ignore_errors=True)  # left by a server that was closed in the middle
    _state["stage"] = "download"
    if missing := _missing(pack):
        raise Failure("disk", missing, f"the disk is full, {missing} GB more are needed")
    try:
        fetch(wheel["url"], partial, wheel["size"])
        _state["stage"] = "check"
        if _sha256(partial) != wheel["sha256"]:
            partial.unlink()
            raise Failure("damaged", detail="the sha256 is not the one of hardware_rules.json")
        _state["stage"] = "unpack"
        _unpack(partial, fresh)
    except OSError as error:
        if missing := _missing(pack):  # something else filled the disk meanwhile
            raise Failure("disk", missing, f"the disk is full, {missing} GB more are needed") from error
        raise
    _state["stage"] = "try"
    _try(fresh)
    (fresh / nvidia_torch.READY).write_text(wheel["sha256"], encoding="ascii")
    for old in place.parent.glob("torch-*"):  # an engine of an earlier version, or for a card that is gone
        if old.is_dir() and old != fresh:
            shutil.rmtree(old, ignore_errors=True)
    for wait in (0, 1, 3, 6):  # an antivirus may still be reading the new files
        time.sleep(wait)
        try:
            fresh.rename(place)
            break
        except OSError as error:
            refused = error
    else:
        raise refused
    partial.unlink(missing_ok=True)


def fetch(url: str, target: Path, size: int) -> None:
    """Go on from what ``target`` already holds, through as many cuts as it takes."""
    failures, last = 0, ""
    while (have := _size(target)) != size:
        if have > size:
            target.unlink()
            continue
        _check_address(url)
        try:
            with _open(urllib.request.Request(url, headers={"Range": f"bytes={have}-"}), timeout=30) as answer:
                if answer.status != 206:  # the server starts again from the first byte
                    have = 0
                with target.open("ab" if have else "wb") as out:
                    while have < size and (block := answer.read(min(1 << 20, size - have))):
                        if _stop.is_set():
                            raise Stopped
                        out.write(block)
                        have += len(block)
                        failures, _state["done"] = 0, have
        except urllib.error.HTTPError as error:
            if error.code < 500:
                raise Failure("network", detail=f"HTTP {error.code}") from error
            last = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as error:
            last = f"{type(error).__name__}: {technical(error)}"
            logger.info("Download cut at %d bytes: %s", have, error)
        if _size(target) != size:
            failures += 1
            if failures > TRIES:
                raise Failure("network", detail=f"{failures} tries in a row without a byte, the last one: {last or 'closed early'}")
            if _stop.wait(min(2**failures, 30)):
                raise Stopped


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 22):
            if _stop.is_set():
                raise Stopped
            digest.update(block)
    return digest.hexdigest()


def _unpack(wheel: Path, fresh: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        for item in archive.infolist():
            if _stop.is_set():
                raise Stopped
            if not item.filename.startswith("torch/include/") and not item.filename.endswith(".lib"):  # for compilers
                archive.extract(item, fresh)


def _try(place: Path) -> None:
    """The voices' own operations on this very card, in another process: a crash there cannot hurt the application."""
    program = [sys.executable] if getattr(sys, "frozen", False) else [
        sys.executable, str(Path(__file__).resolve().parent.parent / "server.py")]
    gpu_setup.use_best_card()  # the child tries the card the screen names
    said = tempfile.TemporaryFile()
    child = subprocess.Popen(
        [*program, "--try-torch", str(place)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=said,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)} if len(program) > 1 else None,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    limit = time.monotonic() + 300
    while child.poll() is None:
        if _stop.wait(0.5) or time.monotonic() > limit:
            for process in [*psutil.Process(child.pid).children(recursive=True), child]:  # the packaged server is two
                process.kill()
            child.wait()
            raise Stopped if _stop.is_set() else Failure("refused", detail="the trial did not end in 300 s")
    if child.returncode:
        said.seek(0)
        code, detail = last_error(said.read().decode(errors="replace"))
        code = {nvidia_torch.NO_CARD: "no_card", nvidia_torch.NO_MEMORY: "no_memory"}.get(child.returncode, code)
        if code == "no_memory":
            detail = "CUDA out of memory"
        raise Failure(code, detail=f"the trial ended with exit code {child.returncode}: {detail}")
