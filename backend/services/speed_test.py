"""« Test one sentence »: how long this PC really takes, on the card or on the processor."""

import time

from fastapi import HTTPException

from ..database import VoiceProfile
from ..utils.tasks import get_task_manager

SENTENCE = "The gate is open, so get inside before they see us."
_running = False


async def run(db, model_size: str) -> dict:
    global _running
    from ..backends import ensure_model_cached_or_raise, get_tts_backend_for_engine, load_engine_model, runs_on_processor
    from ..utils.chunked_tts import generate_chunked_for_engine
    from . import profiles
    from .generation import on_card_or_processor, release_generation_memory

    if _running or get_task_manager().get_active_generations():
        raise HTTPException(status_code=409, detail={"code": "busy"})
    voice = db.query(VoiceProfile).filter_by(voice_type="cloned").first()
    if voice is None:
        raise HTTPException(status_code=409, detail={"code": "no_voice"})
    try:
        await ensure_model_cached_or_raise("qwen", model_size)
    except HTTPException as error:
        raise HTTPException(status_code=409, detail={"code": "no_model"}) from error

    model = get_tts_backend_for_engine("qwen")

    async def speak():
        await load_engine_model("qwen", model_size)
        prompt = await profiles.create_voice_prompt_for_profile(voice.id, db, engine="qwen")
        started = time.monotonic()  # loading happens once, every sentence after it costs only this
        audio, rate = await generate_chunked_for_engine(model, SENTENCE, prompt, engine="qwen", language="en", seed=7)
        return time.monotonic() - started, len(audio) / rate

    _running = True
    try:
        seconds, sound = await on_card_or_processor(speak)
        on_processor = runs_on_processor(model)
    finally:
        _running = False
        release_generation_memory(model)
    return {
        "seconds": round(seconds, 1),
        "sound_seconds": round(sound, 1),
        "model_size": model_size,
        "device": "cpu" if on_processor else "card",
    }
