"""What decides: who is the person, which parts are good, is the voice good enough. No model, no file.

Taken from another project of ours with its thresholds, measured there on real clips of people who agreed. They hold
for ECAPA voice prints: another ``VoicePrinter`` needs its own. A part says why it is not used with a short code, that
the screen puts into words.
"""

import functools
import re
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

# --- who speaks -----------------------------------------------------------------------------------------------
SAME_PERSON = 0.45   # a part against the middle of a person already found
SAME_MIDDLE = 0.70   # two groups are one person: 0.77 and more for one person, 0.42 at most for two (measured)
NEAR = 0.50          # a part against the person chosen
LEAD = 0.10          # and that much closer to them than to anybody else
SAME_WINDOW = 0.25   # each window of a part: shows somebody else cutting in
WINDOW_S = 1.5
SAME_CLIP = 0.60     # one clip against all the others: under it, somebody similar speaks there
PRESENT_S = 3.0      # a person is in a clip from this much speech

# --- good parts -----------------------------------------------------------------------------------------------
KEEP_ORIGINAL_DB = 15.0  # the voice this far above the rest: the original is kept, separating harms the timbre a little
BACKGROUND_DB = 6.0      # under it the background is still heard
FLOOR_DB = 15.0          # speech against the quietest moments: small when a steady noise stays
LAUGH, SHOUT, MUSIC = 0.3, 0.2, 0.2  # probabilities from which a part is set aside
SHORT_S = 1.0
LONGEST_S = 12.0  # a part
# The sound with less echo is used when enough was taken away and the voice stayed the same. On made-up sounds: -11 to
# -18 dB with an echo, under -50 dB without. shortcut: set again on real clips, neither is measured there
ECHO_DB, DRY_SAME = -25.0, 0.90
REFERENCE_PART_S = 3.0   # a shorter part does not go in the recording of the voice
WORDS_PER_S = (0.8, 6.0)  # outside, the words written are not the ones said, or nobody could copy the pace
RECORDING_S = (10.0, 30.0)
CHECK_PARTS, CHECK_S = 4, 10.0  # set aside to judge, never used in the recording

# --- is the voice good enough ---------------------------------------------------------------------------------
WORDS_MIN = 85.0         # percent of the words heard again in what the voice says
PART_OF_REAL = 0.8       # likeness, as a share of what a real part of the person gets
ABOVE_OTHERS = 0.2       # and that much above other people
PITCH_SEMITONES = 2.0    # further than this from the real pitch: set aside when another one is closer
NOISE = 0.025            # closer than this, two tries are equal: another draw would swap them
TIES = ("short", "other", "long", "steady", "varied", "chosen")

# --- tones ----------------------------------------------------------------------------------------------------
TONE_S = 5.0             # speech needed in a tone to offer it
TONE_MIN_SEMITONES = 1.0
TONE_SHARE = 0.5         # the voice must move by this share of the real gap, the same way

TRY_LINES = (
    "I ordered a coffee about twenty minutes ago and I'm still waiting for it.",
    "Listen to me, we are not turning around until we find that lighthouse.",
    "The train leaves at seven thirty, so nobody is sleeping in tomorrow.",
    "Honestly, this might be the strangest little town we have ever walked through.",
)
CHECK_LINES = (
    "Somebody just gave fifty dollars and asked me to sing in the middle of the street.",
    "My phone is at nine percent and the charger is somewhere in the other backpack.",
    "If the weather holds up, we'll take the boat out and see what happens.",
    "Thank you all for coming tonight, I will see you again on Wednesday.",
)


@dataclass(eq=False)  # a part is itself: prints cannot be compared with ==
class Part:
    """Somebody speaking, in one clip."""

    id: str
    clip: str
    start: float
    end: float
    print: np.ndarray
    windows: list = field(default_factory=list)  # one print per WINDOW_S
    background_db: float = 100.0  # the voice above everything else
    floor_db: float = 100.0
    separated: bool = False  # the voice taken out of the background, not the original
    clipped: bool = False
    dry: bool = False  # heard with less echo
    together: bool = False
    tags: dict = field(default_factory=dict)
    words: Optional[str] = None
    language: Optional[str] = None
    pitch: float = 0.0  # Hz, 0 when it cannot be measured
    energy: Optional[float] = None  # dB, over the voiced moments
    tone: str = "neutral"
    person: Optional[int] = None

    @property
    def seconds(self) -> float:
        return self.end - self.start


def join(speech, longest: float = LONGEST_S) -> list:
    """Speech cut by a short breath is one part, up to ``longest`` seconds. Under SHORT_S it is dropped."""
    joined: list = []
    for piece in speech:
        last = joined[-1] if joined else None
        same = last and piece.together == last.together  # two people at once: that moment only is set aside
        if same and piece.start - last.end < 0.4 and piece.end - last.start <= longest:
            joined[-1] = last._replace(end=piece.end)
        else:
            joined.append(piece)
    return [p for p in joined if p.end - p.start >= SHORT_S]


