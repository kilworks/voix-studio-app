"""The work of « Make a voice from clips »: one folder per voice being made, kept until it is saved or deleted.

    <data>/voice-from-clips/<id>/job.json        what is known, what is done
                                 before/<n>.flac  the sound of a clip, as it was
                                 after/<n>.flac   the voice alone
                                 parts/<n>.json   the parts of a clip, with their voice prints
                                 voice/           the recordings tried, and what the voice says with them

The files of the person are read, never changed. Each clip of each stage is written once finished: closing the app, a
crash or Cancel loses at most the clip being worked on. One model is in memory at a time.
"""

import hashlib
import json
import logging
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, fields
from pathlib import Path
from typing import Optional

import numpy as np

from .. import config
from ..tuning import CLIPS_FREE_MB, CLIPS_LONGEST_S, CLIPS_MAX, CLIPS_OTHERS, CLIPS_SHORTEST_S, CLIPS_WRITTEN
from ..utils import problems
from ..utils.model_lock import MODEL_LOCK
from . import reading, rules, steps, voice, weights
from .rules import Part

logger = logging.getLogger(__name__)

STAGES = ("voice_alone", "speech", "who", "sounds")  # clip by clip
LAST = ("words", "trials", "check")  # once, for the person chosen
PIECE_S, FADE_S = 20, 1  # the voice is taken out of pieces of this length, that overlap by this much
SILENT = 1e-3
BYTES_PER_S = reading.RATE * 2 * 3  # at most: two channels before, one after, 16 bits

_lock = threading.RLock()  # job.json, the parts and the speeds are read, changed and written by one thread at a time
_running: dict[str, "Worker"] = {}


class Refused(problems.Coded):
    """What the person asked cannot be done. The message is for them."""


class Stopped(Exception):
    """The person pressed Cancel."""


# --- the folder of a job --------------------------------------------------------------------------------------


def _root() -> Path:
    return config.get_data_dir() / "voice-from-clips"


def folder(job_id: str) -> Path:
    try:
        path = _root() / str(uuid.UUID(job_id))
    except ValueError as error:
        raise LookupError("This voice is not being made any more.") from error
    if not (path / "job.json").is_file():
        raise LookupError("This voice is not being made any more.")
    return path


def _write(path: Path, content) -> None:
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(content), encoding="utf-8")
        weights.put(temporary, path)


def _read(path: Path):
    with _lock:
        return json.loads(path.read_text(encoding="utf-8"))


def load(job_id: str) -> dict:
    return _read(folder(job_id) / "job.json")


def _change(job_id: str, change) -> dict:
    with _lock:
        job = load(job_id)
        change(job)
        _write(folder(job_id) / "job.json", job)
        return job


def create() -> dict:
    job = {"id": str(uuid.uuid4()), "created": time.time(), "consent": False, "state": "new", "error": None,
           "clips": [], "person": None, "code": None, "words": {}, "use": {}, "last": [], "picked": None, "voice": None}
    _write(_root() / job["id"] / "job.json", job)
    return job


def jobs() -> list[dict]:
    """The voices being made, the newest first."""
    found = []
    for path in _root().glob("*/job.json"):
        try:
            found.append(load(path.parent.name))
        except (LookupError, ValueError):
            logger.exception("A voice from clips cannot be read: expected a readable job.json")
    return sorted(found, key=lambda job: -job["created"])


def delete(job_id: str) -> None:
    path = folder(job_id)
    if job_id in _running:
        raise Refused("REFUSED", "Press Cancel first, then delete it.")
    with _lock:
        (path / "job.json").unlink()  # first: without it the voice is gone, whatever happens to the rest
    for _ in range(10):  # the browser lets go of the sound it was playing
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.1)
    logger.warning("Files of a voice from clips are still open: they go at the next start")


def clean() -> None:
    """At the start: what ``delete`` could not remove. Only our own folders, and no link is followed."""
    root = _root()
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        return
    for path in root.iterdir():
        try:
            ours = str(uuid.UUID(path.name)) == path.name
        except ValueError:
            continue
        if ours and path.is_dir() and not path.is_symlink() and not path.is_junction() and not (path / "job.json").exists():
            shutil.rmtree(path, ignore_errors=True)


