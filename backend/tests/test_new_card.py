"""A card no package has kernels for (older than GTX 900): nothing to install, the processor, and it is said."""

import asyncio
import subprocess
from unittest import mock

import pytest
import torch

from backend.routes.cuda import get_gpu_setup
from backend.services import accelerator, gpu_setup

SM = ["sm_75", "sm_80", "sm_86", "sm_90", "sm_100", "sm_120"]


def card(line, capability):
    gpu_setup.nvidia.cache_clear()

    def answer(command, **_):
        if "compute_cap" in command[1] and capability is None:  # an old driver refuses a field it does not know
            raise subprocess.CalledProcessError(2, command)
        return subprocess.CompletedProcess([], 0, stdout=capability if "compute_cap" in command[1] else line)

    with mock.patch.object(subprocess, "run", side_effect=answer):
        setup = asyncio.run(get_gpu_setup())
    gpu_setup.nvidia.cache_clear()
    return setup


def test_a_card_too_old_is_offered_nothing():
    setup = card("NVIDIA GeForce GTX 780, 6144, 475.14\n", "3.5\n")
    assert (setup["card_usable"], setup["recommended_size"], setup["engine"]) == (False, "0.6B", None)
    assert "older" in setup["note_en"]


def test_a_gtx_10_gets_its_own_package(monkeypatch):
    monkeypatch.setattr("backend.routes.cuda.sys.platform", "win32")
    setup = card("NVIDIA GeForce GTX 1080, 8192, 560.94\n", "6.1\n")
    assert (setup["card_usable"], setup["pack"], setup["engine"]["size"]) == (True, None, 2596453924)


def test_a_driver_that_does_not_know_compute_cap_is_asked_to_be_updated():
    setup = card("NVIDIA GeForce RTX 2070, 8192, 451.67\n", None)
    assert setup["card_usable"] is False
    assert "driver" in setup["note_en"]


def test_a_supported_card_still_is(monkeypatch):
    monkeypatch.setenv("VOICEBOX_BACKEND_VARIANT", "cuda")  # the large model is advised with its engine only
    for name, capability in (("RTX 4070", "8.9"), ("RTX 5070", "12.0")):
        setup = card(f"NVIDIA GeForce {name}, 12282, 576.02\n", capability)
        assert (setup["card_usable"], setup["recommended_size"]) == (True, "1.7B")


@pytest.mark.parametrize("capability, device", [((12, 0), "cuda"), ((8, 9), "cuda"), ((7, 5), "cuda"), ((6, 1), "cpu")])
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