def background_db(sound: np.ndarray, voice: np.ndarray) -> float:
    """How far the voice is above everything else."""
    return float(10 * np.log10((np.mean(voice**2) + 1e-10) / (np.mean((sound - voice) ** 2) + 1e-10)))


def floor_db(sound: np.ndarray, rate: int) -> float:
    """Speech against the quietest moments."""
    size = rate // 50
    count = len(sound) // size
    if count < 10:
        return 0.0
    level = np.sqrt(np.mean(sound[: count * size].reshape(count, size) ** 2, axis=1) + 1e-12)
    return float(20 * np.log10(np.percentile(level, 95) / np.percentile(level, 3)))


def seconds(parts) -> float:
    return sum(p.seconds for p in parts)


def middle(parts) -> np.ndarray:
    total = sum(p.print * p.seconds for p in parts)
    return total / (np.linalg.norm(total) + 1e-9)


# --- who speaks -----------------------------------------------------------------------------------------------


def people(parts) -> list[list[Part]]:
    """The people heard, the most present first: in the most clips, then for the longest time.

    shortcut: each part goes to the nearest middle, long parts first; move to a real diarisation if voices get mixed.
    """
    groups: list[list[Part]] = []
    totals: list[np.ndarray] = []
    for part in sorted(parts, key=lambda p: -p.seconds):
        scores = [float(part.print @ t / np.linalg.norm(t)) for t in totals]
        if scores and max(scores) >= SAME_PERSON:
            nearest = int(np.argmax(scores))
            groups[nearest].append(part)
            totals[nearest] = totals[nearest] + part.print * part.seconds
        else:
            groups.append([part])
            totals.append(part.print * part.seconds)
    # The same person at a desk and outdoors makes two groups
    while True:
        big = [i for i, g in enumerate(groups) if seconds(g) >= 10]
        pairs = [(float(middle(groups[a]) @ middle(groups[b])), a, b) for a in big for b in big if a < b]
        if not pairs or max(pairs)[0] < SAME_MIDDLE:
            break
        _, a, b = max(pairs)
        groups[a] += groups.pop(b)

    def presence(group):
        clips: dict[str, float] = {}
        for p in group:
            clips[p.clip] = clips.get(p.clip, 0) + p.seconds
        return sum(s >= PRESENT_S for s in clips.values()), seconds(group)

    groups.sort(key=presence, reverse=True)
    for number, group in enumerate(groups):
        for part in group:
            part.person = number
    return groups


def own_stretch(part: Part, person: np.ndarray) -> Optional[tuple[float, float]]:
    """(start, end) of the longest stretch where only this person speaks, None under REFERENCE_PART_S."""
    good = [float(w @ person) >= SAME_WINDOW for w in part.windows]
    if all(good):
        return part.start, part.end
    start = best_start = best_end = 0
    for i, ok in enumerate([*good, False]):
        if not ok:
            if i - start > best_end - best_start:
                best_start, best_end = start, i
            start = i + 1
    if (best_end - best_start) * WINDOW_S < REFERENCE_PART_S:
        return None
    end = part.end if best_end == len(good) else part.start + best_end * WINDOW_S
    return part.start + best_start * WINDOW_S, end


def clips_with_somebody_else(parts) -> set[str]:
    """Clips whose voice is far from the voice of all the others. With two clips nothing says which one is right."""
    clips: dict[str, list[Part]] = {}
    for p in parts:
        clips.setdefault(p.clip, []).append(p)
    if len(clips) < 3:
        return set()
    return {
        clip for clip, own in clips.items()
        if float(middle(own) @ middle([p for p in parts if p.clip != clip])) < SAME_CLIP
    }


# --- good parts -----------------------------------------------------------------------------------------------


def words_per_second(part: Part) -> Optional[float]:
    if not part.words:
        return None
    # Japanese, Chinese and Thai are written without spaces: about 2.5 characters per word
    count = len(part.words) / 2.5 if part.language in ("ja", "zh", "th") else len(part.words.split())
    return count / max(part.seconds, 0.1)


def why_not(part: Part, person: np.ndarray, others=(), strange_clips=()) -> Optional[str]:
    """The first reason not to use a part, None for a good one."""
    likeness = float(part.print @ person)
    if likeness < NEAR or any(likeness - float(part.print @ o) < LEAD for o in others):
        return "somebody_else"
    if part.together or (part.windows and own_stretch(part, person) != (part.start, part.end)):
        return "together"
    if part.clip in strange_clips:
        return "somebody_else"
    for tag, limit in (("laugh", LAUGH), ("shout", SHOUT), ("music", MUSIC)):
        if part.tags.get(tag, 0) >= limit:
            return tag
    if part.clipped:
        return "clipped"
    if part.background_db < BACKGROUND_DB or part.floor_db < FLOOR_DB:
        return "noise"
    if part.words is not None and not part.words.strip():
        return "no_words"
    pace = words_per_second(part)
    if pace is not None and not WORDS_PER_S[0] <= pace <= WORDS_PER_S[1]:
        return "pace"
    if part.seconds < REFERENCE_PART_S:
        return "short"
    return None