# --- the files ------------------------------------------------------------------------------------------------


def _room(needed: float) -> None:
    free = shutil.disk_usage(config.get_data_dir()).free
    if free < needed + CLIPS_FREE_MB * 1_000_000:
        raise Refused("DISK", f"Not enough disk space: {(needed + CLIPS_FREE_MB * 1_000_000) / 1e9:.1f} GB are needed, "
                      f"{free / 1e9:.1f} GB are free. Free some space, then try again.")


async def add_clip(job_id: str, name: str, stream) -> dict:
    """Read one file of the person and keep its sound. A refused file is listed with the reason."""
    import asyncio

    path, name = folder(job_id), Path(name).name[:200] or "clip"
    if job_id in _running:
        raise Refused("REFUSED", "Wait for the end of the work, or press Cancel.")
    received = path / f"{uuid.uuid4()}{Path(name).suffix.lower()[:6]}"
    try:
        if received.suffix not in reading.KINDS:
            return await asyncio.to_thread(_keep, job_id, name, received, "kind")
        size = 0
        with received.open("wb") as out:
            async for piece in stream:
                if size // 2**26 != (size + len(piece)) // 2**26 or not size:  # every 64 MB
                    _room(len(piece))
                size += len(piece)
                await asyncio.to_thread(out.write, piece)
        return await asyncio.to_thread(_keep, job_id, name, received)
    finally:
        received.unlink(missing_ok=True)


def _keep(job_id: str, name: str, received: Path, reason=None) -> dict:
    import soundfile as sf

    clip = {"id": uuid.uuid4().hex[:8], "name": name, "seconds": 0.0, "refused": reason, "done": [], "digest": None}
    sound = None
    if not reason:
        try:
            sound = reading.read(received, CLIPS_LONGEST_S)
        except reading.Unreadable as error:
            clip["refused"] = str(error)
    if sound is not None:
        clip["seconds"] = round(sound.shape[1] / reading.RATE, 2)
        clip["digest"] = hashlib.sha256(sound.tobytes()).hexdigest()
        if clip["seconds"] < CLIPS_SHORTEST_S:
            clip["refused"] = "too_short"
        elif float(np.sqrt(np.mean(sound**2))) < SILENT:
            clip["refused"] = "silent"
    kept_file = folder(job_id) / "before" / f"{clip['id']}.flac"
    if not clip["refused"]:
        _room(clip["seconds"] * BYTES_PER_S)
        kept_file.parent.mkdir(exist_ok=True)
        sf.write(kept_file, np.clip(sound, -1, 1).T, reading.RATE, subtype="PCM_16")

    def add(job):
        kept = [c for c in job["clips"] if not c["refused"]]
        if job_id in _running:
            clip["refused"] = "started"
        elif not clip["refused"] and any(c["digest"] == clip["digest"] for c in kept):
            clip["refused"] = "twice"  # the same words would judge themselves
        elif not clip["refused"] and len(kept) >= CLIPS_MAX:
            clip["refused"] = "too_many"
        job["clips"].append(clip)
        if not clip["refused"]:  # a clip more can change who is the most present
            job["person"] = None
            _again(job, "words")

    _change(job_id, add)
    if clip["refused"]:
        kept_file.unlink(missing_ok=True)
    return clip


def remove_clip(job_id: str, clip_id: str) -> None:
    def drop(job):
        if job["state"] != "new":
            raise Refused("REFUSED", "The work has started: make another voice to use other clips.")
        job["clips"] = [c for c in job["clips"] if c["id"] != clip_id]

    clip = _clip(load(job_id), clip_id)
    _change(job_id, drop)
    try:
        (folder(job_id) / "before" / f"{clip['id']}.flac").unlink(missing_ok=True)
    except PermissionError:  # still played: it goes with the voice
        logger.warning("The sound of a removed clip is still open")


def _clip(job: dict, clip_id: str) -> dict:
    clip = next((c for c in job["clips"] if c["id"] == clip_id), None)
    if clip is None:
        raise LookupError("This clip is not in the list any more.")
    return clip


