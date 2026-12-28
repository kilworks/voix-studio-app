"""The last steps of a voice from clips: a few recordings of the person tried, one kept or refused.

What the voice says goes through ``generate_chunked`` like any other sound of the application: watermarked.
"""

import asyncio
from pathlib import Path

import numpy as np

from ..tuning import CLIPS_TRY_LINES, CLIPS_TRY_RECORDINGS
from . import rules

RATE = 24000  # of a recording
GAP_S = 0.2
TRY_LINES = rules.TRY_LINES[:CLIPS_TRY_LINES]
CHECK_LINES = rules.CHECK_LINES


def size() -> str:
    """The voice model for this PC, or the small one when the large one was not downloaded."""
    from ..backends.base import get_torch_device
    from ..services import gpu_setup

    if get_torch_device() != "cuda" or gpu_setup.recommended_size(gpu_setup.nvidia()) == "0.6B":
        return "0.6B"
    return "1.7B" if ready("1.7B") else "0.6B"


def model(which: str):
    from ..backends import find_model_config, get_tts_model_configs

    return find_model_config(get_tts_model_configs(), "qwen", which)


def ready(which: str) -> bool:
    from ..backends.base import ANY_WEIGHT_EXTENSIONS, is_model_cached

    return is_model_cached(model(which).hf_repo_id, weight_extensions=ANY_WEIGHT_EXTENSIONS)


def spoken(recordings: list[tuple[Path, str]], lines, check) -> list[list[tuple[np.ndarray, int]]]:
    """Every line said with every (recording, its words)."""
    from ..backends import engine_needs_trim, engine_retries_runaway, get_tts_backend_for_engine, load_engine_model
    from ..services.generation import on_card_or_processor
    from ..utils.audio import has_tts_runaway, trim_tts_output
    from ..utils.chunked_tts import generate_chunked_for_engine

    which = size()  # the same one on the processor: the other may not be on this PC

    async def work():
        backend = get_tts_backend_for_engine("qwen")
        await load_engine_model("qwen", which)
        made, count = [], 0
        for path, text in recordings:
            check(count / len(recordings) / len(lines))
            prompt, _ = await backend.create_voice_prompt(str(path), text, use_cache=False)
            made.append([])
            for line in lines:
                check(count / len(recordings) / len(lines))
                count += 1
                made[-1].append(await generate_chunked_for_engine(
                    backend, line, prompt, engine="qwen", language="en", seed=1,
                    trim_fn=trim_tts_output if engine_needs_trim("qwen") else None,
                    runaway_detector=has_tts_runaway if engine_retries_runaway("qwen") else None))
        return made

    return asyncio.run(on_card_or_processor(work))


def assembled(sounds) -> np.ndarray:
    """[(sound, rate)] one after the other, at the same level, with a breath between two."""
    import soxr

    pieces = []
    for sound, rate in sounds:
        sound = soxr.resample(sound, rate, RATE)
        pieces += [sound * (0.07 / max(float(np.sqrt(np.mean(sound**2))), 1e-6)), np.zeros(int(GAP_S * RATE))]
    whole = np.concatenate(pieces[:-1])
    return (whole * min(1.0, 0.95 / max(float(np.abs(whole).max()), 1e-6))).astype(np.float32)


def candidates(parts, person) -> tuple[dict, list, list]:
    """(recordings to try, parts to choose with, parts to judge with). Raises rules.NotEnough."""
    rest, choose, judge = rules.set_aside(parts)
    found = rules.recordings(rest, person)
    if not found:
        raise rules.NotEnough(rules.seconds(parts))
    return dict(list(found.items())[:CLIPS_TRY_RECORDINGS]), choose, judge


def tried(name: str, text: str, lines, heard, prints, goal) -> rules.Try:
    return rules.Try(
        name=name, likeness=float(np.mean([p @ goal for p in prints])),
        words=float(np.mean([rules.words_heard(a, b) for a, b in zip(lines, heard)])),
        repeats=any(rules.repeats_recording(h, line, text) for line, h in zip(lines, heard)))