def grades(part: Part, person: np.ndarray, usual_pace: float) -> dict[str, float]:
    """Five marks from 0 to 1 for the screen. They order the list; the tries decide which recording is best."""

    def between(value, low, high):
        return round(float(np.clip((value - low) / (high - low), 0, 1)), 2)

    pace = words_per_second(part)
    return {
        "clean": between(min(part.background_db, part.floor_db + 5), BACKGROUND_DB, 25),
        "length": between(part.seconds, SHORT_S, 6),
        "pace": between(-abs(np.log2(pace / usual_pace)), -1, 0) if pace and usual_pace else 0.5,
        "clear": 1.0 if not part.separated else 0.6,
        "same_voice": between(float(part.print @ person), NEAR, 0.85),
    }


def note(marks: dict[str, float]) -> int:
    """Out of 100."""
    return round(100 * sum(marks.values()) / len(marks))


def recordings(parts, person: np.ndarray) -> dict[str, list[Part]]:
    """Several recordings of the voice to try, from good parts only. Empty: not enough speech."""
    typical = sorted((p for p in parts if p.seconds >= REFERENCE_PART_S), key=lambda p: -float(p.print @ person))
    long = [p for p in typical if p.seconds >= 4] or typical
    pitched = [p for p in typical if p.tone == "neutral" and p.pitch]
    usual = float(np.median([p.pitch for p in pitched])) if pitched else 0.0
    steady = sorted(pitched, key=lambda p: abs(np.log2(p.pitch / usual)))
    found: dict[str, list[Part]] = {}
    for name, (choice, stop) in {
        "long": (long, 17), "short": (long, RECORDING_S[0]), "other": (long[3:], 17), "varied": (typical[1::3], 17),
        "steady": (steady, 12),
    }.items():
        kept = fill(choice, 20, stop)
        if seconds(kept) >= RECORDING_S[0] and kept not in found.values():
            found[name] = kept
    return found


def fill(parts, most: float, stop: float = float("inf")) -> list[Part]:
    """Parts in the order given, while they fit in ``most`` seconds and until there are ``stop``."""
    kept: list[Part] = []
    for part in parts:
        if seconds(kept) < stop and seconds(kept) + part.seconds <= most:
            kept.append(part)
    return kept


def set_aside(parts) -> tuple[list[Part], list[Part], list[Part]]:
    """(for the recording, to choose, to judge). What judges is never in the recording. Raises NotEnough.

    A whole clip is set aside when the rest is enough: a voice sounds more like itself inside one clip.
    """
    good = [p for p in parts if p.seconds >= REFERENCE_PART_S]

    def enough(kept):
        return len(kept) >= CHECK_PARTS and seconds(kept) >= CHECK_S

    clips = {p.clip for p in good}
    for clip in sorted(clips, key=lambda c: (seconds([p for p in good if p.clip == c]), c)):
        kept = [p for p in good if p.clip == clip]
        rest = [p for p in good if p.clip != clip]
        if enough(kept) and seconds(rest) >= RECORDING_S[1]:
            return rest, kept[0::2], kept[1::2]
    kept, rest = [], []
    for part in sorted(good, key=lambda p: p.seconds):  # the shortest judge, the longest make the recording
        (rest if enough(kept) else kept).append(part)
    if not enough(kept) or seconds(rest) < RECORDING_S[0]:
        raise NotEnough(seconds(good))
    return rest, kept[0::2], kept[1::2]


class NotEnough(Exception):
    """Not enough clean speech of the person."""

    needed = RECORDING_S[0] + CHECK_S

    def __init__(self, clean: float):
        super().__init__(f"{clean:.0f} s of clean speech, {self.needed:.0f} s are needed")
        self.clean = clean


# --- tones ----------------------------------------------------------------------------------------------------


def set_tones(parts) -> None:
    """Calm, neutral or excited, against the habit of the person (energy: inside one clip)."""
    known = [p for p in parts if p.pitch and p.energy is not None and words_per_second(p)]
    if not known:
        return
    pitch = np.median([p.pitch for p in known])
    pace = {x: np.median([words_per_second(p) for p in known if p.language == x]) for x in {p.language for p in known}}
    general = np.median([p.energy for p in known])
    clips: dict[str, list[float]] = {}
    for p in known:
        clips.setdefault(p.clip, []).append(p.energy)
    level = {clip: np.median(e) if len(e) >= 8 else general for clip, e in clips.items()}
    for p in known:
        activation = (
            (p.energy - level[p.clip]) / 4 + 12 * np.log2(p.pitch / pitch) / 3
            + (words_per_second(p) - pace[p.language]) / 4
        )
        p.tone = "calm" if activation < -0.6 else "excited" if activation >= 1.2 else "neutral"