# --- the parts ------------------------------------------------------------------------------------------------


def _part_out(part: Part) -> dict:
    data = asdict(part)
    data["print"] = np.round(part.print, 5).tolist()
    data["windows"] = [np.round(w, 5).tolist() for w in part.windows]
    return data


def _part_in(data: dict) -> Part:
    known = {f.name for f in fields(Part)}
    data = {k: v for k, v in data.items() if k in known}
    return Part(**data | {"print": np.array(data["print"]), "windows": [np.array(w) for w in data["windows"]]})


def _save_parts(job_id: str, clip_id: str, parts) -> None:
    _write(folder(job_id) / "parts" / f"{clip_id}.json", [_part_out(p) for p in parts])


def _clip_parts(job_id: str, clip_id: str) -> list[Part]:
    path = folder(job_id) / "parts" / f"{clip_id}.json"
    return [_part_in(p) for p in _read(path)] if path.is_file() else []


def parts(job_id: str) -> list[Part]:
    return [p for c in load(job_id)["clips"] if not c["refused"] for p in _clip_parts(job_id, c["id"])]


def sound_of(job_id: str, part: Part) -> tuple[np.ndarray, int]:
    """The sound of a part, mono: the original, or the voice alone when the background was heard."""
    import soundfile as sf

    path = folder(job_id) / ("after" if part.separated else "before") / f"{part.clip}.flac"
    with sf.SoundFile(path) as file:
        file.seek(int(part.start * file.samplerate))
        sound = file.read(int(part.seconds * file.samplerate), dtype="float32", always_2d=True)
        sound = sound.mean(1)
        return (steps.STEPS["echo"]().dry(sound, file.samplerate) if part.dry else sound), file.samplerate


def _sorted(job_id: str) -> tuple:
    """Who is who, from the voice prints: (groups, their middles, the one chosen, the parts, why not each of them)."""
    job, found = load(job_id), parts(job_id)
    # The characters of a game talk a lot, drowned in the background: only clear sound says who the person is
    clear = [p for p in found if p.background_db >= rules.BACKGROUND_DB and not p.together] or found
    groups = rules.people(clear)
    if not groups:
        return [], [], 0, [], {}
    middles = [rules.middle(g) for g in groups]
    chosen = job["person"] if job["person"] is not None and job["person"] < len(groups) else 0
    person = middles[chosen]
    # Somebody never heard in a clip cannot be mistaken there
    where = [{p.clip for p in g} for g in groups]
    others = {p.id: [m for i, m in enumerate(middles) if i != chosen and p.clip in where[i]] for p in found}
    own = [_trimmed(p, person) for p in found]
    for part in own:
        part.words = job["words"].get(part.id)
    near = [p for p in own if rules.why_not(p, person, others[p.id]) in (None, "short")]
    strange = rules.clips_with_somebody_else(near)
    return groups, middles, chosen, own, {p.id: rules.why_not(p, person, others[p.id], strange) for p in own}


def sort_people(job_id: str) -> dict:
    """What the screen shows of the people and of their parts. Nothing is computed on sound."""
    job, (groups, middles, chosen, own, reasons) = load(job_id), _sorted(job_id)
    if not groups:
        return {"people": [], "parts": []}
    used = (job["voice"] or {}).get("parts", [])
    shown = []
    for part in own:
        marks = rules.grades(part, middles[chosen], 0.0)
        shown.append({"id": part.id, "clip": part.clip, "start": round(part.start, 2), "seconds": round(part.seconds, 2),
                      "why_not": reasons[part.id], "marks": marks, "note": rules.note(marks), "separated": part.separated,
                      "words": part.words, "asked": job["use"].get(part.id), "used": part.id in used})
    people = []
    for number, group in enumerate(groups):
        example = max((p for p in group if p.seconds <= 6), key=lambda p: p.seconds, default=group[0])
        people.append({"number": number, "seconds": round(rules.seconds(group), 1), "clips": len({p.clip for p in group}),
                       "example": example.id})
    shown.sort(key=lambda p: (not p["used"], p["why_not"] is not None, -p["note"]))
    return {"people": people, "person": chosen, "parts": shown}


