"""A card that fails: every way to make speech still gives the sound, and the screen says what really computes."""

import asyncio
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import backend.app  # noqa: F401
from backend import backends, config, models
from backend.backends import base
from backend.database import Base, Generation, VoiceProfile, get_db
from backend.mcp_server import resolve
from backend.routes import cuda, generations, health, openai_compat
from backend.services import accelerator, generation, gpu_setup, profiles, settings
from backend.utils import chunked_tts
from backend.utils.tasks import get_task_manager

ROOT = Path(__file__).resolve().parents[2]
SOUND = np.sin(np.linspace(0, 3000, 24000)).astype(np.float32) * 0.5


class OutOfMemoryError(RuntimeError):
    pass


class Engine:
    """A voice model that takes its device when it loads, like the real ones, and fails on the card."""

    def __init__(self):
        self.device, self.loaded, self.used = None, False, []

    def is_loaded(self):
        return self.loaded

    def load(self):
        if not self.loaded:
            self.device, self.loaded = accelerator.get_report()["selected"], True

    def unload_model(self):
        self.loaded = False

    def speak(self):
        self.used.append(self.device)
        if self.device != "cpu":
            raise OutOfMemoryError("CUDA out of memory")
        return SOUND, 24000


@pytest.fixture
def engine(monkeypatch):
    """The real fallback around a fake model, on a card that passed its startup test."""
    accelerator.reset()
    accelerator._started = True
    accelerator._results["cuda"] = accelerator.SelfTestResult(kind="cuda", device="cuda", name="Card", status="passed")
    accelerator._done.set()
    fake = Engine()

    async def load(_engine, _size="default"):
        fake.load()

    async def anything(*_, **__):
        return {}

    async def speak(*_, **__):
        return fake.speak()

    monkeypatch.setattr(backends, "_tts_backends", {"qwen": fake})
    monkeypatch.setattr(backends, "get_tts_backend_for_engine", lambda _engine: fake)
    monkeypatch.setattr(backends, "load_engine_model", load)
    monkeypatch.setattr(backends, "ensure_model_cached_or_raise", anything)
    monkeypatch.setattr(profiles, "create_voice_prompt_for_profile", anything)
    monkeypatch.setattr(profiles, "validate_profile_engine", lambda *_: None)
    monkeypatch.setattr(chunked_tts, "generate_chunked", speak)
    yield fake
    accelerator.reset()


VOICE = SimpleNamespace(id="p", name="V", voice_type="cloned", default_engine="qwen", effects_chain=None,
                        preset_engine=None, language="en", personality=None)


def test_the_queue(engine, monkeypatch, tmp_path):
    made = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(bind=made)
    session = sessionmaker(bind=made)
    with session() as db:
        db.add(VoiceProfile(id="p", name="V", language="en"))
        db.add(Generation(id="g", profile_id="p", text="Hello", language="en", audio_path="", duration=0,
                          status="generating"))
        db.commit()
    monkeypatch.setattr(config, "_data_dir", tmp_path)
    monkeypatch.setattr(generation, "get_db", lambda: iter([session()]))
    asyncio.run(generation.run_generation(
        generation_id="g", profile_id="p", text="Hello", language="en", engine="qwen", model_size="0.6B", seed=1,
        mode="generate"))
    assert engine.used == ["cuda", "cpu"]
    with session() as db:
        kept = db.get(Generation, "g")
        assert (kept.status, kept.error, kept.text) == ("completed", None, "Hello")
        assert config.resolve_storage_path(kept.audio_path).is_file()
    made.dispose()


def test_speech_without_history(engine, monkeypatch):
    monkeypatch.setattr(generation, "get_db", lambda: iter([SimpleNamespace(close=lambda: None)]))
    name = next(n for n in vars(generation) if n.endswith("_sync") and n.startswith("generate"))
    sound = asyncio.run(getattr(generation, name)(
        profile_id="p", text="Hello", language="en", engine="qwen", model_size="0.6B"))
    assert engine.used == ["cuda", "cpu"] and sound[:4] == b"RIFF"


