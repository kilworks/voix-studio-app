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
# Which card gets the graphics engine and which model: backend/hardware_rules.json.
LARGE_MODEL_RAM_GB = 24    # without a card in use, under this the app warns before the 1.7B model is loaded
SECONDS_WITH_CARD = "10"   # shown to the person: seconds per short sentence (4 to 5 s of speech), measured
SECONDS_WITHOUT = "17-24"  # Qwen 0.6B, measured on one fast PC (Ryzen 9 9900X3D); « Test one sentence » gives the real one
IDLE_UNLOAD_S = 180        # models are unloaded after this long without use (frees about 3 GB of memory)

# --- Game lines -------------------------------------------------------------------------------------------
MAX_LINES = 1000           # rows in an imported table
MAX_TEXT = 500             # characters in one line
# Tones are not a model feature: a profile named « Name (tone) » is the tone « tone » of the voice « Name ».
# The screens take their list from app/src/lib/tones.ts and their words from app/src/i18n/locales/{fr,en}
# (gameLines.tones): change those together with this one.
# Angry and laugh are not offered: the models cannot do them, even from an angry recording.
TONES = ("neutral", "calm", "excited")
# Offered by an older version: the sounds already made in them stay in the projects and in the export.
OLD_TONES = ("angry", "laugh")
TONE_ALIASES = {"": "neutral", "auto": "neutral", "laughing": "laugh",
                "neutre": "neutral", "calme": "calm", "excite": "excited",  # reads older French files
                "enerve": "angry", "rire": "laugh"}  # reads older French files

# --- A voice from clips -----------------------------------------------------------------------------------
CLIPS_MAX = 50             # files for one voice
CLIPS_SHORTEST_S = 3       # under this there is no part long enough
CLIPS_LONGEST_S = 30 * 60  # a longer clip would not fit in the memory of a small PC
CLIPS_FREE_MB = 1024       # left free on the disk whatever happens
CLIPS_WRITTEN = 40         # best parts whose words are written, the others are not needed
CLIPS_TRY_RECORDINGS = 3   # recordings tried before one is kept
CLIPS_TRY_LINES = 2        # lines said with each of them, 4 at most
CLIPS_OTHERS = 0.25        # how close a voice is to people who are not in the clips. shortcut: a middle value of
                           # another project of ours (0.10 to 0.35), to be measured with this voice print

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