def _good(job_id: str) -> tuple:
    """(the parts to make the voice from, the best first, the middle of the person, the middles of the others)."""
    use = load(job_id)["use"]
    groups, middles, chosen, own, reasons = _sorted(job_id)
    if not groups:
        return [], None, []
    person = middles[chosen]
    kept = [p for p in own if use.get(p.id, reasons[p.id] is None)]
    kept.sort(key=lambda p: -rules.note(rules.grades(p, person, 0.0)))
    rivals = [m for i, m in enumerate(middles) if i != chosen and rules.seconds(groups[i]) >= rules.PRESENT_S]
    return kept, person, rivals


def _trimmed(part: Part, person: np.ndarray) -> Part:
    """Only the stretch where the person speaks alone, when somebody cuts in."""
    stretch = rules.own_stretch(part, person)
    if stretch is None or stretch == (part.start, part.end):
        return part
    first = round((stretch[0] - part.start) / rules.WINDOW_S)
    windows = part.windows[first : first + max(1, round((stretch[1] - stretch[0]) / rules.WINDOW_S))]
    total = np.sum(windows, axis=0)
    return Part(**{f.name: getattr(part, f.name) for f in fields(Part)} | {
        "start": stretch[0], "end": stretch[1], "windows": windows, "print": total / np.linalg.norm(total)})


def _again(job: dict, first: str) -> None:
    """What was made from ``first`` on is no longer true."""
    job["last"] = [stage for stage in job["last"] if LAST.index(stage) < LAST.index(first)]
    job["voice"] = None
    if job["state"] == "ready":
        job["state"] = "sorted"


def choose_person(job_id: str, number: int) -> None:
    if job_id in _running:
        raise Refused("REFUSED", "Wait for the end of the work, or press Cancel.")
    if not 0 <= number < len(sort_people(job_id)["people"]):
        raise LookupError("This person is not in the list any more.")

    def change(job):
        job.update(person=number, use={})
        _again(job, "words")

    _change(job_id, change)


def change_part(job_id: str, part_id: str, words: Optional[str] = None, use: Optional[bool] = None) -> None:
    """The words corrected, or a part taken in or out by hand."""
    if job_id in _running:
        raise Refused("REFUSED", "Wait for the end of the work, or press Cancel.")
    if all(p.id != part_id for p in parts(job_id)):
        raise LookupError("This part is not in the list any more.")

    def change(job):
        if words is not None:
            job["words"][part_id] = words.strip()
        if use is not None:
            job["use"][part_id] = use
        _again(job, "words")  # a part taken in may have no words yet

    _change(job_id, change)


# --- the work -------------------------------------------------------------------------------------------------


def start(job_id: str, consent: bool = False) -> None:
    """Start, or go on after Cancel, a crash or a closed app."""
    with _lock:
        job = load(job_id)
        if not (job["consent"] or consent):
            raise Refused("REFUSED", "Tick that the person whose voice is copied said yes.")
        kept = [c for c in job["clips"] if not c["refused"]]
        if not kept:
            raise Refused("REFUSED", "Add at least one clip with a voice in it.")
        if _running:
            if job_id in _running:
                return
            raise Refused("REFUSED", "Another voice is being made. Wait for its end, or press Cancel there.")
        missing = [kind for kind in (*STAGES, "words") if kind not in steps.STEPS]
        if missing:
            raise Refused("REFUSED", "This copy of Voix Studio cannot do it yet: a component is missing.")
        if not weights.view()["ready"]:
            raise Refused("REFUSED", "Download the components first.")
        _room(sum(c["seconds"] for c in kept if "voice_alone" not in c["done"]) * BYTES_PER_S / 3)
        _change(job_id, lambda j: j.update(consent=True, state="running", error=None, code=None))
        worker = _running[job_id] = Worker(job_id)
        worker.start()


def cancel(job_id: str) -> None:
    """Stops within a few seconds. What is done stays, Continue goes on from there."""
    folder(job_id)
    worker = _running.get(job_id)
    if worker:
        worker.stop.set()


