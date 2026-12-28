"""Does the graphics engine really contain what hardware_rules.json promises to each card?

    python scripts/check_gpu_pack.py <voix-studio-gpu.tar.gz, or all its .partN> [--table <hardware_rules.json>]

Reads the delivered archive itself, without running it (about 20 s). Exit code 1 and the reasons when they differ:
otherwise an RTX 50 downloads 3 GB for nothing, or a supported card is refused.
"""

import argparse
import json
import re
import sys
import tarfile
from pathlib import Path

PACK = "cu128"  # the archive of a team build holds this package of the table
TABLE = Path(__file__).resolve().parent.parent / "backend/hardware_rules.json"
# every NVIDIA compute capability of a PC card since the GTX 750, and the next generation
CARDS = (5.0, 5.2, 6.0, 6.1, 7.0, 7.5, 8.0, 8.6, 8.9, 10.0, 12.0, 13.0)


class Pieces:
    """The .partN files read as one."""

    def __init__(self, paths):
        self.files = [open(path, "rb") for path in paths]

    def read(self, size):
        data = b""
        while self.files and len(data) < size:
            block = self.files[0].read(size - len(data))
            if not block:
                self.files.pop(0).close()
            data += block
        return data


def contents(paths):
    """(torch version, card architectures) of a delivered engine."""
    paths = sorted(paths, key=lambda path: int((re.search(r"\.part(\d+)$", str(path)) or [0, 0])[1]))
    version = library = b""
    with tarfile.open(fileobj=Pieces(paths), mode="r|gz") as tar:
        for member in tar:
            if member.name.endswith("_internal/torch/version.py"):
                version = tar.extractfile(member).read()
            elif member.name.endswith("_internal/torch/lib/torch_python.dll"):
                library = tar.extractfile(member).read()
    number = re.search(rb"__version__ = '([^']+)'", version)
    flags = re.search(rb"\0(sm_\d+[a-z]?(?: sm_\d+[a-z]?)*)\0", library)  # what torch.cuda.get_arch_list() returns
    if not number or not flags:
        raise SystemExit("this archive holds no torch for NVIDIA cards, or its layout changed: nothing was checked")
    return number[1].decode(), flags[1].decode().split()


def offered(table, capability) -> bool:
    """Would a card of this generation, with a lot of memory and a recent driver, be given the engine?"""
    for line in table["rules"]:
        if (line["vendor"] == "nvidia" and "vram_max_mb" not in line and "driver_below" not in line
                and capability < line.get("compute_cap_below", 99) and capability >= line.get("compute_cap_from", 0)):
            return line["pack"] == PACK
    return False


def runs(architectures, capability) -> bool:
    """Same generation, same step or an earlier one: sm_86 serves an 8.9."""
    built = [divmod(int(re.search(r"\d+", name)[0]), 10) for name in architectures]
    major, minor = divmod(round(capability * 10), 10)
    return any(own == major and step <= minor for own, step in built)


def problems(table, version, architectures) -> list:
    promised, found = table["packs"][PACK], []
    if version != promised["torch"]:
        found.append(f"the engine holds torch {version}, the table says {promised['torch']}")
    if architectures != promised["architectures"]:
        found.append(f"the engine is built for {architectures}, the table says {promised['architectures']}")
    for capability in CARDS:
        given, works = offered(table, capability), runs(architectures, capability)
        if given != works:
            found.append(f"compute capability {capability}: the table " + ("offers the engine, which cannot run on it"
                         if given else "refuses the engine, which can run on it"))
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", type=Path, nargs="+")
    parser.add_argument("--table", type=Path, default=TABLE)
    args = parser.parse_args()
    inside = contents(args.pack)
    print("in the engine:", *inside)
    wrong = problems(json.loads(args.table.read_text(encoding="utf-8")), *inside)
    sys.exit("\n".join(["REFUSED"] + wrong) if wrong else print("ok: the table and the engine agree"))
