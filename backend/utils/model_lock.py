"""One model is loaded, unloaded or computing at a time in the whole engine.

While ``transformers`` builds a model it changes torch for the whole process (weights on a device that does not
exist, another precision). Two loadings together step on each other, and torch stays broken until the engine is
restarted: every sound after that failed with « unsupported scalarType ». Cancelling does not stop a loading,
which goes on in its thread, so the next sound used to start a second one beside it. A model already loaded is no
safer: it computes with a torch that the loading of another one is changing. So both take the same lock.

A download changes nothing in torch and can last an hour: it runs before, under a lock of its own.
"""

import asyncio
import contextvars
import functools
import logging
import threading

logger = logging.getLogger(__name__)

# Taken in worker threads only: on the event loop it would freeze the server for the time of a loading.
# Reentrant, because a loading unloads the previous size itself.
MODEL_LOCK = threading.RLock()

# One download at a time: the progress bars of huggingface_hub are followed for the whole process
DOWNLOAD_LOCK = threading.Lock()

# Set when the person cancels a call that goes on behind (see ``backends._counted``)
CANCELLED: contextvars.ContextVar = contextvars.ContextVar("cancelled", default=None)


def alone(fn):
    """The call waits for the model work already running."""

    @functools.wraps(fn)
    def locked(*args, **kwargs):
        with MODEL_LOCK:
            return fn(*args, **kwargs)

    return locked


async def run_alone(work, *args, lock=MODEL_LOCK):
    """Run ``work(*args)`` in a thread once no other model works. Cancelled while it waits, it never starts."""
    stop = CANCELLED.get() or threading.Event()

    def in_thread():
        while not lock.acquire(timeout=0.05):
            if stop.is_set():
                return False, None
        try:
            return (False, None) if stop.is_set() else (True, work(*args))
        finally:
            lock.release()

    try:
        ran, result = await asyncio.to_thread(in_thread)
    except asyncio.CancelledError:
        stop.set()
        raise
    if not ran:
        raise asyncio.CancelledError
    return result


async def load_alone(backend, ready, load, *args) -> None:
    """Run ``load(*args)`` alone, unless ``ready()`` says the model is there once the turn comes.

    Cancelled while it runs, it finishes and the model is kept for the next sound. Failed, it leaves no half
    model behind.
    """

    def work():
        if ready():
            return
        backend.unload_model()  # another size
        try:
            load(*args)
        except BaseException:
            try:
                backend.unload_model()
            except Exception:
                logger.exception("could not clear a model that failed to load")
            raise

    await run_alone(work)