class Worker(threading.Thread):
    def __init__(self, job_id: str):
        super().__init__(daemon=True, name="voice-from-clips")
        self.job_id = job_id
        self.stop = threading.Event()
        self.stage = STAGES[0]
        self.clip = None
        self.using: Optional[str] = None  # the component at work, for the error report
        self.part_done = 0.0  # of the current clip, 0 to 1
        self.speed: dict[str, float] = {}  # stage -> seconds of work per second of sound, measured here

    def run(self):
        from ..services import accelerator
        from ..services.generation import is_card_failure

        state, error, code = "ready", None, None
        try:
            for stage in STAGES:
                self._stage(stage)
            for stage in LAST:
                self._last(stage)
        except Stopped:
            state = "stopped"
        except BaseException as problem:  # noqa: BLE001 the person must read something, whatever happens
            code = weights.code_of(problem, "voice-from-clips-failed")
            logger.exception("%s: %s", code, self._facts())
            if is_card_failure(problem):  # Try again goes on with the processor
                accelerator.give_up_card(code, str(problem).partition("\n")[0])
            state, error, code = "failed", problems.explain(problem), f"{code} ({self.stage})"
        with _lock:
            try:
                _change(self.job_id, lambda job: job.update(state=state, error=error, code=code))
            except Exception:  # a full disk: read again as interrupted
                logger.exception("The state of a voice from clips could not be written")
            _running.pop(self.job_id, None)

    def _facts(self) -> str:
        try:
            import psutil

            memory = f"{psutil.virtual_memory().available // 2**20} MB"
        except ImportError:
            memory = "unknown"
        try:
            clips = [c for c in load(self.job_id)["clips"] if not c["refused"]]
        except (OSError, ValueError, LookupError):  # what failed must still be written
            clips = []
        return (f"step {self.stage}, component {self.using or 'none'}, {self.part_done:.0%} done, on {device()}, "
                f"{len(clips)} clips, {sum(c['seconds'] for c in clips):.0f} s of sound, "
                f"free memory {memory}, "
                f"free disk {shutil.disk_usage(config.get_data_dir()).free // 2**20} MB")

    def check(self, done: float = 0.0):
        self.part_done = done
        if self.stop.is_set():
            raise Stopped

    def _stage(self, stage: str):
        clips = [c for c in load(self.job_id)["clips"] if not c["refused"] and stage not in c["done"]]
        self.stage = stage
        if not clips:
            return
        with self._using(stage) as step:
            for clip in clips:
                self.clip = clip["id"]
                self.check()
                began = time.monotonic()
                getattr(self, f"_{stage}")(step, clip["id"])
                self.speed[stage] = (time.monotonic() - began) / clip["seconds"]
                _change(self.job_id, lambda job: _clip(job, clip["id"])["done"].append(stage))
        _remember_speed(stage, self.speed[stage])

    @contextmanager
    def _using(self, kind: str):
        """The step of this kind, alone in memory."""
        from ..backends import unload_all_loaded_models

        self.check(self.part_done)
        unload_all_loaded_models()  # before taking the lock: it waits for the sounds being made
        step = steps.STEPS[kind]()
        self.using = step.name
        # shortcut: held for the whole stage, a sound asked meanwhile waits for its end; hand it over between two
        # clips if people make sounds while a voice is being made
        while not MODEL_LOCK.acquire(timeout=0.2):
            self.check(self.part_done)
        try:
            step.load(weights.folder(step), device())
            yield step
        finally:
            self.clip = None
            step.unload()
            empty_card()
            MODEL_LOCK.release()

    def _last(self, stage: str):
        if stage in load(self.job_id)["last"]:
            return
        self.stage = stage
        self.check()
        began = time.monotonic()
        found = {"words": self._words, "trials": self._trials, "check": self._check_voice}[stage]()
        _change(self.job_id, lambda job: job.update(found, last=[*job["last"], stage]))
        _remember_speed(stage, time.monotonic() - began)

    def _words(self):
        known = load(self.job_id)["words"]
        wanted = [p for p in _good(self.job_id)[0][:CLIPS_WRITTEN] if p.id not in known]
        if wanted:
            with self._using("words") as step:
                for number, part in enumerate(wanted):
                    self.check(number / len(wanted))
                    known[part.id] = step.written(_listen(*sound_of(self.job_id, part)))
        return {"words": known}

    def _candidates(self):
        good, person, rivals = _good(self.job_id)
        return *voice.candidates([p for p in good if p.words], person), rivals

    def _trials(self):
        try:
            found, choose, _, _ = self._candidates()
        except rules.NotEnough as problem:
            return {"picked": None, "voice": {
                "reasons": ["not_enough"], "clean": round(problem.clean), "needed": round(problem.needed), "parts": []}}
        recordings = []
        for name, chosen in found.items():
            sound = voice.assembled([sound_of(self.job_id, p) for p in chosen])
            recordings.append((self._write_sound(name, sound, voice.RATE), " ".join(p.words for p in chosen)))
        goal, _ = rules.target([p.print for p in choose])
        tries, _ = self._judged(list(found), recordings, voice.TRY_LINES, goal)
        name = rules.best(tries, 0.0).name
        return {"voice": None, "picked": {
            "name": name, "text": dict(zip(found, recordings))[name][1], "parts": [p.id for p in found[name]]}}

    def _check_voice(self):
        picked = load(self.job_id)["picked"]
        if picked is None:
            return {}
        _, _, judge, rivals = self._candidates()
        goal, real = rules.target([p.print for p in judge])
        recording = folder(self.job_id) / "voice" / f"{picked['name']}.wav"
        (said,), middle = self._judged(["said"], [(recording, picked["text"])], voice.CHECK_LINES, goal)
        reasons = rules.verdict(
            said.likeness, real, CLIPS_OTHERS, said.words, said.repeats, [float(middle @ m) for m in rivals])
        return {"voice": {"reasons": reasons, "likeness": round(said.likeness, 3), "real": round(real, 3),
                          "words": round(said.words), "line": voice.CHECK_LINES[0], "parts": picked["parts"]}}

    def _judged(self, names, recordings, lines, goal) -> tuple:
        """Each recording says each line: (a rules.Try for each, the middle of all the voices)."""
        import asyncio

        from ..backends import unload_all_loaded_models
        from ..utils.model_lock import CANCELLED

        self.check()
        unload_all_loaded_models()
        self.using = f"Qwen {voice.size()}"
        token = CANCELLED.set(self.stop)
        try:
            made = voice.spoken(recordings, lines, lambda done: self.check(done * 0.8))
        except asyncio.CancelledError:
            raise Stopped from None
        finally:
            CANCELLED.reset(token)
            unload_all_loaded_models()
            empty_card()
        for name, sounds in zip(names, made):
            for number, sound in enumerate(sounds):
                self._write_sound(f"{name}-{number}", *sound, tagged=True)
        every = [_listen(sound, rate) for sounds in made for sound, rate in sounds]
        self.part_done = 0.8
        with self._using("words") as step:
            heard = [step.written(sound) for sound in every]
        self.part_done = 0.9
        with self._using("who") as step:
            prints = [step.voice_print(sound) for sound in every]
        cut = [slice(i * len(lines), (i + 1) * len(lines)) for i in range(len(names))]
        return [voice.tried(n, r[1], lines, heard[c], prints[c], goal) for n, r, c in zip(names, recordings, cut)], rules.target(prints)[0]

    def _write_sound(self, name: str, sound, rate: int, tagged: bool = False) -> Path:
        import soundfile as sf

        from ..utils import synthetic

        path = folder(self.job_id) / "voice" / f"{name}.wav"
        path.parent.mkdir(exist_ok=True)
        if tagged:
            synthetic.write_tagged(path, sound, rate)
        else:
            sf.write(path, sound, rate, subtype="PCM_16")
        return path

    def _voice_alone(self, step, clip_id):
        import soundfile as sf

        path = folder(self.job_id)
        sound, rate = sf.read(path / "before" / f"{clip_id}.flac", dtype="float32", always_2d=True)
        voice = isolate(step, sound.T, self.check)
        (path / "after").mkdir(exist_ok=True)
        temporary = path / "after" / f"{clip_id}.part"
        sf.write(temporary, np.clip(voice.mean(0), -1, 1), rate, format="FLAC", subtype="PCM_16")
        weights.put(temporary, path / "after" / f"{clip_id}.flac")

    def _sounds_of(self, clip_id):
        import soundfile as sf

        path = folder(self.job_id)
        before, rate = sf.read(path / "before" / f"{clip_id}.flac", dtype="float32", always_2d=True)
        after = sf.read(path / "after" / f"{clip_id}.flac", dtype="float32")[0]
        return before.mean(1), after, rate

    def _speech(self, step, clip_id):
        before, after, rate = self._sounds_of(clip_id)
        found = []
        for number, spoken in enumerate(rules.join(step.speech(_listen(after, rate)))):
            a, b = int(spoken.start * rate), int(spoken.end * rate)
            behind = rules.background_db(before[a:b], after[a:b])
            separated = behind < rules.KEEP_ORIGINAL_DB
            own = (after if separated else before)[a:b]
            found.append(Part(
                id=f"{clip_id}-{number}", clip=clip_id, start=spoken.start, end=spoken.end, print=np.zeros(1),
                background_db=round(behind, 1), floor_db=round(rules.floor_db(own, rate), 1), separated=separated,
                clipped=bool(np.mean(np.abs(before[a:b]) > 0.99) > 0.01), together=spoken.together))
        _save_parts(self.job_id, clip_id, found)

    def _heard(self, clip_id):
        """Each part of a clip with its voice alone, for the steps that listen."""
        found = _clip_parts(self.job_id, clip_id)
        _, after, rate = self._sounds_of(clip_id)
        after = _listen(after, rate)
        for number, part in enumerate(found):
            self.check(number / len(found))
            yield part, after[int(part.start * steps.SPEECH_RATE) : int(part.end * steps.SPEECH_RATE)]
        _save_parts(self.job_id, clip_id, found)

    def _who(self, step, clip_id):
        size = int(rules.WINDOW_S * steps.SPEECH_RATE)
        for part, sound in self._heard(clip_id):
            part.print = step.voice_print(sound)
            starts = range(0, max(1, len(sound) - size + 1), size)
            part.windows = [step.voice_print(sound[i : i + size]) for i in starts]
            self._less_echo(step, part)

    def _less_echo(self, step, part):
        if "echo" not in steps.STEPS:
            return
        sound, rate = sound_of(self.job_id, part)
        dry = steps.STEPS["echo"]().dry(sound, rate)
        if rules.background_db(sound, sound - dry) < rules.ECHO_DB:  # what was taken away, against what is left
            return
        if float(step.voice_print(_listen(dry, rate)) @ step.voice_print(_listen(sound, rate))) >= rules.DRY_SAME:
            part.dry, part.floor_db = True, round(rules.floor_db(dry, rate), 1)

    def _sounds(self, step, clip_id):
        for part, sound in self._heard(clip_id):
            part.tags = {name: round(float(value), 3) for name, value in step.tags(sound).items()}


