"""Which card is there, what the application does with it, is the graphics engine pack at hand."""

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from .. import config
from ..tuning import LARGE_MODEL_RAM_GB, SECONDS_WITH_CARD, SECONDS_WITHOUT

logger = logging.getLogger(__name__)

PACK_NAME = "voix-studio-gpu.tar.gz"
RULES = json.loads((Path(__file__).resolve().parent.parent / "hardware_rules.json").read_text(encoding="utf-8"))["rules"]


@lru_cache(maxsize=1)
def nvidia():
    """(name, memory in MB, compute capability or None, driver) of the card to use, or None."""
    found = _cards()
    card = found[0][1] if found else None
    if card and (line := rule(card))["id"] == "nvidia-old-driver":
        logger.warning("GPU_DRIVER_OLD: driver %s, %s or later is needed", card[3], line["driver_below"])
    return card


def _cards() -> list:
    """[(line in nvidia-smi, card)], best first: one a package works on, the larger voice model, the newest, the most memory."""
    found = []
    # asked apart: an old driver that does not know this field refuses the whole question
    capabilities = _ask("compute_cap")
    for number, line in enumerate(_ask("name,memory.total,driver_version")):
        try:
            name, memory, driver = line.rsplit(",", 2)
            card = name.strip(), int(memory), _number(capabilities, number), driver.strip()
        except ValueError:  # « [N/A] » memory: not a card to compute on
            continue
        found.append((number, card))
    return sorted(found, key=lambda item: (
        rule(item[1])["pack"] is None, rule(item[1])["voice_model"] != "1.7B", -(item[1][2] or 0), -item[1][1]))


def _number(lines: list, number: int):
    try:
        return float(lines[number])
    except (IndexError, ValueError):  # unknown to the driver, or « [N/A] »
        return None


def use_best_card() -> None:
    """Several NVIDIA cards: show PyTorch only the one the screen talks about. Before the first call to CUDA."""
    found = _cards()
    if len(found) < 2 or os.environ.get("CUDA_VISIBLE_DEVICES"):
        return
    identifiers = _ask("uuid")
    if found[0][0] < len(identifiers):
        os.environ["CUDA_VISIBLE_DEVICES"] = identifiers[found[0][0]].strip()


def _ask(fields: str) -> list:
    """One line per card from nvidia-smi, shipped with the driver; empty when it cannot answer."""
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
    try:
        return subprocess.run(
            [str(system) if system.is_file() else "nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
        ).stdout.strip().splitlines()
    except FileNotFoundError:  # no NVIDIA driver on this PC
        return []
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning("nvidia-smi did not give %s: %s", fields, error)
        return []


@lru_cache(maxsize=1)
def other_card():
    """(vendor, name) of an AMD, Intel or driverless NVIDIA card Windows knows about, or None."""
    try:
        import winreg

        found = []
        display = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, display) as adapters:
            for number in range(winreg.QueryInfoKey(adapters)[0]):
                try:
                    with winreg.OpenKey(adapters, f"{number:04d}") as key:
                        found.append(winreg.QueryValueEx(key, "DriverDesc")[0])
                except OSError:
                    continue
    except (ImportError, OSError):  # not Windows
        return None
    for vendor, words in (("nvidia", ("nvidia",)), ("amd", ("amd", "radeon")), ("intel", ("intel",))):
        for name in found:
            if any(word in name.lower() for word in words):
                return vendor, name
    return None


def _version(text) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", text))


def rule(card, other=None) -> dict:
    """The line of hardware_rules.json for ``card`` (what nvidia() gives), else for ``other`` (other_card())."""
    # an NVIDIA name without nvidia-smi: a missing driver, or a card taken out; there is nothing to compute on
    vendor = "nvidia" if card else "none" if not other else "nvidia-without-driver" if other[0] == "nvidia" else other[0]
    _, memory, capability, driver = card or ("", 0, None, None)
    for line in RULES:
        if (
            line["vendor"] == vendor
            and memory <= line.get("vram_max_mb", memory)
            and ("compute_cap_below" not in line or (capability and capability < line["compute_cap_below"]))
            and ("compute_cap_from" not in line or (capability and capability >= line["compute_cap_from"]))
            and ("driver_below" not in line or (driver and _version(driver) < _version(line["driver_below"])))
        ):
            return line
    raise LookupError(vendor)  # the table ends each vendor with a line that always matches


def engine_ready() -> bool:
    """The graphics engine runs, or is installed and will at the next start."""
    from . import cuda

    return cuda.is_cuda_active() or (not no_engine() and cuda.get_cuda_binary_path() is not None)


def recommended_size(card) -> str:
    """The card alone is not enough: without its engine the processor computes, and 1.7B is too heavy for it."""
    from . import accelerator

    usable = engine_ready() and accelerator.get_preference()[0] != "cpu"
    return rule(card)["voice_model"] if usable else "0.6B"


def large_model_ram_gb():
    """The memory of this PC, as sold, when the 1.7B model computed by the processor can fill it; else None."""
    from . import cuda, setup

    total = setup._ram_total_mb()
    sold = round(total / 1024) if total else None  # Windows reports a little less than what was bought
    return sold if sold and sold < LARGE_MODEL_RAM_GB and not cuda.is_cuda_active() else None


class PackError(Exception):
    """``code`` is « missing », « damaged », « disk », « no_pin » or « no_engine »; ``part`` names the file at fault."""

    def __init__(self, code: str, part: str = ""):
        super().__init__(f"{code} {part}".strip())
        self.code, self.part = code, part


def expected():
    """(sha256, size, [(piece name, size, sha256)]) of the pack made with this build; written by the build."""
    from ..pack_pin import read

    return read() or ("", 0, [])


def no_engine():
    """Why the delivered application accepts no graphics engine at all: « no_pin », « no_engine », or None."""
    from ..pack_pin import read

    # the graphics engine is delivered without the file, and a source checkout never has one
    if not getattr(sys, "frozen", False) or os.environ.get("VOICEBOX_BACKEND_VARIANT") != "cpu" or expected()[0]:
        return None
    return "no_pin" if read() is None else "no_engine"  # lost, or a build for the processor only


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
    if why := no_engine():
        return why, "gpu_pack.json"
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
    if why := no_engine():
        raise PackError(why, "gpu_pack.json")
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