def test_the_stream(engine, monkeypatch):
    async def profile(*_):
        return VOICE

    monkeypatch.setattr(profiles, "get_profile", profile)
    data = models.GenerationRequest(profile_id="p", text="Hello", language="en", engine="qwen", model_size="0.6B")
    asyncio.run(generations.stream_speech(data, None))
    assert engine.used == ["cuda", "cpu"]


def test_the_openai_route(engine, monkeypatch):
    monkeypatch.setattr(resolve, "resolve_profile", lambda *_: VOICE)
    app = FastAPI()
    app.include_router(openai_compat.router)
    app.dependency_overrides[get_db] = lambda: object()
    answer = TestClient(app).post("/v1/audio/speech", json={"model": "tts-1", "voice": "V", "input": "Hello",
                                                            "response_format": "wav"})
    assert answer.status_code == 200, answer.text
    assert engine.used == ["cuda", "cpu"]


def _speed_client(monkeypatch):
    voices = SimpleNamespace(filter_by=lambda **_: SimpleNamespace(first=lambda: VOICE))
    app = FastAPI()
    app.include_router(cuda.router)
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(query=lambda _: voices)
    return TestClient(app)


def test_the_sentence_test_says_the_processor_when_the_card_failed(engine, monkeypatch):
    answer = _speed_client(monkeypatch).post("/backend/speed-test?model_size=0.6B")
    assert answer.json()["device"] == "cpu"
    assert engine.used == ["cuda", "cpu"]


def test_the_sentence_test_says_where_the_loaded_model_is(engine, monkeypatch):
    engine.device, engine.loaded = "cpu", True  # loaded before the card was given back
    assert _speed_client(monkeypatch).post("/backend/speed-test?model_size=0.6B").json()["device"] == "cpu"


def test_the_sentence_test_waits_for_its_turn(engine, monkeypatch):
    get_task_manager().start_generation("other", "p", "text")
    try:
        answer = _speed_client(monkeypatch).post("/backend/speed-test?model_size=0.6B")
    finally:
        get_task_manager().complete_generation("other")
    assert (answer.status_code, answer.json()["detail"]["code"], engine.used) == (409, "busy", [])


def test_the_card_is_emptied_before_the_second_try(engine, monkeypatch):
    order = []
    unload, speak = engine.unload_model, engine.speak
    monkeypatch.setattr(engine, "unload_model", lambda: (order.append("unload"), unload()))
    monkeypatch.setattr(base, "empty_device_cache", lambda device: order.append(f"empty {device}"))

    async def work():
        engine.load()
        order.append(engine.device)
        return speak()

    asyncio.run(generation.on_card_or_processor(work))
    assert order == ["cuda", "unload", "empty cuda", "cpu"]


@pytest.mark.parametrize("second", [OutOfMemoryError("CUDA out of memory"), RuntimeError("tensors on two devices")])
def test_two_requests_on_a_failing_card_are_both_finished(engine, second):
    """The second one fails after the first already gave the card up, on the card or half on each device."""
    devices = {"a": [], "b": []}

    async def both():
        a_done = asyncio.Event()

        async def a():
            devices["a"].append(accelerator.get_report()["selected"])
            await asyncio.sleep(0)
            if len(devices["a"]) == 1:
                raise OutOfMemoryError("CUDA out of memory")
            a_done.set()
            return "a"

        async def b():
            devices["b"].append(accelerator.get_report()["selected"])
            if len(devices["b"]) == 1:
                await a_done.wait()
                raise second
            return "b"

        return await asyncio.gather(generation.on_card_or_processor(a), generation.on_card_or_processor(b))

    assert asyncio.run(both()) == ["a", "b"]
    assert devices == {"a": ["cuda", "cpu"], "b": ["cuda", "cpu"]}


def test_the_model_another_request_reloaded_on_the_processor_stays(engine):
    engine.device, engine.loaded = "cpu", True
    assert backends.unload_all_loaded_models(on_card_only=True) == []
    assert backends.unload_all_loaded_models() == ["Engine"]


def test_a_failure_during_a_self_test_waits_for_its_answer(engine):
    result = accelerator._results["cuda"]
    result.status = "pending"
    accelerator._done.clear()

    def passes():
        result.status = "passed"
        accelerator._done.set()

    end = threading.Timer(0.2, passes)
    end.start()
    accelerator.give_up_card("stopped", "x")
    end.join()
    assert accelerator.get_report()["selected"] == "cpu"


