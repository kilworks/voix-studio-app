"""Is there an NVIDIA card, is the graphics engine pack at hand, and which model fits."""

import errno
import hashlib
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from .. import config
from ..tuning import CARD_GENERATIONS, LARGE_MODEL_MB, SECONDS_WITH_CARD, SECONDS_WITHOUT, SMALL_CARD_MB

PACK_NAME = "voix-studio-gpu.tar.gz"
@lru_cache(maxsize=1)
def nvidia():
    """(name, memory in MB, compute capability) from nvidia-smi, which ships with the driver, or None."""
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
    try:
        out = subprocess.run(
            [str(system) if system.is_file() else "nvidia-smi", "--query-gpu=name,memory.total,compute_cap", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
        ).stdout
        name, memory, capability = out.strip().splitlines()[0].rsplit(",", 2)
        return name.strip(), int(memory), float(capability)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def unsupported(card) -> bool:
    """The pack has no kernels for this card, e.g. an RTX 50."""
    low, high = CARD_GENERATIONS
    return bool(card) and not low <= card[2] < high


def recommended_size(card) -> str:
    return "1.7B" if card and card[1] >= LARGE_MODEL_MB and not unsupported(card) else "0.6B"


class PackError(Exception):
    """``code`` is « missing », « damaged » or « disk »; ``part`` names the file at fault."""

    def __init__(self, code: str, part: str = ""):
        super().__init__(f"{code} {part}".strip())
        self.code, self.part = code, part


def expected():
    """(sha256, size, [(piece name, size, sha256)]) of the pack made with this build; written by the build."""
    try:
        from .. import gpu_pack
    except ImportError:  # a source checkout has no pack
        return "", 0, []
    return gpu_pack.SHA256, gpu_pack.SIZE, gpu_pack.PARTS


def folders():
    """Where someone keeps what they downloaded: next to the installer, Downloads, Desktop."""
    found = []
    try:  # written by the installer
        found.append(Path((config.get_data_dir() / "installer_dir.txt").read_text(encoding="utf-16").strip()))
    except (OSError, UnicodeError):
        pass
    return [*found, Path.home() / "Downloads", Path.home() / "Desktop"]


def find_pack() -> list:
    """The pack in one file, or the pieces present, from the first folder that has any."""
    names = [name for name, _, _ in expected()[2]]
    for folder in folders():
        if (folder / PACK_NAME).is_file():
            return [folder / PACK_NAME]
        pieces = [folder / name for name in names if (folder / name).is_file()]
        if pieces:
            return pieces
    return []


def pack_problem(paths: list):
    """What a quick look already shows (names and sizes); the sha256 is checked while assembling."""
    if not paths or paths[0].name == PACK_NAME:
        return None
    present = {path.name: path.stat().st_size for path in paths}
    for name, size, _ in expected()[2]:
        if name not in present:
            return "missing", name
        if present[name] != size:
            return "damaged", name
    return None


def assemble(sources: list, archive: Path) -> str:
    """Write the pack to ``archive`` from [(name, file object)] and return its sha256, checked.

    One source is the pack itself, whatever its name, unless it is one of the pieces.
    Nothing is left behind when something is wrong.
    """
    whole, size, parts = expected()
    given = {name: handle for name, handle in sources}
    if len(sources) > 1 or any(name in given for name, _, _ in parts):
        for name, _, _ in parts:
            if name not in given:
                raise PackError("missing", name)
        order = [(name, given[name], digest) for name, _, digest in parts]
    else:
        order = [(sources[0][0], sources[0][1], whole)]
    # the pack, then about twice its size once unpacked
    if shutil.disk_usage(archive.parent if archive.parent.is_dir() else archive.parent.parent).free < size * 3:
        raise PackError("disk", f"{size * 3 / 1e9:.0f}")
    archive.parent.mkdir(parents=True, exist_ok=True)
    total = hashlib.sha256()
    try:
        with archive.open("wb") as out:
            for name, handle, digest in order:
                piece = hashlib.sha256()
                while chunk := handle.read(1 << 20):
                    piece.update(chunk)
                    total.update(chunk)
                    out.write(chunk)
                if not digest or piece.hexdigest() != digest:
                    raise PackError("damaged", name)
    except OSError as error:
        archive.unlink(missing_ok=True)
        if error.errno == errno.ENOSPC:
            raise PackError("disk", f"{size * 3 / 1e9:.0f}") from error
        raise
    except PackError:
        archive.unlink(missing_ok=True)
        raise
    return total.hexdigest()
