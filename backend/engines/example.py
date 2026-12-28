"""A complete engine in one page, to copy. It hums vowels with numpy: no model, no download, nobody's voice.

It only shows in the development app (`dev`). To write yours:

1. Copy this file to ``backend/engines/<name>.py`` and change what is inside.
2. Add its class to ``ENGINES`` in ``backend/engines/__init__.py``.
3. Run ``dev`` to see it in the app, then ``dev check``: backend/tests/test_engines.py tries every engine of the list.

What each declaration means is written in base.py.
"""

import numpy as np

from .base import VoiceEngine

RATE = 24000
VOWELS = [(730, 1090, 2440), (270, 2290, 3010), (530, 1840, 2480), (300, 870, 2240), (660, 1720, 2410)]


def hum(text: str, pitch: float) -> np.ndarray:
    """One vowel for every four letters, at ``pitch`` hertz: harmonics, louder near the resonances of the vowel."""
    size, pieces = RATE // 4, []
    time = np.arange(size) / RATE
    for number in range(max(4, len(text) // 4)):
        harmonics = np.arange(1, int(4000 / pitch)) * pitch * (1 + 0.1 * np.sin(number))
        loud = sum(1 / (1 + ((harmonics - top) / 90) ** 2) for top in VOWELS[number % 5]) / harmonics**0.5
        pieces.append((loud[:, None] * np.sin(2 * np.pi * harmonics[:, None] * time)).sum(0) * np.hanning(size) ** 0.5)
    sound = np.concatenate(pieces)
    return (0.4 * sound / np.abs(sound).max()).astype(np.float32)


class Engine(VoiceEngine):
    name = "Example"
    can = "voices"  # it has its own voices; "copy" would receive a Recording, "design" a description
    voices = ["Low", "High"]
    languages = ["en"]
    licence = "mit"
    # An engine with weights also declares repo, revision and files. The app downloads and checks them, then calls
    # load(folder, device): import torch there, not at the top of the file, and keep the model in self.

    def speak(self, text, voice, language, seed, instruct):
        # Only a voice of the list arrives here. What the engine cannot say is a ValueError, never another voice.
        return hum(text, {"Low": 110, "High": 200}[voice]), RATE  # the app adds the watermark and writes the file