@pytest.mark.parametrize("message", [
    "cuBLAS_STATUS_EXECUTION_FAILED", "cuDNN_STATUS_INTERNAL_ERROR", "CUDA driver error: unknown error",
    "Unable to find an engine to execute this computation", "cuFFT error: CUFFT_INTERNAL_ERROR",
    "device kernel image is invalid", "no kernel image is available for execution on the device",
])
def test_what_a_failing_card_says(message):
    assert generation.is_card_failure(RuntimeError(message))


def test_torch_has_a_type_for_a_crashed_card():
    assert generation.is_card_failure(type("AcceleratorError", (RuntimeError,), {})("unknown"))
    assert not generation.is_card_failure(RuntimeError("the voice has no sample"))


# --- What the screen says -------------------------------------------------------------------------------------


def _screen(monkeypatch):
    monkeypatch.setattr(gpu_setup, "nvidia", lambda: ("RTX 3070 Ti", 8192, 8.6, "617.42"))
    return asyncio.run(cuda.get_gpu_setup())


def test_after_the_card_is_tested_again_the_next_sentence_uses_it(engine, monkeypatch):
    accelerator.give_up_card("out_of_memory", "x")
    engine.load()
    assert _screen(monkeypatch)["device"] == "cpu"

    monkeypatch.setattr(accelerator, "_detect_candidates",
                        lambda: [accelerator.SelfTestResult(kind="cuda", device="cuda", name="Card")])
    monkeypatch.setitem(accelerator._PROBES, "cuda", lambda _result: None)
    sweeps = []
    monkeypatch.setattr(settings, "_unload_models_for_device_change", lambda: sweeps.append(1))
    asyncio.run(health.rerun_accelerator_self_test())
    # the sentence in progress keeps its model: the screen does not say « card » yet
    screen = _screen(monkeypatch)
    assert (screen["device"], screen["changing"], len(sweeps)) == ("cpu", True, 1)

    backends.unload_all_loaded_models()
    engine.load()
    screen = _screen(monkeypatch)
    assert (engine.device, screen["device"], screen["changing"]) == ("cuda", "card", False)


def test_why_the_card_is_set_aside_is_said(engine, monkeypatch):
    assert _screen(monkeypatch)["fallback"] is None
    accelerator.give_up_card("out_of_memory", "x")
    assert _screen(monkeypatch)["fallback"] == "out_of_memory"


def test_a_choice_made_by_the_environment_is_shown_as_locked(engine, monkeypatch):
    assert _screen(monkeypatch)["preference_locked"] is False
    monkeypatch.setenv("VOICEBOX_DEVICE", "cpu")
    assert _screen(monkeypatch)["preference_locked"] is True


def test_the_card_alone_does_not_advise_the_large_model(engine, monkeypatch):
    from backend.services import cuda, gpu_setup

    monkeypatch.setattr(cuda, "is_cuda_active", lambda: False)
    monkeypatch.setattr(cuda, "get_cuda_binary_path", lambda: None)
    assert _screen(monkeypatch)["recommended_size"] == "0.6B"
    monkeypatch.setattr(cuda, "get_cuda_binary_path", lambda: "engine.exe")
    monkeypatch.setattr(gpu_setup, "no_engine", lambda: True)  # left by another version, refused by this one
    assert _screen(monkeypatch)["recommended_size"] == "0.6B"
    monkeypatch.setattr(gpu_setup, "no_engine", lambda: False)
    assert _screen(monkeypatch)["recommended_size"] == "1.7B"


def test_the_small_model_is_advised_when_the_processor_is_chosen(engine, monkeypatch):
    monkeypatch.setenv("VOICEBOX_BACKEND_VARIANT", "cuda")
    assert _screen(monkeypatch)["recommended_size"] == "1.7B"
    accelerator.set_settings_preference("cpu")
    assert _screen(monkeypatch)["recommended_size"] == "0.6B"


