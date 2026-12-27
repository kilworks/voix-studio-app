"""A card the pack has no kernels for (RTX 50, sm_120): nothing to download, the processor, and it is said."""

import asyncio
import subprocess
from unittest import mock

import pytest
import torch

from backend.routes.cuda import get_gpu_setup
from backend.services import accelerator, gpu_setup

SM = ["sm_50", "sm_60", "sm_70", "sm_75", "sm_80", "sm_86", "sm_90"]


def card(line):
    gpu_setup.nvidia.cache_clear()
    answer = subprocess.CompletedProcess([], 0, stdout=line)
    with mock.patch.object(subprocess, "run", return_value=answer):
        setup = asyncio.run(get_gpu_setup())
    gpu_setup.nvidia.cache_clear()
    return setup


def test_an_rtx_50_is_not_offered_the_pack():
    setup = card("NVIDIA GeForce RTX 5070, 12282, 12.0\n")
    assert setup["unsupported"] is True
    assert setup["recommended_size"] == "0.6B"


def test_a_supported_card_still_is():
    assert card("NVIDIA GeForce RTX 4070, 12282, 8.9\n")["unsupported"] is False


@pytest.mark.parametrize("capability, device", [((12, 0), "cpu"), ((8, 9), "cuda"), ((6, 1), "cuda")])
def test_which_cards_the_engine_uses(monkeypatch, capability, device):
    from backend.backends.base import get_torch_device

    monkeypatch.delenv("VOICEBOX_FORCE_CPU", raising=False)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "get_device_capability", lambda *a: capability)
    monkeypatch.setattr(torch.cuda, "get_device_name", lambda *a: "NVIDIA GeForce RTX 5070")
    monkeypatch.setattr(torch.cuda, "get_arch_list", lambda: SM)
    monkeypatch.setattr(torch.version, "hip", None, raising=False)
    ones = torch.ones  # the check sum is made on the processor
    monkeypatch.setattr(torch, "ones", lambda size, device=None: ones(size))
    monkeypatch.setattr(torch.cuda, "synchronize", lambda: None)
    monkeypatch.setattr(accelerator, "_detect_candidates",
                        lambda: [accelerator.SelfTestResult(kind="cuda", device="cuda")])
    accelerator.reset()
    try:
        accelerator.run_self_test()
        assert get_torch_device() == device
    finally:
        accelerator.reset()
