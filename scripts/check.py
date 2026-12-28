"""Is this copy still right? No graphics card, no real voice.

    python scripts/check.py          the tests of what this copy adds (about 30 s)
    python scripts/check.py --full   plus: nothing private in the project, the whole test suite, the types and the
                                     build of the interface, and a sound made by this script put through the real
                                     watermark and file writer
"""

import io
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OURS = ["backend.tests.test_review", "backend.tests.test_game_lines", "backend.tests.test_gpu_pack", "backend.tests.test_anyone",
        "backend.tests.test_timbre", "backend.tests.test_sounds_stay", "backend.tests.test_problems",
        "backend.tests.test_model_loading", "backend.tests.test_download_lock",
        "backend.tests.test_right_voice", "backend.tests.test_data_path", "backend.tests.test_added_models",
        "backend.tests.test_starter_voices", "backend.tests.test_diagnose", "backend.tests.test_model_sizes",
        "scripts.test_parallel_build"]
# written for pytest
OURS_PYTEST = ["backend/tests/test_clips_rules.py", "backend/tests/test_clips_work.py",
                "backend/tests/test_clips_components.py", "backend/tests/test_clips_weights.py"]
ENV = dict(os.environ, CUDA_VISIBLE_DEVICES="-1", KMP_AFFINITY="disabled", HF_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
failed = []


def run(name, command):
    print(f"== {name}", flush=True)
    if subprocess.run(command, cwd=ROOT, env=ENV).returncode:
        failed.append(name)


def test_sound():
    """A speech-like sound computed here (nobody's voice, no rights): mark it, write it, find the mark again."""
    import numpy as np
    import soundfile as sf

    sys.path.insert(0, str(ROOT))
    from backend.utils import synthetic

    from scipy.signal import lfilter

    # pulses through vowel resonances: the watermark is made for speech and is not found on pure tones
    rate, rng = 24000, np.random.default_rng(1)
    t = np.arange(rate * 5) / rate
    pulses = (np.diff(np.floor(np.cumsum(120 + 25 * np.sin(2 * np.pi * 0.7 * t)) / rate), prepend=0) > 0).astype(float)
    source, sound = pulses + 0.02 * rng.standard_normal(t.size), np.zeros(t.size)
    vowels = [(730, 1090, 2440), (270, 2290, 3010), (530, 1840, 2480), (300, 870, 2240), (660, 1720, 2410)]
    for number, start in enumerate(range(0, t.size, rate // 4)):
        piece = source[start : start + rate // 4]
        for frequency in vowels[number % 5]:
            r = np.exp(-np.pi * 90 / rate)
            piece = lfilter([1 - r], [1, -2 * r * np.cos(2 * np.pi * frequency / rate), r * r], piece)
        sound[start : start + rate // 4] = piece * np.hanning(piece.size) ** 0.5
    speech = (0.4 * sound / np.abs(sound).max()).astype(np.float32)
    marked = synthetic.watermark(speech, rate)
    buffer = io.BytesIO()
    synthetic.write_tagged(buffer, marked, rate)
    buffer.seek(0)
    with sf.SoundFile(buffer) as written:
        title, data = written.title, written.read(dtype="float32")
    found = float(synthetic._watermarker().get_watermark(data, sample_rate=rate).mean())
    print(f"watermark found on the written file: {found} ; title: {title!r}")
    assert found > 0.9 and title == synthetic.TITLE


run("tests of this copy", [sys.executable, "-W", "ignore", "-m", "unittest", *OURS])
if "--full" not in sys.argv:  # --full runs them with all the others
    run("voice from clips", [sys.executable, "-W", "ignore", "-m", "pytest", *OURS_PYTEST, "-q", "-p", "no:cacheprovider"])
if "--full" in sys.argv:
    run("the leak check sees leaks", [sys.executable, "scripts/check_leaks.py", "--test"])
    run("nothing private", [sys.executable, "scripts/check_leaks.py"])
    # conftest.py marks what already fails on the official code, and what this copy changed on purpose
    run("all backend tests (pytest)", [sys.executable, "-W", "ignore", "-m", "pytest", "backend/tests", "-q", "-p", "no:cacheprovider"])
    bun = shutil.which("bun")
    if bun:
        run("interface tests", [bun, "test", "app/src/lib"])
        tsc = next((ROOT / "node_modules").glob(".bun/typescript@*/node_modules/typescript/bin/tsc"), ROOT / "node_modules/typescript/bin/tsc")
        run("interface types", [bun, str(tsc), "-p", "app/tsconfig.json", "--noEmit"])
        run("web build", [bun, "run", "build:web"])
    else:
        print("== interface skipped: bun is not installed")
    try:
        print("== test sound", flush=True)
        test_sound()
    except Exception as error:  # noqa: BLE001
        print(f"test sound: {error!r}")
        failed.append("test sound")
print("\nRESULT:", "all good" if not failed else f"FAILED: {', '.join(failed)}")
sys.exit(1 if failed else 0)
