"""
Unified TTS generation orchestration.

Replaces the three near-identical closures (_run_generation, _run_retry,
_run_regenerate) that lived in main.py with a single ``run_generation()``
function parameterized by *mode*.

Mode differences:
  - "generate"   : full pipeline -- save clean version, optionally apply
                    effects and create a processed version.
  - "retry"      : re-runs a failed generation with the same seed.
                    Saved like a first one, with the timbre of the voice.
  - "regenerate" : re-runs with seed=None for variation.  Creates a new
                    version with an auto-incremented "take-N" label.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Literal, Optional

from .. import config
from . import history, profiles, versions
from ..database import get_db
from ..utils.problems import CANCELLED, GPU_MEMORY, explain
from ..utils.tasks import get_task_manager

logger = logging.getLogger(__name__)


def release_generation_memory(tts_model) -> None:
    """Best-effort post-generation memory cleanup.

    Collects garbage and flushes the device allocator cache so the process heap
    does not grow across consecutive generations (#923). Never raises: a
    cleanup failure (e.g. a poisoned CUDA context) must not replace the
    generation's own result or error.
    """
    from ..backends.base import empty_device_cache

    try:
        empty_device_cache(getattr(tts_model, "device", "cpu"))
    except Exception as e:
        logging.getLogger(__name__).debug("post-generation cache cleanup failed: %s", e)


CARD_FAILURE_SIGNS = (
    "cuda error",
    "cuda driver error",
    "cublas_status",
    "cudnn_status",
    "cufft error",
    "kernel image",
    "unable to find an engine to execute this computation",
)


def is_card_failure(exc: BaseException) -> bool:
    """True when the card, not the text or the voice, is the cause: no memory left, driver or kernel error."""
    message = str(exc).lower()
    return (
        explain(exc) == GPU_MEMORY
        or type(exc).__name__ == "AcceleratorError"
        or any(sign in message for sign in CARD_FAILURE_SIGNS)
    )


async def on_card_or_processor(work):
    """Await ``work()``. When the card fails in the middle, await it once more on the processor.

    ``work`` must load the model and make the voice prompt itself: both live on the card that failed.
    """
    from ..backends import unload_all_loaded_models
    from ..backends.base import empty_device_cache
    from . import accelerator

    before = accelerator.get_report()["selected"]
    try:
        return await work()
    except Exception as exc:
        if is_card_failure(exc):
            code = "out_of_memory" if explain(exc) == GPU_MEMORY else "stopped"
            logging.getLogger(__name__).error("The card failed (%s): the same text goes on with the processor", code, exc_info=exc)
            # off the event loop: it waits for a self-test in progress
            await asyncio.to_thread(accelerator.give_up_card, code, (str(exc).splitlines() or [code])[0])
        elif accelerator.get_report()["selected"] == before:
            raise
        # else another request changed the device under this one: its model and its voice were on two devices
    # outside the except block: the error keeps the failed model's tensors alive
    # a model another request already reloaded on the processor stays
    await asyncio.to_thread(unload_all_loaded_models, on_card_only=True)
    try:
        empty_device_cache("cuda")  # a load that failed halfway belongs to no backend
    except Exception as e:
        logging.getLogger(__name__).debug("could not empty the card: %s", e)
    return await work()


async def run_generation(
    *,
    generation_id: str,
    profile_id: str,
    text: str,
    language: str,
    engine: str,
    model_size: str,
    seed: Optional[int],
    normalize: bool = False,
    effects_chain: Optional[list] = None,
    instruct: Optional[str] = None,
    mode: Literal["generate", "retry", "regenerate"],
    max_chunk_chars: Optional[int] = None,
    crossfade_ms: Optional[int] = None,
    version_id: Optional[str] = None,
) -> None:
    """Execute TTS inference and persist the result.

    This is the single entry point for all background generation work.
    It is designed to be enqueued via ``services.task_queue.enqueue_generation``.
    """
    from ..backends import (
        engine_needs_trim,
        engine_retries_runaway,
        get_tts_backend_for_engine,
        load_engine_model,
    )
    from ..utils.audio import has_tts_runaway, normalize_audio, save_audio, trim_tts_output
    from ..utils.chunked_tts import generate_chunked_for_engine

    task_manager = get_task_manager()
    bg_db = next(get_db())
    tts_model = None
    started = time.monotonic()

    try:
        logger.info("speaking with engine %s, model %s (%s, %d characters)", engine, model_size, mode, len(text))
        tts_model = get_tts_backend_for_engine(engine)

        trim_fn = trim_tts_output if engine_needs_trim(engine) else None
        runaway_detector = has_tts_runaway if engine_retries_runaway(engine) else None

        gen_kwargs: dict = dict(
            language=language,
            seed=seed if mode != "regenerate" else None,
            instruct=instruct,
            trim_fn=trim_fn,
            runaway_detector=runaway_detector,
        )
        if max_chunk_chars is not None:
            gen_kwargs["max_chunk_chars"] = max_chunk_chars
        if crossfade_ms is not None:
            gen_kwargs["crossfade_ms"] = crossfade_ms

        async def speak():
            if not tts_model.is_loaded():
                await history.update_generation_status(generation_id, "loading_model", bg_db)
            await load_engine_model(engine, model_size)
            voice_prompt = await profiles.create_voice_prompt_for_profile(
                profile_id,
                bg_db,
                use_cache=True,
                engine=engine,
            )
            await history.update_generation_status(generation_id, "generating", bg_db)
            return await generate_chunked_for_engine(
                tts_model,
                text,
                voice_prompt,
                engine=engine,
                **gen_kwargs,
            )

        audio, sample_rate = await on_card_or_processor(speak)

        # --- Normalize (a first generation only when asked) --------------
        if normalize or mode != "generate":
            audio = normalize_audio(audio)

        # --- Persist audio and update status -----------------------------
        if mode in ("generate", "retry"):
            final_path = await _saved(
                _save_generate,
                generation_id=generation_id,
                audio=audio,
                sample_rate=sample_rate,
                effects_chain=effects_chain,
                save_audio=save_audio,
                db=bg_db,
            )
        elif mode == "regenerate":
            final_path = await _saved(
                _save_regenerate,
                generation_id=generation_id,
                version_id=version_id,
                audio=audio,
                sample_rate=sample_rate,
                save_audio=save_audio,
                db=bg_db,
            )

        # read from the file kept: a timbre can change the speed
        duration = versions.sound_length(final_path) or len(audio) / sample_rate

        _record_generation_time(generation_id, time.monotonic() - started, bg_db)
        await history.update_generation_status(
            generation_id=generation_id,
            status="completed",
            db=bg_db,
            audio_path=final_path,
            duration=duration,
        )

    except asyncio.CancelledError:
        await history.update_generation_status(
            generation_id=generation_id,
            status="failed",
            db=bg_db,
            error=CANCELLED,
        )
        _notify_speak_end(generation_id, status="cancelled")
    except Exception as e:
        logger.exception("sound not made (engine %s, model %s)", engine, model_size)
        await history.update_generation_status(
            generation_id=generation_id,
            status="failed",
            db=bg_db,
            error=explain(e),
        )
        _notify_speak_end(generation_id, status="failed")
    else:
        _notify_speak_end(generation_id, status="completed")
    finally:
        task_manager.complete_generation(generation_id)
        bg_db.close()
        release_generation_memory(tts_model)


def _record_generation_time(generation_id: str, seconds: float, db) -> None:
    """Store how long the run took. Timing is informational, so failures are only logged."""
    from ..database import Generation as DBGeneration

    try:
        gen = db.query(DBGeneration).filter_by(id=generation_id).first()
        if gen is not None:
            gen.generation_seconds = round(seconds, 1)
            db.commit()
    except Exception:
        db.rollback()
        logging.getLogger(__name__).warning("Could not record generation time", exc_info=True)


def _notify_speak_end(generation_id: str, *, status: str) -> None:
    """Publish a speak-end event; the frontend ignores unknown ids."""
    try:
        from ..mcp_server import events as mcp_events

        mcp_events.publish(
            "speak-end",
            {"generation_id": generation_id, "status": status},
        )
    except Exception:
        # Never let event pub/sub break generation completion.
        pass


async def _to_the_end(work, *args, **options) -> tuple[asyncio.Future, bool]:
    """Run *work* in a thread and wait for its end however often the sound is cancelled. Also says if it was."""
    running = asyncio.ensure_future(asyncio.to_thread(work, *args, **options))
    cancelled = False
    while not running.done():
        try:
            await asyncio.wait([running])
        except asyncio.CancelledError:
            cancelled = True
    return running, cancelled


async def _saved(save, *, generation_id: str, db, **options) -> str:
    """Run *save* in a thread: an effect waits for the model at work. Cancelled, it leaves no file and no version.

    It always ends before anything else: it uses the same database session as what follows.
    """
    before = versions.undo_point(generation_id, db)
    saving, cancelled = await _to_the_end(save, generation_id=generation_id, db=db, **options)
    if cancelled:
        failures = [saving.exception(), (await _to_the_end(versions.undo, generation_id, before, db))[0].exception()]
        for failure in filter(None, failures):
            logger.error("a cancelled sound could not be cleared", exc_info=failure)
        raise asyncio.CancelledError
    return saving.result()


def _save_generate(
    *,
    generation_id: str,
    audio,
    sample_rate: int,
    effects_chain: Optional[list],
    save_audio,
    db,
) -> str:
    """Save clean version and optionally an effects-processed version.

    Returns the final audio path (processed if effects were applied,
    otherwise clean).
    """
    from . import versions as versions_mod

    clean_audio_path = config.get_generations_dir() / f"{generation_id}.wav"
    save_audio(audio, str(clean_audio_path), sample_rate)

    has_effects = effects_chain and any(e.get("enabled", True) for e in effects_chain)

    original = versions_mod.create_version(
        generation_id=generation_id,
        label="original",
        audio_path=config.to_storage_path(clean_audio_path),
        db=db,
        effects_chain=None,
        is_default=not has_effects,
    )

    final_audio_path = str(clean_audio_path)

    if has_effects:
        from ..utils.effects import apply_effects, validate_effects_chain

        assert effects_chain is not None

        error_msg = validate_effects_chain(effects_chain)
        if error_msg:
            import logging
            logging.getLogger(__name__).warning("invalid effects chain, skipping: %s", error_msg)
            versions_mod.set_default_version(
                versions_mod.list_versions(generation_id, db)[0].id, db
            )
        else:
            processed_audio = apply_effects(audio, sample_rate, effects_chain)
            processed_path = config.get_generations_dir() / f"{generation_id}_processed.wav"
            save_audio(processed_audio, str(processed_path), sample_rate)
            final_audio_path = str(processed_path)
            versions_mod.create_version(
                generation_id=generation_id,
                label=versions_mod.TIMBRE_LABEL,
                audio_path=config.to_storage_path(processed_path),
                db=db,
                effects_chain=effects_chain,
                is_default=True,
                source_version_id=original.id,
            )

    return config.to_storage_path(final_audio_path)


async def generate_audio_sync(
    *,
    profile_id: str,
    text: str,
    language: str,
    engine: str,
    model_size: str,
    seed: Optional[int] = None,
    instruct: Optional[str] = None,
    normalize: bool = True,
    max_chunk_chars: Optional[int] = None,
    crossfade_ms: Optional[int] = None,
) -> bytes:
    """Run a TTS generation synchronously and return the resulting wav bytes.

    Unlike :func:`run_generation`, this path does not touch the
    ``generations`` table, enqueue work, or write anything to the
    generations directory. It's used by ``POST /profiles/{id}/speak``
    when the caller passes ``persist=false`` — they just want the audio
    back in the HTTP response without polluting their history.

    Loads the engine model on demand, runs ``generate_chunked``, optional
    normalize, then encodes in-memory via :func:`tts.audio_to_wav_bytes`
    (same helper ``/generate/stream`` uses).
    """
    from ..backends import (
        engine_needs_trim,
        engine_retries_runaway,
        get_tts_backend_for_engine,
        load_engine_model,
    )
    from ..utils.audio import has_tts_runaway, normalize_audio, trim_tts_output
    from ..utils.chunked_tts import generate_chunked_for_engine
    from . import tts

    bg_db = next(get_db())
    tts_model = get_tts_backend_for_engine(engine)

    trim_fn = trim_tts_output if engine_needs_trim(engine) else None
    runaway_detector = has_tts_runaway if engine_retries_runaway(engine) else None

    gen_kwargs: dict = dict(
        language=language,
        seed=seed,
        instruct=instruct,
        trim_fn=trim_fn,
        runaway_detector=runaway_detector,
    )
    if max_chunk_chars is not None:
        gen_kwargs["max_chunk_chars"] = max_chunk_chars
    if crossfade_ms is not None:
        gen_kwargs["crossfade_ms"] = crossfade_ms

    async def speak():
        await load_engine_model(engine, model_size)
        voice_prompt = await profiles.create_voice_prompt_for_profile(
            profile_id,
            bg_db,
            use_cache=True,
            engine=engine,
        )
        return await generate_chunked_for_engine(
            tts_model,
            text,
            voice_prompt,
            engine=engine,
            **gen_kwargs,
        )

    try:
        audio, sample_rate = await on_card_or_processor(speak)

        if normalize:
            audio = normalize_audio(audio)

        return tts.audio_to_wav_bytes(audio, sample_rate)
    finally:
        bg_db.close()
        release_generation_memory(tts_model)


def _save_regenerate(
    *,
    generation_id: str,
    version_id: Optional[str],
    audio,
    sample_rate: int,
    save_audio,
    db,
) -> str:
    """Save regeneration output as a new version with auto-label.

    Returns the audio path.
    """
    from . import versions as versions_mod

    import uuid as _uuid

    suffix = _uuid.uuid4().hex[:8]
    audio_path = config.get_generations_dir() / f"{generation_id}_{suffix}.wav"
    save_audio(audio, str(audio_path), sample_rate)

    # Count via DB query rather than list length to avoid TOCTOU race
    from ..database import GenerationVersion as DBGenerationVersion

    count = db.query(DBGenerationVersion).filter_by(generation_id=generation_id).count()
    label = f"take-{count + 1}"
    shown = versions_mod.get_default_version(generation_id, db)

    versions_mod.create_version(
        generation_id=generation_id,
        label=label,
        audio_path=config.to_storage_path(audio_path),
        db=db,
        effects_chain=None,
        is_default=True,
    )

    # the new take keeps the timbre of the one it replaces
    if shown and shown.effects_chain:
        redone = versions_mod.set_timbre(generation_id, [e.model_dump() for e in shown.effects_chain], db)
        if redone:
            return redone.audio_path

    return config.to_storage_path(audio_path)
