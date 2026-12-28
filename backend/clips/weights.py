"""The weights of the steps: downloaded only when the person asks, checked, kept beside the other models.

A file takes its name once its sha256 is right: a file that is there is a good file. Cancel keeps what was
received, the next download goes on from there.
"""

import hashlib
import logging
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

import httpx

from ..tuning import CLIPS_FREE_MB
from ..utils import problems
from . import steps, voice

logger = logging.getLogger(__name__)

SITE = "https://huggingface.co"
_lock = threading.Lock()
_download: Optional["Download"] = None


def code_of(problem: BaseException, other: str) -> str:
    """The code of backend/codes.py for this error, ``other`` when its cause is not known."""
    name = problems.name_of(problems.explain(problem))
    return other if name == "UNKNOWN" else name


def _root() -> Path:
    from huggingface_hub import constants  # the folder of models the person chose

    return Path(constants.HF_HUB_CACHE) / "voice-from-clips"


def _free() -> int:
    place = _root()
    return shutil.disk_usage(next(p for p in (place, *place.parents) if p.is_dir())).free


def folder(step) -> Optional[Path]:
    """Where the files of a step are, None when it has none."""
    if not step.files:
        return None
    return _root() / f"{step.repo.replace('/', '--')}-{step.revision[:12]}"


def missing(step) -> list[str]:
    place = folder(step)
    return [n for n, (size, _) in step.files.items() if not (place / n).is_file() or (place / n).stat().st_size != size]


def view() -> dict:
    """What the screen shows before anything is downloaded, and while it is."""
    shown = [{"kind": kind, "name": step.name, "licence": step.licence, "bytes": step.size(), "ready": not missing(step),
              "page": f"{SITE}/{step.repo}" if step.repo else None} for kind, step in steps.STEPS.items()]
    which = voice.size()
    config = voice.model(which)
    shown.append({"kind": "trials", "name": config.display_name, "licence": config.licence,
                  "bytes": (config.size_mb or 0) * 1_000_000, "ready": voice.ready(which),
                  "page": f"{SITE}/{config.hf_repo_id}"})
    job = _download
    return {
        "components": shown, "bytes_free": _free(), "ready": all(c["ready"] for c in shown),
        "bytes_missing": sum(c["bytes"] for c in shown if not c["ready"]),
        "download": job and {"state": job.state, "error": job.error, "code": job.code, "done": job.received(), "total": job.total, "kind": job.kind,
                             "left": job.left()},
    }


def start() -> None:
    global _download
    with _lock:
        if _download and _download.is_alive():
            return
        _download = Download([(kind, s) for kind, s in steps.STEPS.items() if missing(s)])
        _download.start()


def cancel() -> None:
    if _download:
        _download.stop.set()


def put(temporary: Path, final: Path) -> None:
    """Gives a finished file its name. Windows refuses while a reader or an antivirus holds the one before."""
    for _ in range(30):
        try:
            temporary.replace(final)
            return
        except PermissionError:
            time.sleep(0.1)
    temporary.replace(final)


class Download(threading.Thread):
    def __init__(self, wanted):
        super().__init__(daemon=True, name="voice-from-clips-download")
        self.wanted = wanted
        self.stop = threading.Event()
        self.state, self.error, self.code, self.kind = "running", None, None, ""
        self.done, self.total = 0, sum(s.files[n][0] for _, s in wanted for n in missing(s))
        self.before, self.began = 0, time.monotonic()  # what was already there does not count in the speed
        which = voice.size()
        self.voice = None if voice.ready(which) else voice.model(which)
        self.total += (self.voice.size_mb or 0) * 1_000_000 if self.voice else 0

    def received(self) -> int:
        if self.kind != "trials" or self.state != "running":
            return self.done
        from ..utils.progress import get_progress_manager

        return min(self.total, self.done + int((get_progress_manager().get_progress(self.voice.model_name) or {}).get("current", 0)))

    def left(self) -> Optional[int]:
        """Seconds, None before the speed is known."""
        spent, got = time.monotonic() - self.began, self.received() - self.before
        return round((self.total - self.received()) * spent / got) if spent > 3 and got > 0 else None

    def run(self):
        try:
            for self.kind, step in self.wanted:
                for name in missing(step):
                    self._file(step, name)
                    if self.stop.is_set():
                        self.state = "stopped"
                        return
            if self.voice:
                self._voice()
            self.state = "stopped" if self.stop.is_set() else "done"
        except BaseException as problem:  # noqa: BLE001 the person must read something, whatever happens
            code = code_of(problem, "voice-from-clips-download")
            logger.exception("%s: component %s, %s of %s bytes received, free disk %s MB",
                             code, self.kind, self.received(), self.total, _free() // 2**20)
            self.error, self.code = problems.explain(problem), f"{code} (download)"
            self.state = "failed"  # last: the screen reads the rest with it

    def _voice(self):
        """The voice model is one of the application: it is downloaded the way it always is."""
        from ..backends.base import DownloadStopped, fetch_files
        from ..utils.model_lock import DOWNLOAD_LOCK

        self.kind = "trials"
        if _free() < (self.voice.size_mb or 0) * 1_000_000 + CLIPS_FREE_MB * 1_000_000:
            raise OSError("not enough space on the disk")
        while not DOWNLOAD_LOCK.acquire(timeout=0.2):  # another model is on its way
            if self.stop.is_set():
                return
        try:
            fetch_files(self.voice.model_name, (self.voice.hf_repo_id, *self.voice.aux_hf_repo_ids), self.stop.is_set)
            self.done = self.total
        except DownloadStopped:
            pass
        finally:
            DOWNLOAD_LOCK.release()

    def _file(self, step, name):
        size, digest = step.files[name]
        final = folder(step) / name
        final.parent.mkdir(parents=True, exist_ok=True)
        part = final.with_name(final.name + ".part")
        seen = hashlib.sha256()
        had = part.stat().st_size if part.is_file() else 0
        if had > size:
            part.unlink()
            had = 0
        if shutil.disk_usage(final.parent).free < size - had + CLIPS_FREE_MB * 1_000_000:
            raise OSError("not enough space on the disk")
        if had:
            with part.open("rb") as file:
                while block := file.read(1 << 20):
                    seen.update(block)
            self.done += had
            self.before += had
        if had < size:
            self._receive(f"{SITE}/{step.repo}/resolve/{step.revision}/{name}", part, had, size, seen)
        if self.stop.is_set():
            return
        if part.stat().st_size != size or seen.hexdigest() != digest:
            part.unlink()  # damaged on the way, or not the file that was reviewed: never used
            raise OSError("connection error: the file received is not the right one")
        put(part, final)

    def _receive(self, url, part, had, size, seen):
        headers = {"Range": f"bytes={had}-"} if had else {}
        with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=30) as answer:
            if answer.status_code >= 400:
                raise OSError(f"connection error: the site answered {answer.status_code}")
            if had and answer.status_code != 206:
                part.unlink()  # the next try starts again from zero
                raise OSError("connection error: the download could not go on from where it was")
            with part.open("ab") as file:
                for block in answer.iter_bytes(1 << 20):
                    if self.stop.is_set():
                        return
                    had += len(block)
                    if had > size:
                        raise OSError("connection error: the file received is too long")
                    file.write(block)
                    seen.update(block)
                    self.done += len(block)
