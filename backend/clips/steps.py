"""The steps that need a model: a few declarations, ``load``, one method, ``unload``.

    class MySeparator(Separator):
        name, licence = "Example", "mit"

        def load(self, folder, device): ...
        def voice(self, sound): return the_voice_alone

Same shape as the engines that speak. To replace a step, write a class of its kind and put it in ``STEPS``: the
screen, the downloads and the work read it from there. One model is in memory at a time: ``load``, the method for
every clip, ``unload``. Every method is a plain function, called in a thread. Heavy libraries are imported inside
``load``. Sound is float32, -1 to 1.
"""

import re
from pathlib import Path
from typing import ClassVar, NamedTuple, Optional

import numpy as np

SPEECH_RATE = 16000  # what the steps that listen receive, mono


class Speech(NamedTuple):
    """Somebody speaks, in seconds."""

    start: float
    end: float
    together: bool = False  # two people at once somewhere in it


class Step:
    name: ClassVar[str]
    licence: ClassVar[str]  # of the weights, as their page writes it

    # Weights: downloaded when the person asks, at this version, and checked
    repo: ClassVar[str] = ""
    revision: ClassVar[str] = ""  # the 40 characters of a commit
    files: ClassVar[dict[str, tuple[int, str]]] = {}  # file name -> (size in bytes, sha256)

    def load(self, folder: Optional[Path], device: str) -> None:
        """Read the weights in ``folder`` (None when the step declares no file)."""

    def unload(self) -> None:
        """Drop the model: the memory of the card is freed after it."""

    @classmethod
    def size(cls) -> int:
        return sum(size for size, _ in cls.files.values())


class Separator(Step):
    """Takes the music, the game and the noise away."""

    def voice(self, sound: np.ndarray) -> np.ndarray:
        """The voice alone, same shape: (2, samples) at 44100 per second. Called on pieces of a few seconds."""
        raise NotImplementedError


class EchoRemover(Step):
    def dry(self, sound: np.ndarray, rate: int) -> np.ndarray:
        """The same mono sound with less echo, same length."""
        raise NotImplementedError


class SpeechFinder(Step):
    def speech(self, sound: np.ndarray) -> list[Speech]:
        """Where somebody speaks, in order."""
        raise NotImplementedError


class VoicePrinter(Step):
    def voice_print(self, sound: np.ndarray) -> np.ndarray:
        """A vector of length 1: the closer two of them, the more it is the same person."""
        raise NotImplementedError


class SoundTagger(Step):
    def tags(self, sound: np.ndarray) -> dict[str, float]:
        """Probability of ``laugh``, ``shout`` and ``music``."""
        raise NotImplementedError


class Writer(Step):
    def written(self, sound: np.ndarray) -> str:
        """What is said, ``""`` when nothing is."""
        raise NotImplementedError


KINDS: dict[str, type[Step]] = {
    "voice_alone": Separator, "echo": EchoRemover, "speech": SpeechFinder, "who": VoicePrinter, "sounds": SoundTagger,
    "words": Writer,
}

# The step used for each kind. A written list, not a search in a folder: only what was reviewed runs.
STEPS: dict[str, type[Step]] = {}


def check(kind: str, step: type[Step]) -> None:
    """Refuse a step whose declarations would let something unknown run."""
    if not issubclass(step, KINDS[kind]):
        raise ValueError(f"{step.__name__} is not a {KINDS[kind].__name__}")
    if not getattr(step, "licence", ""):
        raise ValueError(f"{step.name}: a step without a clear licence is not used")
    if step.files and not (step.repo and re.fullmatch("[0-9a-f]{40}", step.revision)):
        raise ValueError(f"{step.name}: its files need a repository and a fixed version")
    for name, (size, digest) in step.files.items():
        if not re.fullmatch(r"\w[\w.-]*(/\w[\w.-]*)*", name) or size <= 0 or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"{step.name}: {name} needs a plain name, a size and a sha256")
