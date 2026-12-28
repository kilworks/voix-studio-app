"""What an engine is: a few declarations, ``load`` and ``speak``.

    class Engine(VoiceEngine):
        name = "Example"
        can = "voices"
        voices = ["Low", "High"]
        licence = "mit"

        def load(self, folder, device): ...
        def speak(self, text, voice, language, seed, instruct): return audio, sample_rate

``load`` and ``speak`` are plain functions: the app calls them in a thread, one model at a time. An engine writes no
file and puts no watermark: every sound goes through ``generate_chunked``, which does it and gives no sound without it.
Heavy libraries are imported inside ``load`` and ``speak``, or the app starts slowly for everyone.
"""

import re
from pathlib import Path
from typing import ClassVar, Literal, NamedTuple, Optional, Union

import numpy as np

SAFE_WEIGHTS = (".safetensors", ".onnx", ".json", ".txt")


class Recording(NamedTuple):
    path: str
    text: str  # what is said in it


class VoiceEngine:
    name: ClassVar[str]
    can: ClassVar[Literal["copy", "voices", "design"]]  # copies a recording, has its own voices, or follows a description
    voices: ClassVar[list[str]] = []  # names of its own voices
    languages: ClassVar[list[str]] = ["en"]
    licence: ClassVar[str]  # of the weights, as Hugging Face writes it: it must allow a sold game
    instruct: ClassVar[bool] = False  # reads a tone written in words

    # Weights, when it needs some: downloaded when the person asks, at this version, and checked
    repo: ClassVar[str] = ""
    revision: ClassVar[str] = ""  # the 40 characters of a commit
    files: ClassVar[dict[str, tuple[int, str]]] = {}  # file name -> (size in bytes, sha256)

    def load(self, folder: Optional[Path], device: str) -> None:
        """Read the weights in ``folder`` (None when the engine declares no file)."""

    def speak(
        self, text: str, voice: Union[str, Recording], language: str, seed: Optional[int], instruct: Optional[str]
    ) -> tuple[np.ndarray, int]:
        """The sound (mono, float32, -1 to 1) and its sample rate.

        ``voice`` is the name of one of ``voices``, a ``Recording`` or a description, as ``can`` says. A voice that
        cannot be done is a ``ValueError``, never another voice.
        """
        raise NotImplementedError

    def unload(self) -> None:
        """Drop the model: the app frees the memory of the card after it."""

    @classmethod
    def entry(cls) -> dict:
        """The declarations, in the form of an added model (services/added_models.py)."""
        from ..services.added_models import PREFIX, download_folder

        if cls.can not in ("copy", "voices", "design") or (cls.can == "voices") != bool(cls.voices):
            raise ValueError(f"{cls.name}: « can » is copy, voices or design, and only « voices » names its voices")
        for name in cls.files:
            if not name.endswith(SAFE_WEIGHTS) or not re.fullmatch(r"\w[\w.-]*(/\w[\w.-]*)*", name):
                raise ValueError(f"{cls.name}: {name} is not a safetensors, onnx or text file")
        if cls.files and not (cls.repo and re.fullmatch("[0-9a-f]{40}", cls.revision)):
            raise ValueError(f"{cls.name}: its files need a repository and a fixed version")
        slug = cls.__module__.rsplit(".", 1)[-1].replace("_", "-").lower()
        engine = f"{PREFIX}{cls.can}-{slug}"
        entry = {
            "id": engine, "source": "app", "engine": "app", "family": cls.name, "name": cls.name, "can": cls.can,
            "voices": cls.voices, "languages": cls.languages, "licence": cls.licence, "instruct": cls.instruct,
            "licence_url": f"https://huggingface.co/{cls.repo}" if cls.repo else None,
            "repo": cls.repo, "revision": cls.revision,
            "files": {name: size for name, (size, _) in cls.files.items()},
            "sha256": {name: digest for name, (_, digest) in cls.files.items()},
            "size_mb": round(sum(size for size, _ in cls.files.values()) / 1e6),
        }
        if cls.files:
            entry["folder"] = download_folder(engine)
        return entry