def test_what_is_settled_when_the_application_starts(tmp_path):
    """The best card is picked before anything touches CUDA, then the saved choice is read before the self-test."""
    code = """
import asyncio, sys, torch
from backend import app, config, database
from backend.services import accelerator, gpu_setup, settings
config.set_data_dir(sys.argv[1])
database.init_db()
db = next(database.get_db())
settings.update_generation_settings(db, {"device_preference": "cpu"})
db.close()
accelerator.reset()
torch.version.cuda = "12.8"
gpu_setup.use_best_card = lambda: print("BEST CARD", flush=True)
app._get_gpu_status = lambda: print("TOUCHES CUDA", flush=True)
accelerator.start_background_self_test = lambda: print("STARTS WITH", accelerator.get_preference()[0], flush=True)
asyncio.run(app._run_startup(app.app))
"""
    env = {k: v for k, v in os.environ.items() if k not in ("VOICEBOX_DEVICE", "VOICEBOX_FORCE_CPU")}
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)
    said = [line for line in done.stdout.splitlines() if line.isupper() or line.startswith("STARTS")]
    assert said == ["BEST CARD", "TOUCHES CUDA", "STARTS WITH cpu"], done.stderr[-2000:]


# --- Several NVIDIA cards -------------------------------------------------------------------------------------


@pytest.fixture
def smi(monkeypatch):
    """Answers of nvidia-smi, one line per card: (name, memory, compute capability, identifier)."""
    def install(*cards, driver="576.02"):
        columns = {"name,memory.total,driver_version": [f"{n}, {m}, {driver}" for n, m, _, _ in cards],
                   "compute_cap": [c for _, _, c, _ in cards], "uuid": [u for _, _, _, u in cards]}
        monkeypatch.setattr(gpu_setup, "_ask", lambda fields: columns[fields])
        monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
        gpu_setup.nvidia.cache_clear()
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")  # put back at the end whatever the code writes
    yield install
    gpu_setup.nvidia.cache_clear()


GT_1030 = ("NVIDIA GeForce GT 1030", "2048", "6.1", "GPU-1030")
RTX_3060 = ("NVIDIA GeForce RTX 3060", "12288", "8.6", "GPU-3060")
GTX_1080_TI = ("NVIDIA GeForce GTX 1080 Ti", "11264", "6.1", "GPU-1080")
RTX_3060_TI = ("NVIDIA GeForce RTX 3060 Ti", "8192", "8.6", "GPU-3060Ti")
GTX_1650 = ("NVIDIA GeForce GTX 1650", "4096", "7.5", "GPU-1650")


@pytest.mark.parametrize("cards, best", [
    ((GT_1030, RTX_3060), RTX_3060), ((RTX_3060, GT_1030), RTX_3060),
    ((GTX_1080_TI, RTX_3060_TI), RTX_3060_TI),  # less memory, but newer
    ((GTX_1650, RTX_3060), RTX_3060), ((GTX_1650, GTX_1080_TI), GTX_1080_TI),
])
def test_the_best_card_is_chosen_and_the_engine_uses_that_one(smi, cards, best):
    smi(*cards)
    assert gpu_setup.nvidia()[0] == best[0]
    gpu_setup.use_best_card()
    assert os.environ["CUDA_VISIBLE_DEVICES"] == best[3]


def test_one_card_or_a_choice_already_made_is_left_alone(smi, monkeypatch):
    smi(RTX_3060)
    gpu_setup.use_best_card()
    assert "CUDA_VISIBLE_DEVICES" not in os.environ
    smi(GT_1030, RTX_3060)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    gpu_setup.use_best_card()
    assert os.environ["CUDA_VISIBLE_DEVICES"] == "0"


def test_a_value_the_driver_does_not_give_hides_no_card(smi):
    smi((RTX_3060[0], "12288", "[N/A]", "GPU-3060"))
    assert gpu_setup.nvidia() == (RTX_3060[0], 12288, None, "576.02")
    smi(("Broken", "[N/A]", "8.6", "x"), RTX_3060)
    assert gpu_setup.nvidia()[0] == RTX_3060[0]


@pytest.mark.parametrize("driver, expected", [("1000.10", "nvidia-8-and-more"), ("528.4", "nvidia-old-driver")])
def test_drivers_are_compared_as_numbers(driver, expected):
    assert gpu_setup.rule(("RTX", 8192, 8.6, driver))["id"] == expected


