"""What every engine of backend/engines must pass, the example included. An engine never passes by being left out:
its file must be in ENGINES."""

import ast
import asyncio
import re
import tempfile
from pathlib import Path

import numpy as np
import pytest

from backend import engines
from backend.backends import LANGUAGE_CODE_TO_NAME
from backend.backends.added_backend import WrittenEngine
from backend.engines import example
from backend.engines.base import Recording
from backend.services.added_models import commercial_use
from backend.utils import chunked_tts, synthetic

FOLDER = Path(engines.__file__).parent
ALL = [*(e for e in engines.ENGINES if e is not example.Engine), example.Engine]
LINE = "The gate is open, come in before the night falls."
each = pytest.mark.parametrize("engine", ALL, ids=lambda e: e.__module__.rsplit(".", 1)[-1])


def test_every_file_is_in_the_list():
    files = {p.stem for p in FOLDER.glob("*.py")} - {"__init__", "base", "example"}
    assert files == {e.__module__.rsplit(".", 1)[-1] for e in engines.ENGINES} - {"example"}, "add its class to ENGINES"


@each
def test_declarations(engine):
    entry = engine.entry()  # refuses other files than safetensors, onnx and text, and a version that can move
    assert engine.name.strip() and sum(e.name == engine.name for e in ALL) == 1
    assert engine.languages and set(engine.languages) <= set(LANGUAGE_CODE_TO_NAME)
    assert len(set(engine.voices)) == len(engine.voices)
    assert commercial_use(engine.licence), "the licence of the weights must allow a game that is sold"
    assert all(size > 0 and re.fullmatch("[0-9a-f]{64}", digest) for size, digest in engine.files.values())
    assert entry["can"] == engine.can


@each
def test_the_file_leaves_the_rest_to_the_app(engine):
    """A first look, not a wall: a person reads the file before it is merged."""
    source = Path(FOLDER, engine.__module__.rsplit(".", 1)[-1] + ".py").read_text(encoding="utf-8")
    used = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            used |= {name.name.split(".")[0] for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            used |= {(node.module or "").split(".")[0], *(name.name for name in node.names)}
        elif isinstance(node, ast.Attribute):
            used.add(f"{node.value.id}.{node.attr}" if isinstance(node.value, ast.Name) else node.attr)
        elif isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.keyword) and node.arg:
            used.add(node.arg)
    for words, reason in (
        ({"perth", "synthetic", "watermark", "apply_watermark"}, "the app puts the watermark, not the engine"),
        ({"pickle", "joblib", "dill", "torch.load", "eval", "exec", "trust_remote_code"}, "it can run code from a model"),
        ({"requests", "httpx", "urllib", "socket", "hf_hub_download", "snapshot_download"},
         "the app downloads, from « repo », « revision » and « files »"),
        ({"subprocess", "os.system", "soundfile.write", "sf.write", "torchaudio.save"}, "it writes no file and starts no program"),
    ):
        assert not used & words, f"{sorted(used & words)}: {reason}"


@pytest.fixture
def backend(engine, tmp_path):
    """The engine as the app calls it."""
    folder = engine.entry().get("folder")
    if engine.files and not all(Path(folder, name).is_file() for name in engine.files):
        pytest.skip("its model is not on this computer: download it in the app (Models), then run this test again")
    return WrittenEngine(engine.entry(), engine())


def ask(backend, engine, voice, text=LINE):
    async def speak():
        await backend.load_model()
        if engine.can == "copy":
            prompt, _ = await backend.create_voice_prompt(voice.path, voice.text)
        elif engine.can == "voices":
            prompt = {"voice_type": "preset", "preset_engine": engine.entry()["id"], "preset_voice_id": voice}
        else:
            prompt = {"voice_type": "designed", "design_prompt": voice}
        return prompt, await backend.generate(text, prompt, engine.languages[0], 1, None)

    return asyncio.run(speak())


@pytest.fixture
def two_voices(engine, tmp_path):
    if engine.can == "voices":
        return engine.voices[0], engine.voices[-1]
    if engine.can == "design":
        return "An old man with a deep, slow voice.", "A young girl with a high, quick voice."
    recordings = []
    for pitch in (100, 210):  # computed, nobody's voice
        path = tmp_path / f"{pitch}.wav"
        synthetic.write_tagged(str(path), example.hum(LINE * 2, pitch), example.RATE)
        recordings.append(Recording(str(path), LINE))
    return recordings


@each
def test_a_sound_with_the_voice_asked_for(engine, backend, two_voices):
    (_, (first, rate)), (_, (second, _)) = (ask(backend, engine, voice) for voice in two_voices)
    assert first.dtype == np.float32 and first.ndim == 1 and 8000 <= rate <= 192_000
    assert np.isfinite(first).all() and 0.01 < np.abs(first).max() <= 1 and len(first) > rate / 2
    if two_voices[0] != two_voices[1]:
        size = min(len(first), len(second))
        assert not np.allclose(first[:size], second[:size], atol=1e-3), "two voices give the same sound"


@each
def test_a_voice_it_does_not_have_is_refused(engine, backend):
    missing = Recording(str(Path(tempfile.gettempdir(), "nobody.wav")), LINE) if engine.can == "copy" else ""
    if engine.can == "voices":
        missing = "Nobody"
    with pytest.raises(ValueError):
        ask(backend, engine, missing)


@each
def test_the_app_marks_the_sound_and_the_engine_does_not(engine, backend, two_voices):
    prompt, (raw, rate) = ask(backend, engine, two_voices[0], LINE * 2)
    marked, rate = asyncio.run(chunked_tts.generate_chunked(backend, LINE * 2, prompt, engine.languages[0], 1))
    found = [float(synthetic._watermarker().get_watermark(sound, sample_rate=rate).mean()) for sound in (raw, marked)]
    assert found[0] < 0.9 < found[1], f"watermark read before and after the app: {found}"
