"""
Serial generation queue — ensures only one TTS inference runs at a time
to avoid GPU contention.
"""

import asyncio
import logging
import sys
from dataclasses import dataclass
from typing import Coroutine, Literal

from ..utils.problems import CANCELLED, explain
from ..utils.tasks import get_task_manager

logger = logging.getLogger(__name__)

# Keep references to fire-and-forget background tasks to prevent GC
_background_tasks: set = set()


@dataclass
class GenerationJob:
    """Queued generation work plus the generation ID it belongs to."""

    generation_id: str
    coro: Coroutine


# Generation queue — serializes TTS inference to avoid GPU contention
_generation_queue: asyncio.Queue = None  # type: ignore  # initialized at startup
_generation_worker_task: asyncio.Task | None = None
_queued_generation_ids: set[str] = set()
_running_generation_tasks: dict[str, asyncio.Task] = {}
_cancelled_generation_ids: set[str] = set()
# Arrival order of queued IDs, so the UI can show how far back a job is.
_queue_order: list[str] = []


def is_idle() -> bool:
    """Nothing is being made, waiting or downloaded: the server can restart without losing it."""
    clips = sys.modules.get("backend.clips.work")  # voices made from clips have their own workers; absent until used
    helpers = sys.modules.get("backend.clips.weights")  # and their own download
    return not (
        _queued_generation_ids
        or _running_generation_tasks
        or get_task_manager().get_pending_downloads()
        or (clips and clips._running)
        or (helpers and helpers._download and helpers._download.is_alive())
    )


def create_background_task(coro) -> asyncio.Task:
    """Create a background task and prevent it from being garbage collected."""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def _generation_worker():
    """Worker that processes generation tasks one at a time."""
    while True:
        job = await _generation_queue.get()
        if job.generation_id in _queue_order:
            _queue_order.remove(job.generation_id)
        try:
            if job.generation_id in _cancelled_generation_ids:
                _cancelled_generation_ids.discard(job.generation_id)
                job.coro.close()
                continue

            task = asyncio.create_task(job.coro)
            _running_generation_tasks[job.generation_id] = task
            _queued_generation_ids.discard(job.generation_id)
            try:
                await task
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise
                # Cancelled before its first step, the job could not write that itself
                await _force_fail_if_active(job.generation_id, CANCELLED)
        except Exception as e:
            logger.exception("a sound of the queue broke")
            await _force_fail_if_active(
                job.generation_id,
                explain(e),
            )
        finally:
            _running_generation_tasks.pop(job.generation_id, None)
            _queued_generation_ids.discard(job.generation_id)
            _generation_queue.task_done()


async def _force_fail_if_active(generation_id: str, error: str) -> None:
    """Best-effort recovery — flip an active row to failed if the worker
    bailed before writing a terminal status. Catches the case where the gen
    coroutine's own status-write raised (e.g. SQLite lock contention)."""
    try:
        from ..database import Generation as DBGeneration, get_db
        from . import history

        db = next(get_db())
        try:
            gen = db.query(DBGeneration).filter_by(id=generation_id).first()
            if gen is None:
                return
            if (gen.status or "completed") not in ("loading_model", "generating"):
                return
            await history.update_generation_status(
                generation_id=generation_id,
                status="failed",
                db=db,
                error=error,
            )
        finally:
            db.close()
    except Exception:
        logger.exception("could not mark a sound as failed")


def enqueue_generation(generation_id: str, coro):
    """Add a generation coroutine to the serial queue."""
    if _generation_queue is None:
        raise RuntimeError("Generation queue has not been initialized")

    _queued_generation_ids.add(generation_id)
    _queue_order.append(generation_id)
    _generation_queue.put_nowait(GenerationJob(generation_id=generation_id, coro=coro))


def get_queue_position(generation_id: str) -> int | None:
    """How many jobs are ahead of this one: 0 while it runs, None if it is not queued."""
    if generation_id in _running_generation_tasks:
        return 0
    if generation_id not in _queued_generation_ids:
        return None
    waiting = [gid for gid in _queue_order if gid in _queued_generation_ids]
    # Everything still waiting ahead of it, plus the job that is running now.
    return waiting.index(generation_id) + (1 if _running_generation_tasks else 0)


def cancel_generation(generation_id: str) -> Literal["queued", "running"] | None:
    """Cancel a queued or running generation if it is still active."""
    running_task = _running_generation_tasks.get(generation_id)
    if running_task is not None:
        running_task.cancel()
        return "running"

    if generation_id in _queued_generation_ids:
        _queued_generation_ids.discard(generation_id)
        _cancelled_generation_ids.add(generation_id)
        return "queued"

    return None


def init_queue(force: bool = False):
    """Initialize the generation queue and start the worker.

    Must be called once during application startup (inside a running event loop).
    """
    global _generation_queue, _generation_worker_task
    global _queued_generation_ids, _running_generation_tasks, _cancelled_generation_ids
    global _queue_order

    if _generation_worker_task is not None and not _generation_worker_task.done():
        if not force:
            return
        _generation_worker_task.cancel()
        for task in list(_running_generation_tasks.values()):
            task.cancel()

    _generation_queue = asyncio.Queue()
    _queued_generation_ids = set()
    _running_generation_tasks = {}
    _cancelled_generation_ids = set()
    _queue_order = []
    _generation_worker_task = create_background_task(_generation_worker())
