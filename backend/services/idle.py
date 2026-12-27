"""Give the memory back: models are unloaded after a while without any generation."""

import asyncio
import gc
import logging
import os
import time

from .. import tuning
from ..utils.tasks import get_task_manager

logger = logging.getLogger(__name__)

IDLE_UNLOAD_S = int(os.environ.get("VOIX_IDLE_UNLOAD_S") or tuning.IDLE_UNLOAD_S)
_last = time.monotonic()


def touch() -> None:
    global _last
    _last = time.monotonic()


def due(now: float) -> bool:
    return now - _last >= IDLE_UNLOAD_S and not get_task_manager().get_active_generations()


async def watch() -> None:
    from ..backends import unload_all_loaded_models

    while True:
        await asyncio.sleep(min(10, IDLE_UNLOAD_S))
        if not due(time.monotonic()):
            continue
        # waits for any running model call, so it cannot pull a model from under a generation
        unloaded = await asyncio.to_thread(unload_all_loaded_models)
        if unloaded:
            gc.collect()
            logger.info("Idle for %d s: unloaded %s", IDLE_UNLOAD_S, ", ".join(unloaded))
        touch()
