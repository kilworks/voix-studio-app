"""The build stops when the delivered graphics engine is not the one hardware_rules.json promises."""

import importlib.util
import io
import json
import tarfile
from pathlib import Path

import pytest

from backend.backends.base import kernels_for
from backend.services import gpu_setup

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_gpu_pack", ROOT / "scripts/check_gpu_pack.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
TABLE = json.loads(check.TABLE.read_text(encoding="utf-8"))
CU128 = "2.11.0+cu128", "sm_75 sm_80 sm_86 sm_90 sm_100 sm_120".split()
CU126 = "2.14.1+cu126", "sm_50 sm_60 sm_61 sm_70 sm_75 sm_80 sm_86 sm_90".split()


def engine(folder, version, architectures):
    """An archive with the two files the check reads, cut in pieces like the real one."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, data in (("version.py", f"__version__ = '{version}'\n".encode()),
                           ("lib/torch_python.dll", b"MZ\0sm_\0" + " ".join(architectures).encode() + b"\0end")):
            info = tarfile.TarInfo("_internal/torch/" + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    data, pieces = raw.getvalue(), []
    for number in range(11):  # .part10 must come after .part9
        pieces.append(folder / f"voix-studio-gpu.tar.gz.part{number + 1}")
        size = len(data) // 11
        pieces[-1].write_bytes(data[number * size: (number + 1) * size if number < 10 else None])
    assert all(piece.stat().st_size for piece in pieces)
    return sorted(pieces)


def test_the_promised_engine_passes(tmp_path):
    assert check.problems(TABLE, *check.contents(engine(tmp_path, *CU128))) == []


def test_the_former_engine_is_refused(tmp_path):
    found = "\n".join(check.problems(TABLE, *check.contents(engine(tmp_path, *CU126))))
    assert "12.0: the table offers the engine, which cannot run on it" in found
    assert "6.1: the table refuses the engine, which can run on it" in found
    assert "torch 2.14.1+cu126" in found


def test_a_list_of_cards_the_engine_was_not_built_for_is_refused():
    found = check.problems(TABLE, CU128[0], [*CU128[1], "sm_89"])  # serves the same cards: only the list differs
    assert len(found) == 1 and "is built for" in found[0]


def test_changing_only_the_list_in_the_table_is_not_enough():
    table = json.loads(json.dumps(TABLE))
    table["packs"][check.PACK] |= {"torch": CU126[0], "architectures": CU126[1]}
    assert len(check.problems(table, *CU126)) == 7  # refused for nothing: 5.0 to 7.0 (5); offered for nothing: 10.0 and 12.0


def test_an_unreadable_engine_is_not_called_good(tmp_path):
    with pytest.raises(SystemExit):
        check.contents(engine(tmp_path, "2.11.0+cpu", []))


@pytest.mark.parametrize("capability", check.CARDS)
def test_same_answer_as_the_application(capability):
    card = ("NVIDIA", 24000, capability, "610.0")
    assert check.offered(TABLE, capability) == (gpu_setup.rule(card)["pack"] == "cu128")
    major, minor = divmod(round(capability * 10), 10)
    assert check.runs(CU128[1], capability) == kernels_for(CU128[1], major, minor)
