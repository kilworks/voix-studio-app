"""What each kind of PC gets (backend/hardware_rules.json), and the fallback when a card fails in the middle."""

import asyncio

import pytest

from backend.services import accelerator, gpu_setup
from backend.services.generation import on_card_or_processor


@pytest.mark.parametrize(
    "name, memory, capability, driver, expected",
    [
        ("NVIDIA GeForce GTX 780", 3072, 3.5, "475.14", "nvidia-old-card"),
        ("NVIDIA GeForce GTX 980", 4096, 5.2, "560.94", "gtx-9-10-4-to-7"),
        ("NVIDIA GeForce GTX 1060 6GB", 6144, 6.1, "560.94", "gtx-9-10-4-to-7"),
        ("NVIDIA GeForce GTX 1080 Ti", 11264, 6.1, "560.94", "gtx-9-10-8-and-more"),
        ("NVIDIA GeForce MX350", 2048, 6.1, "560.94", "nvidia-small"),
        ("Quadro P2000", 5120, 6.1, "560.94", "gtx-9-10-4-to-7"),
        ("NVIDIA GeForce GTX 1650", 4096, 7.5, "560.94", "nvidia-4-to-7"),
        ("NVIDIA GeForce GTX 1660 SUPER", 6144, 7.5, "560.94", "nvidia-4-to-7"),
        ("NVIDIA GeForce RTX 2060", 6144, 7.5, "560.94", "nvidia-4-to-7"),
        ("NVIDIA GeForce RTX 3050", 4096, 8.6, "560.94", "nvidia-4-to-7"),
        ("NVIDIA GeForce RTX 3070 Ti", 8192, 8.6, "617.42", "nvidia-8-and-more"),
        ("NVIDIA GeForce RTX 4060 Laptop GPU", 8188, 8.9, "560.94", "nvidia-8-and-more"),
        ("NVIDIA GeForce RTX 4090", 24564, 8.9, "560.94", "nvidia-8-and-more"),
        ("NVIDIA GeForce RTX 5070", 12227, 12.0, "576.02", "nvidia-8-and-more"),
        ("NVIDIA TITAN RTX", 24576, 7.5, "560.94", "nvidia-8-and-more"),
        ("Quadro RTX 4000", 8192, 7.5, "560.94", "nvidia-8-and-more"),
        ("NVIDIA GeForce MX450", 2048, 7.5, "560.94", "nvidia-small"),
        ("NVIDIA GeForce RTX 3070", 8192, 8.6, "512.95", "nvidia-old-driver"),
        ("NVIDIA GeForce GTX 1080", 8192, None, "451.67", "nvidia-old-driver"),  # the update comes first
        ("A card of the next generation", 16384, 13.0, "650.10", "nvidia-too-new"),
    ],
)
def test_nvidia_cards(name, memory, capability, driver, expected):
    assert gpu_setup.rule((name, memory, capability, driver))["id"] == expected


@pytest.mark.parametrize(
    "other, expected",
    [
        (("amd", "AMD Radeon RX 7800 XT"), "amd"),
        (("intel", "Intel(R) Arc(TM) A770 Graphics"), "intel"),
        (("nvidia", "NVIDIA GeForce RTX 3060"), "nvidia-without-driver"),  # no nvidia-smi
        (None, "no-card"),
    ],
)
def test_other_cards_use_the_processor(other, expected):
    line = gpu_setup.rule(None, other)
    assert (line["id"], line["pack"]) == (expected, None)


class OutOfMemoryError(RuntimeError):
    pass


@pytest.fixture
def card():
    """A card that passed its startup test."""
    accelerator.reset()
    accelerator._started = True
    accelerator._results["cuda"] = accelerator.SelfTestResult(kind="cuda", device="cuda", name="Card", status="passed")
    accelerator._done.set()
    yield
    accelerator.reset()


def _work(error):
    devices = []

    async def work():
        devices.append(accelerator.get_report()["selected"])
        if error and len(devices) == 1:
            raise error
        return "sound"

    return work, devices


@pytest.mark.parametrize(
    "error, code",
    [
        (OutOfMemoryError("CUDA out of memory. Tried to allocate 594.00 MiB"), "out_of_memory"),
        (RuntimeError("CUDA error: device-side assert triggered"), "stopped"),
        (RuntimeError("CUDA error: no kernel image is available for execution on the device"), "stopped"),
    ],
)
def test_a_card_that_fails_hands_the_same_work_to_the_processor(card, error, code):
    work, devices = _work(error)
    assert asyncio.run(on_card_or_processor(work)) == "sound"
    assert devices == ["cuda", "cpu"]
    report = accelerator.get_report()
    assert (report["fallback_to_cpu"], report["reason_code"]) == (True, code)
    assert accelerator.blocked_reason("cuda")


def test_an_error_that_is_not_the_card_is_not_retried(card):
    work, devices = _work(ValueError("No samples found for profile"))
    with pytest.raises(ValueError):
        asyncio.run(on_card_or_processor(work))
    assert devices == ["cuda"]
    assert accelerator.blocked_reason("cuda") is None


def test_there_is_only_one_second_try(card):
    tries = []

    async def work():
        tries.append(1)
        raise OutOfMemoryError("CUDA out of memory")

    with pytest.raises(OutOfMemoryError):
        asyncio.run(on_card_or_processor(work))
    assert len(tries) == 2


def test_the_seed_of_the_processor_never_touches_the_card(monkeypatch):
    """After a crash inside a computation every call to the card raises, seeding included."""
    import torch

    from backend.backends.base import manual_seed

    def crashed(_seed):
        raise RuntimeError("CUDA error: device-side assert triggered")

    monkeypatch.setattr(torch, "manual_seed", crashed)
    manual_seed(7, "cpu")
    first = torch.rand(1)
    manual_seed(7, "cpu")
    assert torch.equal(first, torch.rand(1))