def isolate(step, sound: np.ndarray, check=lambda done: None) -> np.ndarray:
    """The voice of a whole clip, piece by piece, with a fade between two pieces."""
    count, size, fade = sound.shape[1], PIECE_S * reading.RATE, FADE_S * reading.RATE
    voice, weight = np.zeros_like(sound), np.zeros(count, np.float32)
    for begin in range(0, max(1, count - fade), size - fade):
        check(begin / count)
        piece = sound[:, begin : begin + size]
        length = piece.shape[1]
        made = step.voice(np.pad(piece, ((0, 0), (0, size - length))))[:, :length]
        ramp = np.ones(length, np.float32)
        rise = np.linspace(0.01, 1, min(fade, length), dtype=np.float32)
        if begin:
            ramp[: len(rise)] = rise
        if begin + size < count:
            ramp[-len(rise) :] *= rise[::-1]
        voice[:, begin : begin + length] += made * ramp
        weight[begin : begin + length] += ramp
    return voice / np.maximum(weight, 1e-8)


def _listen(sound: np.ndarray, rate: int) -> np.ndarray:
    import soxr

    return soxr.resample(sound, rate, steps.SPEECH_RATE).astype(np.float32)


def device() -> str:
    from ..backends.base import get_torch_device

    return get_torch_device()