def test_other_cards_are_found_in_the_registry(monkeypatch):
    winreg = pytest.importorskip("winreg")

    class Key:
        def __init__(self, name):
            self.name = name

        def __enter__(self):
            return self.name

        def __exit__(self, *_):
            pass

    names = ["Microsoft Basic Display Adapter", "Intel(R) UHD Graphics 770", "AMD Radeon RX 7800 XT"]
    monkeypatch.setattr(winreg, "OpenKey", lambda _root, name: Key(name))
    monkeypatch.setattr(winreg, "QueryInfoKey", lambda _key: (len(names), 0, 0))
    monkeypatch.setattr(winreg, "QueryValueEx", lambda key, _: (names[int(key)], 1))
    gpu_setup.other_card.cache_clear()
    try:
        assert gpu_setup.other_card() == ("amd", "AMD Radeon RX 7800 XT")
    finally:
        gpu_setup.other_card.cache_clear()


# --- What the build and the engines must keep ------------------------------------------------------------------


def test_no_engine_seeds_the_card_when_it_computes_on_the_processor():
    """After a crash every direct torch.manual_seed raises: they all go through base.manual_seed(seed, device)."""
    guilty = [path.name for path in (ROOT / "backend/backends").glob("*_backend.py")
              if re.search(r"torch\.(cuda\.)?manual_seed\(", path.read_text(encoding="utf-8"))]
    assert guilty == []


def test_the_build_carries_the_table_and_checks_the_engine():
    assert "hardware_rules.json{os.pathsep}backend" in (ROOT / "backend/build_binary.py").read_text(encoding="utf-8")
    build = (ROOT / "scripts/build_windows.py").read_text(encoding="utf-8")
    assert re.search(r"^    step\.run\(\[sys\.executable, \"scripts/check_gpu_pack\.py\"", build, re.M)
    assert re.search(r"^if args\.gpu_python and found != \[pack_rule\[\"torch\"\], pack_rule\[\"architectures\"\]\]:\n    raise SystemExit", build, re.M)


@pytest.mark.parametrize("failures, status, tries", [(1, "passed", 2), (2, "failed", 2)])
def test_a_card_that_misses_its_first_test_gets_one_more(monkeypatch, failures, status, tries):
    seen = []

    def probe(result):
        seen.append(1)
        if len(seen) <= failures:
            raise accelerator._classify_runtime_error(RuntimeError("something odd"), "CUDA GPU")

    monkeypatch.setitem(accelerator._PROBES, "cuda", probe)
    monkeypatch.setattr(accelerator, "RETRY_SECONDS", 0)
    result = accelerator._probe(accelerator.SelfTestResult(kind="cuda", device="cuda", name="Card"), 5)
    assert (result.status, len(seen), result.name) == (status, tries, "Card")


def test_a_card_without_memory_is_not_tried_twice(monkeypatch):
    seen = []

    def probe(result):
        seen.append(1)
        raise accelerator._classify_runtime_error(OutOfMemoryError("CUDA out of memory"), "CUDA GPU")

    monkeypatch.setitem(accelerator._PROBES, "cuda", probe)
    assert accelerator._probe(accelerator.SelfTestResult(kind="cuda", device="cuda"), 5).reason_code == "probe_oom"
    assert len(seen) == 1


@pytest.mark.parametrize(
    "error, expected_code",
    [
        (OutOfMemoryError("CUDA out of memory"), "out_of_memory"),
        (RuntimeError("CUDA error: device-side assert triggered"), "stopped"),
    ],
)
def test_on_card_or_processor_logs_card_failure_with_code_and_traceback(engine, caplog, error, expected_code):
    import logging

    tries = []

    async def work():
        tries.append(accelerator.get_report()["selected"])
        if len(tries) == 1:
            raise error
        return "ok"

    with caplog.at_level(logging.ERROR, logger="backend.services.generation"):
        result = asyncio.run(generation.on_card_or_processor(work))
    assert (result, tries) == ("ok", ["cuda", "cpu"])
    records = [r for r in caplog.records if expected_code in r.getMessage()]
    assert len(records) == 1
    assert records[0].exc_info is not None and records[0].exc_info[1] is error
