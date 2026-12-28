"""Every generated sound says it is synthetic: an inaudible Perth watermark and WAV metadata."""

from functools import lru_cache

import numpy as np
import soundfile as sf

from ..tuning import MARK_PIECE_S
from .model_lock import alone

TITLE = "Synthetic voice"
COMMENT = "Speech synthesis audio, not a recording of a person."


@lru_cache(maxsize=1)
@alone
def _watermarker():
    # Imported from its module: ``perth.PerthImplicitWatermarker`` is silently None when the import fails.
    from perth.perth_net.perth_net_implicit.perth_watermarker import PerthImplicitWatermarker

    return PerthImplicitWatermarker()


@alone
def watermark(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """Add the watermark. A failure raises: unmarked speech is never written.

    One minute at a time: marking a whole hour at once took about 0.55 GB of memory per minute.
    """
    piece = MARK_PIECE_S * sample_rate
    marker = _watermarker()
    starts = list(range(0, len(audio), piece))
    if len(starts) > 1 and len(audio) - starts[-1] < piece // 2:
        starts.pop()  # a last crumb could be too short to carry the mark: it goes with the piece before
    return np.concatenate([
        np.asarray(marker.apply_watermark(audio[start:end], sample_rate=sample_rate), dtype=np.float32)
        for start, end in zip(starts, [*starts[1:], len(audio)])
    ]) if starts else np.asarray(audio, dtype=np.float32)


def write_tagged(target, audio: np.ndarray, sample_rate: int, comment: str = COMMENT, fmt: str = "WAV", subtype: str = "PCM_16") -> None:
    """Write a sound file carrying the synthetic-voice notice. ``target`` is a path or a buffer."""
    channels = 1 if np.ndim(audio) == 1 else np.shape(audio)[1]
    with sf.SoundFile(target, "w", sample_rate, channels, subtype, format=fmt) as out:
        out.title = TITLE
        out.software = "voix-studio"
        out.comment = comment
        out.write(audio)