def empty_card() -> None:
    import gc

    from ..backends.base import empty_device_cache

    gc.collect()
    empty_device_cache(device())


# --- time left ------------------------------------------------------------------------------------------------


# Before this PC has done it once: seconds of work per second of sound, then seconds for the last stages, measured
# without a graphics card on a 12-core PC. Shown as « about », never as sure.
FIRST_TIME = {"voice_alone": 0.03, "speech": 0.01, "who": 0.13, "sounds": 0.13, "words": 25, "trials": 120, "check": 75}


def _speeds() -> dict:
    """Seconds of work per second of sound, measured on this PC: {« cuda/voice_alone »: 0.1}."""
    try:
        return _read(_root() / "speed.json")
    except (OSError, ValueError):
        return {}


def _remember_speed(stage: str, speed: float) -> None:
    try:
        _write(_root() / "speed.json", _speeds() | {f"{device()}/{stage}": round(speed, 4)})
    except OSError:  # only the time shown is less exact: never worth the voice
        logger.warning("the speed of %s was not kept", stage, exc_info=True)


def time_left(job: dict, worker=None) -> dict:
    """{« seconds », « sure », « done »}. Not sure while a stage was never measured on this PC."""
    clips = [c for c in job["clips"] if not c["refused"]]
    known, measured = _speeds(), worker.speed if worker else {}
    total, sure = 0.0, True
    done = 0.0
    for stage in STAGES:
        speed = measured.get(stage, known.get(f"{device()}/{stage}"))
        for clip in clips:
            share = 1.0 if stage in clip["done"] else worker.part_done if worker and (worker.stage, worker.clip) == (stage, clip["id"]) else 0.0
            total += clip["seconds"] * (speed or FIRST_TIME[stage])
            done += clip["seconds"] * (speed or FIRST_TIME[stage]) * share
            sure = sure and (speed is not None or share == 1.0)
    for stage in LAST:  # in seconds: they do not follow the length of the clips
        needs = known.get(f"{device()}/{stage}")
        share = 1.0 if stage in job["last"] else worker.part_done if worker and worker.stage == stage else 0.0
        total += needs or FIRST_TIME[stage]
        done += (needs or FIRST_TIME[stage]) * share
        sure = sure and (needs is not None or share == 1.0)
    return {"seconds": round(total - done), "sure": sure, "done": round(done / total, 3) if total else 0.0}


def view(job_id: str) -> dict:
    """Everything the screen shows."""
    job, worker = load(job_id), _running.get(job_id)
    if job["state"] == "running" and not worker:
        job["state"] = "stopped"  # the app was closed, or it crashed
    clips = [c for c in job["clips"] if not c["refused"]]
    shown = {
        "id": job_id, "state": job["state"], "error": job["error"], "code": job["code"], "voice": job["voice"],
        "consent": job["consent"],
        "clips": [{k: c[k] for k in ("id", "name", "seconds", "refused", "done")} for c in job["clips"]],
        "stages": [*STAGES, *LAST],
        "stage": worker.stage if worker else next((s for s in STAGES if any(s not in c["done"] for c in clips)),
                                                     next((s for s in LAST if s not in job["last"]), None)),
        "clip": worker.clip if worker else None, "clip_done": round(worker.part_done, 3) if worker else 0.0,
        "stopping": bool(worker and worker.stop.is_set()), "left": time_left(job, worker),
        "bytes_more": round(sum(c["seconds"] for c in clips if "voice_alone" not in c["done"]) * BYTES_PER_S / 3),
    }
    if clips and all("who" in c["done"] for c in clips) and job["state"] != "running":
        shown |= sort_people(job_id)
    return shown