def tone_recording(parts, tone: str) -> list[Part]:
    """The parts that show a tone best, empty when the clips do not hold enough of it."""
    own = [p for p in parts if p.tone == tone and p.seconds >= 2 and p.pitch]
    if not own:
        return []
    aim = float(np.median([p.pitch for p in own]))
    if tone == "calm":
        own.sort(key=lambda p: (p.pitch > aim, words_per_second(p) or 0, p.pitch))
    else:
        own.sort(key=lambda p: abs(np.log2(p.pitch / aim)))
    kept = fill(own, 14)
    return kept if seconds(kept) >= TONE_S else []


def tone_is_heard(real: float, real_neutral: float, made: float, made_neutral: float) -> bool:
    """The voice moves the way the person does. Pitches in Hz."""
    if not (real and real_neutral and made and made_neutral):
        return False
    wanted = 12 * np.log2(real / real_neutral)
    got = 12 * np.log2(made / made_neutral)
    least = max(TONE_MIN_SEMITONES, TONE_SHARE * abs(wanted))
    return bool(abs(wanted) >= TONE_MIN_SEMITONES and got * np.sign(wanted) >= least)


# --- is the voice good enough ---------------------------------------------------------------------------------


def target(prints) -> tuple[np.ndarray, float]:
    """The middle of real parts set aside, and how close one of them is to the others."""
    total = np.sum(prints, axis=0)
    real = [float(p @ (total - p) / np.linalg.norm(total - p)) for p in prints]
    return total / np.linalg.norm(total), float(np.mean(real))


def verdict(likeness: float, real: float, others: float, words: float, repeats: bool = False, rivals=()) -> list[str]:
    """The reasons to refuse a voice, none for a good one. ``others``: the best score of other people.
    ``rivals``: how close the voice is to each other person of the clips."""
    reasons = []
    if likeness < max(PART_OF_REAL * real, others + ABOVE_OTHERS):
        reasons.append("likeness")
    if any(rival >= likeness for rival in rivals):
        reasons.append("sounds_like_another")
    if words < WORDS_MIN:
        reasons.append("words")
    if repeats:
        reasons.append("repeats")
    return reasons


@dataclass
class Try:
    """One recording, or one model, over all the try lines."""

    name: str
    likeness: float
    words: float
    pitch: float = 0.0
    repeats: bool = False


def best(tries, real_pitch: float, order=TIES) -> Try:
    """The closest among those that say the words, repeat nothing and keep the pitch. On a tie, the first of ``order``."""
    left = [t for t in tries if t.words >= WORDS_MIN and not t.repeats] or [t for t in tries if not t.repeats] or list(tries)
    if real_pitch:
        near = [t for t in left if t.pitch and abs(12 * np.log2(t.pitch / real_pitch)) <= PITCH_SEMITONES]
        left = near or left
    top = max(t.likeness for t in left)
    return min(
        (t for t in left if t.likeness >= top - NOISE),
        key=lambda t: order.index(t.name) if t.name in order else len(order),
    )


@functools.lru_cache(maxsize=1)
def _spelling():
    from transformers.models.whisper.english_normalizer import EnglishTextNormalizer

    return EnglishTextNormalizer({})


def words(text: str, language: str = "en") -> list[str]:
    """Words to compare. In English, Whisper writes « $50 » where the words were said: one form for both sides."""
    if language == "en":
        text = _spelling()(re.sub(r"(?<=\d)[.:](?=\d\d\b)", "", text))  # a time: 7:30 or 7.30
    return re.findall(r"[\w']+", text.lower().replace("\u2019", "'"))


def words_heard(said: str, heard: str) -> float:
    """Percent of the words found again."""
    a, b = words(said), words(heard)
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        diagonal, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            diagonal, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diagonal + (x != y))
    return max(0.0, 100 * (1 - row[-1] / max(len(a), 1)))


def repeats_recording(heard: str, said: str, recording: str) -> bool:
    """Qwen sometimes says the end of the recording before the line: at least two words of it heard first."""
    h, s, r = words(heard), words(said), words(recording)
    start = next((i for i in range(len(h)) if h[i : i + 2] == s[:2]), None)
    if start is None:
        start = next((i for i in range(len(h)) if h[i : i + 1] == s[:1]), 0)
    before = h[:start]
    return sum(w in r[-20:] for w in before) >= max(2, 0.6 * len(before))
