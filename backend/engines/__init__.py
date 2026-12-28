"""The engines written for this app: one file each, one line here.

To add one, copy the shape of ``base.VoiceEngine`` into ``backend/engines/<name>.py`` as ``class Engine(VoiceEngine)``,
then import the file below and put its class in ``ENGINES``. Nothing else: the models screen, the choice of a model,
the voices, the game lines and the API read it from here. The watermark is put by the app on every sound.
"""

from .base import Recording, VoiceEngine  # noqa: F401

# A written list, not a search in the folder: only what was reviewed runs, and the installer sees every file
ENGINES: list[type[VoiceEngine]] = []


def entries() -> list[dict]:
    return [engine.entry() for engine in ENGINES]


def find(engine: str) -> type[VoiceEngine]:
    return next(e for e in ENGINES if e.entry()["id"] == engine)
