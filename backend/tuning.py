"""Every setting of this copy that someone may want to change, in one place, with why it has that value.

Change a value here, then run ``python scripts/check.py``. Measurements were made on 2026-12-27 on an
RTX 3070 Ti 8 GB and a Ryzen 9 9900X3D.
"""

# --- Voice model ------------------------------------------------------------------------------------------
# The weights of the voice-cloning model, by the size shown in the app. To use other Qwen3-TTS weights
# (a fine-tune, a newer release), change them HERE only; the download list and the loader both read this.
# Weights must be usable in a sold game (both below are Apache-2.0).
VOICE_MODELS = {
    "1.7B": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
    "0.6B": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
}
# Engines removed from this copy: OmniVoice (CC-BY-NC weights), TADA (Llama 3.2 licence with conditions),
# LuxTTS (removed on request), multilingual Chatterbox (fetches a file from github.com when first loaded).
HIDDEN_ENGINES = {"omnivoice", "luxtts", "tada", "chatterbox"}

# --- Hardware ---------------------------------------------------------------------------------------------
LARGE_MODEL_MB = 7900      # card memory from which the 1.7B model is recommended (8 GB cards report less)
SMALL_CARD_MB = 4000       # under this the app says the card is too small and uses the processor
SECONDS_WITH_CARD = "5"    # shown to the person: seconds per short sentence, measured
SECONDS_WITHOUT = "20-30"
IDLE_UNLOAD_S = 180        # models are unloaded after this long without use (frees about 3 GB of memory)

# --- Game lines -------------------------------------------------------------------------------------------
MAX_LINES = 1000           # rows in an imported table
MAX_TEXT = 500             # characters in one line
# Tones are not a model feature: a profile named « Name (tone) » is the tone « tone » of the voice « Name ».
# The screens take their list from app/src/lib/tones.ts and their words from app/src/i18n/locales/{fr,en}
# (gameLines.tones): change those together with this one.
TONES = ("neutral", "calm", "excited", "angry", "laugh")
TONE_ALIASES = {"": "neutral", "auto": "neutral", "laughing": "laugh",
                "neutre": "neutral", "calme": "calm", "excite": "excited",  # reads older French files
                "enerve": "angry", "rire": "laugh"}  # reads older French files

# --- Likeness and recordings ------------------------------------------------------------------------------
# Measured on one voice and eight public-domain readers: one speaker scored >= 0.87 across a recording,
# two speakers <= 0.77; a voice against itself had a median of 0.84, another person 0.69 at most.
SEVERAL_SPEAKERS_BELOW = 0.82
VERY_CLOSE = 0.80
CLOSE = 0.72
# Under this much speech the score means nothing (real clips marked « far » 47 % of the time at 1 s).
MIN_SPEECH_S = 1.5

# --- Synthetic-voice mark ---------------------------------------------------------------------------------
# The watermark is applied in pieces of this length so memory does not grow with the length of the sound.
MARK_PIECE_S = 60

# NVIDIA compute capabilities the pack has kernels for: from the first, below the second (cu126: sm_50 to sm_90).
CARD_GENERATIONS = (5.0, 10.0)
