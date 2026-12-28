"""Who is speaking: several people in one recording, and how close a sound is to the voice.

Uses Chatterbox's small voice encoder (MIT weights, 6 MB). Thresholds were measured on one voice
and eight public-domain readers (2026-12-27): one speaker scored 0.87 or more, two speakers 0.77 or
less; a voice against itself had a median of 0.84, other people 0.69 at most.
"""

from functools import lru_cache
from pathlib import Path

import numpy as np

from ..tuning import CLOSE, MIN_SPEECH_S, SEVERAL_SPEAKERS_BELOW as SEVERAL_BELOW, VERY_CLOSE
from ..utils.model_lock import MODEL_LOCK, alone

RATE = 16000
# shipped with the build; a source checkout fetches it once
BUNDLED = Path(__file__).resolve().parent.parent / "assets" / "ve.safetensors"


@lru_cache(maxsize=1)
def _encoder():
    from chatterbox.models.voice_encoder import VoiceEncoder
    from huggingface_hub import hf_hub_download
    from safetensors.torch import load_file

    from ..utils.hf_offline_patch import force_offline_if_cached

    try:
        weights = BUNDLED if BUNDLED.is_file() else hf_hub_download("ResembleAI/chatterbox", "ve.safetensors", local_files_only=True)
    except Exception:  # first use: 6 MB, fetched once because the person added a recording
        with force_offline_if_cached(False, "voice encoder"):
            weights = hf_hub_download("ResembleAI/chatterbox", "ve.safetensors")
    with MODEL_LOCK:  # never during the download
        encoder = VoiceEncoder()
        encoder.load_state_dict(load_file(weights))
        return encoder.eval()


def _embed(audio: np.ndarray) -> np.ndarray:
    return _vector(_encoder(), audio)


@alone
def _vector(encoder, audio: np.ndarray) -> np.ndarray:
    import torch

    threads = torch.get_num_threads()
    # one thread: this small LSTM took 16 s on 12 threads and 0.1 s on one (measured, Windows)
    torch.set_num_threads(1)
    try:
        vector = encoder.embeds_from_wavs([audio], sample_rate=RATE)[0]
    finally:
        torch.set_num_threads(threads)
    return vector / np.linalg.norm(vector)


def _load(path) -> np.ndarray:
    import librosa

    return librosa.load(str(path), sr=RATE, mono=True)[0]


def several_speakers(path) -> bool:
    """Split 3-second windows around the two that differ most, then compare the two groups."""
    audio = _load(path)
    size = 3 * RATE
    if len(audio) < 2 * size:
        return False  # too short to tell
    windows = np.array([_embed(audio[i : i + size]) for i in range(0, len(audio) - size + 1, size // 2)])
    similarity = windows @ windows.T
    first, second = np.unravel_index(np.argmin(similarity), similarity.shape)
    group = similarity[first] >= similarity[second]
    if group.all() or not group.any():
        return False
    a, b = windows[group].mean(0), windows[~group].mean(0)
    return float(a @ b / np.linalg.norm(a) / np.linalg.norm(b)) < SEVERAL_BELOW


def same_voice(audio: np.ndarray, rate: int, reference: str) -> bool:
    """Whether a sound is spoken by the voice of a recording. Too short to tell counts as no."""
    import librosa

    sound = librosa.resample(audio, orig_sr=rate, target_sr=RATE)
    if len(librosa.effects.trim(sound, top_db=30)[0]) < MIN_SPEECH_S * RATE:
        return False
    return float(_embed(sound) @ _embed(_load(reference))) >= CLOSE


@lru_cache(maxsize=2048)
def likeness(sound: str, references: tuple) -> dict:
    """Score of a sound against the voice's own recordings, with a level a person can read."""
    import librosa

    speech = librosa.effects.trim(_load(sound), top_db=30)[0]
    if len(speech) < MIN_SPEECH_S * RATE:
        return {"score": None, "level": "short"}
    voice = np.mean([_embed(_load(path)) for path in references], axis=0)
    score = float(_embed(_load(sound)) @ voice / np.linalg.norm(voice))
    level = "very_close" if score >= VERY_CLOSE else "close" if score >= CLOSE else "far"
    return {"score": round(score, 2), "level": level}
