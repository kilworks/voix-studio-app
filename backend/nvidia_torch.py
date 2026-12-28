"""The official PyTorch for NVIDIA cards, downloaded by the person, used in place of the packaged one.

The packaged server only holds the processor version. Both are the same release of PyTorch, so the rest of the
server (transformers, torchaudio, the voice engines) works with either: only ``import torch`` is sent elsewhere.
Read before anything heavy is imported: standard library only here.
"""

import importlib.machinery
import json
import subprocess
import sys
import traceback
from pathlib import Path

PACKS = json.loads((Path(__file__).resolve().parent / "hardware_rules.json").read_text(encoding="utf-8"))["packs"]
PARTS = ("torch", "torchgen", "functorch")
READY, STARTING, STOPPED = "ready.txt", "starting.txt", "stopped.txt"
NO_CARD, NO_MEMORY = 3, 4  # exit codes of --try-torch


def folder(data_dir, pack: str) -> Path:
    return Path(data_dir) / "backends" / f"torch-{PACKS[pack]['torch'].replace('+', '-')}"


def installed(data_dir) -> Path | None:
    """The complete, tested engine of this version of the application, or None."""
    for pack, wheel in PACKS.items():
        place = folder(data_dir, pack)
        try:
            if (place / READY).read_text(encoding="ascii") == wheel["sha256"] and not (place / STOPPED).exists():
                return place
        except OSError:
            continue
    return None


def take_over(place) -> None:
    """From now on ``import torch`` finds the one in ``place``. Must run before the first import of torch."""

    class Finder:
        @staticmethod
        def find_spec(name, path=None, target=None):
            if name.partition(".")[0] in PARTS:
                return importlib.machinery.PathFinder.find_spec(name, path if "." in name else [str(place)])
            return None

    sys.meta_path.insert(0, Finder)


def start(data_dir) -> bool:
    """Load the downloaded engine if there is one. False: go on with the packaged, processor one."""
    place = installed(data_dir) if data_dir else None
    if place is None:
        return False
    if (place / STARTING).exists():  # the last start died inside the import: never twice
        (place / STARTING).replace(place / STOPPED)
        return False
    (place / STARTING).touch()
    take_over(place)
    try:
        import torch  # noqa: F401
    except Exception:
        (place / STOPPED).write_text(traceback.format_exc(), encoding="utf-8")  # read by the error report
        (place / STARTING).unlink(missing_ok=True)
        # half of its libraries are loaded: only a new process can take the packaged one
        # the desktop shell waits for the server's first lines on these very pipes
        streams = {name: stream for name, stream in (("stdout", sys.__stdout__), ("stderr", sys.__stderr__)) if stream}
        sys.exit(subprocess.call([sys.executable, *(sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv)], **streams))
    (place / STARTING).unlink(missing_ok=True)
    return True


def try_card(place) -> int:
    """In a process of its own: the operations the voices need, on the card, in their number format."""
    take_over(place)
    import torch

    if not torch.cuda.is_available():
        return NO_CARD
    try:
        left, sound = torch.randn(64, 64), torch.randn(1, 1, 4096)
        near = torch.mm(left.cuda().bfloat16(), left.cuda().bfloat16()).float().cpu()
        assert torch.allclose(near, left @ left, atol=1.0)
        layer = torch.nn.Conv1d(1, 8, 7)
        expected = layer(sound)
        assert torch.allclose(layer.cuda()(sound.cuda()).cpu(), expected, atol=1e-2)
        layer.bfloat16()(sound.cuda().bfloat16())
        torch.stft(sound[0].cuda(), 512, window=torch.hann_window(512).cuda(), return_complex=True).abs().sum().item()
    except torch.cuda.OutOfMemoryError:
        return NO_MEMORY
    return 0


def data_dir_of(arguments) -> str | None:
    """``--data-dir`` read by hand: argparse comes long after the first import of torch."""
    for index, word in enumerate(arguments):
        if word == "--data-dir" and index + 1 < len(arguments):
            return arguments[index + 1]
        if word.startswith("--data-dir="):
            return word.partition("=")[2]
    return None
