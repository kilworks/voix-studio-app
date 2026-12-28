"""The work of « Make a voice from clips », with made-up steps and made-up sounds: a « voice » is a tone."""

import io
import json
import threading
import time
import uuid

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import config
from backend.clips import reading, rules, steps, voice, work
from backend.database import get_db
from backend.routes.voice_from_clips import router
from backend.utils import ffmpeg, problems
from backend.utils.model_lock import MODEL_LOCK

RATE = reading.RATE
HOST, GUEST = 300, 700  # Hz


def talk(*voices, music=0.0, seconds=5.0):
    """Five seconds each, one after the other. The voice is on both sides, the music on the right."""
    t = np.arange(int(seconds * RATE)) / RATE
    syllables = 0.05 + 0.95 * np.abs(np.sin(2 * np.pi * 2 * t))
    left = np.concatenate([x for v in voices for x in (0.3 * syllables * np.sin(2 * np.pi * v * t), np.zeros(RATE))])
    noise = np.random.default_rng(1).standard_normal(len(left)) * music
    return np.stack([left, left + noise], 1).astype(np.float32)


def file_of(sound, kind="WAV", rate=RATE):
    out = io.BytesIO()
    sf.write(out, sound, rate, format=kind)
    return out.getvalue()


class Watched:
    """Counts what is in memory, whatever the step."""

    loaded, most, calls = 0, 0, []

    def load(self, folder, device):
        Watched.loaded += 1
        Watched.most = max(Watched.most, Watched.loaded)
        assert MODEL_LOCK._is_owned()

    def unload(self):
        Watched.loaded -= 1


class Left(Watched, steps.Separator):
    name, licence = "left channel", "mit"

    def voice(self, sound):
        Watched.calls.append("voice")
        return sound[[0, 0]]


class Loud(Watched, steps.SpeechFinder):
    name, licence = "loud moments", "mit"

    def speech(self, sound):
        size = steps.SPEECH_RATE // 10
        loud = [np.abs(sound[i : i + size]).max() > 0.01 for i in range(0, len(sound), size)]
        found, begin = [], None
        for i, on in enumerate([*loud, False]):
            if on and begin is None:
                begin = i
            elif not on and begin is not None:
                found.append(steps.Speech(begin / 10, min(i / 10, len(sound) / steps.SPEECH_RATE)))
                begin = None
        return found


class Tone(Watched, steps.VoicePrinter):
    name, licence = "tone", "mit"

    def voice_print(self, sound):
        spectrum = np.abs(np.fft.rfft(sound))
        vector = np.zeros(20)
        vector[round(np.argmax(spectrum) * steps.SPEECH_RATE / len(sound) / 100)] = 1.0
        return vector


class Quiet(Watched, steps.SoundTagger):
    name, licence = "nothing heard", "mit"

    def tags(self, sound):
        return {"laugh": 0.0, "shout": 0.0, "music": 0.0}


class Heard(Watched, steps.Writer):
    """Knows a line said by the made-up voice by the length of its sound."""

    name, licence = "made-up", "mit"

    def written(self, sound):
        Watched.calls.append("words")
        return SAID.get(len(sound), "one two three four five six seven")


SAID = {}


class NoEcho(steps.EchoRemover):
    name, licence = "nothing to take away", "mit"

    def dry(self, sound, rate):
        return sound


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_data_dir", tmp_path)
    monkeypatch.setattr(work, "STAGES", ("voice_alone", "speech", "who", "sounds"))
    monkeypatch.setattr(work, "LAST", ())
    monkeypatch.setattr(voice, "ready", lambda size: True)
    for kind, step in {"voice_alone": Left, "speech": Loud, "who": Tone, "sounds": Quiet, "words": Heard}.items():
        monkeypatch.setitem(steps.STEPS, kind, step)
    monkeypatch.setitem(steps.STEPS, "echo", NoEcho)
    monkeypatch.setattr(work, "PIECE_S", 8)
    Watched.loaded, Watched.most, Watched.calls = 0, 0, []
    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_db] = lambda: None
    yield TestClient(application)
    for worker in list(work._running.values()):
        worker.stop.set()
        worker.join(20)


def new(app, *files):
    job = app.post("/voice-from-clips").json()["id"]
    answers = [app.put(f"/voice-from-clips/{job}/clips", params={"name": n}, content=c).json() for n, c in files]
    return job, answers


def wait(app, job, *states):
    until = time.time() + 30
    while time.time() < until:
        seen = app.get(f"/voice-from-clips/{job}").json()
        if seen["state"] in states:
            return seen
        time.sleep(0.02)
    raise AssertionError(f"still {seen['state']}")


def go(app, job):
    return app.post(f"/voice-from-clips/{job}/start", json={"consent": True})


# --- the files


def test_each_bad_file_is_refused_with_its_reason(app, monkeypatch):
    monkeypatch.setattr(work, "CLIPS_LONGEST_S", 20)
    monkeypatch.setattr(ffmpeg, "find_ffmpeg", lambda name="ffmpeg": None)
    good = file_of(talk(HOST))
    job, seen = new(
        app, ("a.wav", good), ("again.wav", good), ("b.txt", b"hello"), ("c.mp3", b"not a sound"),
        ("cut.mp4", b"\0\0\0\x18ftypmp42" + b"\0" * 50), ("d.wav", file_of(np.zeros((RATE * 5, 2)))),
        ("e.wav", file_of(talk(HOST)[: RATE * 2])), ("f.flac", file_of(talk(*[HOST] * 4), "FLAC")),
        ("g.wav", b""))
    assert [c["refused"] for c in seen] == [
        None, "twice", "kind", "damaged", "damaged", "silent", "too_short", "too_long", "damaged"]
    assert seen[0]["seconds"] == 6.0
    assert [f.name for f in work.folder(job).rglob("*") if f.is_file() and f.suffix != ".json"] == [f"{seen[0]['id']}.flac"]


def test_no_more_than_the_allowed_number_of_clips(app, monkeypatch):
    monkeypatch.setattr(work, "CLIPS_MAX", 1)
    _, seen = new(app, ("a.wav", file_of(talk(HOST))), ("b.wav", file_of(talk(GUEST))))
    assert [c["refused"] for c in seen] == [None, "too_many"]


@pytest.mark.parametrize("kind", ["WAV", "FLAC", "OGG", "MP3"])
def test_sounds_are_read_at_one_rate(tmp_path, kind):
    path = tmp_path / f"a.{kind.lower()}"
    path.write_bytes(file_of(talk(HOST)[:, 0], kind, 48000 if kind == "WAV" else RATE))
    sound = reading.read(path)
    assert sound.shape[0] == 2 and sound.dtype == np.float32
    peak = np.argmax(np.abs(np.fft.rfft(sound[0][RATE : 2 * RATE])))
    assert abs(peak - (HOST * 48000 / RATE if kind == "WAV" else HOST)) <= 1


@pytest.mark.parametrize("name, codec", [("a.mp4", "aac"), ("a.mov", "aac"), ("a.m4a", "aac"), ("a.mkv", "aac"), ("a.webm", "libopus")])
def test_windows_reads_the_videos_without_ffmpeg(tmp_path, monkeypatch, name, codec):
    import subprocess
    import sys

    tool = ffmpeg.find_ffmpeg()
    if tool is None or sys.platform != "win32":
        pytest.skip("needs ffmpeg to make the file, and Windows to read it")
    path = tmp_path / name
    subprocess.run([tool, "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={HOST}:duration=4", "-c:a", codec, str(path)], check=True)
    monkeypatch.setattr(ffmpeg, "find_ffmpeg", lambda name="ffmpeg": None)
    sound = reading.read(path)
    assert abs(sound.shape[1] / RATE - 4) < 0.1
    assert abs(np.argmax(np.abs(np.fft.rfft(sound[0][RATE : 2 * RATE]))) - HOST) <= 1
    with pytest.raises(reading.Unreadable, match="too_long"):
        reading.read(path, 2)


def test_the_voices_of_a_surround_file_are_kept(tmp_path):
    sound = np.zeros((RATE, 6), np.float32)
    sound[:, 2] = talk(HOST)[:RATE, 0]
    sf.write(tmp_path / "a.wav", sound, RATE)
    assert np.abs(reading.read(tmp_path / "a.wav")).max() > 0.15


def test_nothing_is_written_when_the_disk_is_nearly_full(app, monkeypatch):
    job, _ = new(app)
    monkeypatch.setattr(work.shutil, "disk_usage", lambda path: type("Disk", (), {"free": 10**9})())
    answer = app.put(f"/voice-from-clips/{job}/clips", params={"name": "a.wav"}, content=file_of(talk(HOST)))
    assert answer.status_code == 400 and "disk space" in answer.json()["detail"]
    assert [f.name for f in work.folder(job).rglob("*")] == ["job.json"]


@pytest.mark.parametrize("name", ["../../evil.wav", "C:\\x\\evil.wav"])
def test_a_file_name_never_leaves_the_folder(app, name):
    job, seen = new(app, (name, file_of(talk(HOST))))
    assert seen[0]["name"] == "evil.wav"
    assert all(work.folder(job) in f.parents for f in config.get_data_dir().rglob("*") if f.is_file())
    assert app.get("/voice-from-clips/..%5C..").status_code == 404


# --- the work


def test_nothing_is_computed_before_the_person_said_yes(app):
    job, _ = new(app, ("a.wav", file_of(talk(HOST))))
    answer = app.post(f"/voice-from-clips/{job}/start", json={})
    assert answer.status_code == 400 and "said yes" in answer.json()["detail"]
    assert Watched.calls == [] and app.get(f"/voice-from-clips/{job}").json()["state"] == "new"


def test_the_most_present_person_is_chosen_and_the_person_can_choose_another(app):
    job, clips = new(
        app, ("a.wav", file_of(talk(HOST, GUEST, GUEST))), ("b.wav", file_of(talk(HOST, music=0.1))),
        ("c.wav", file_of(talk(HOST, seconds=4))))
    go(app, job)
    seen = wait(app, job, "ready")
    assert [(p["clips"], p["seconds"]) for p in seen["people"]] == [(3, pytest.approx(14, abs=0.6)), (1, pytest.approx(10, abs=0.6))]
    why = {p["id"]: p["why_not"] for p in seen["parts"]}
    a, b = clips[0]["id"], clips[1]["id"]
    assert (why[f"{a}-0"], why[f"{a}-1"], why[f"{b}-0"]) == (None, "somebody_else", None)
    assert next(p for p in seen["parts"] if p["clip"] == b)["separated"]
    assert not next(p for p in seen["parts"] if p["clip"] == a)["separated"]
    seen = app.put(f"/voice-from-clips/{job}/person", json={"number": 1}).json()
    why = {p["id"]: p["why_not"] for p in seen["parts"]}
    assert (why[f"{a}-0"], why[f"{a}-1"]) == ("somebody_else", None)
    assert app.put(f"/voice-from-clips/{job}/person", json={"number": 2}).status_code == 404


def test_before_and_after_can_be_heard_and_before_is_the_original(app):
    original = talk(HOST, music=0.1)
    job, clips = new(app, ("a.wav", file_of(original)))
    go(app, job)
    seen = wait(app, job, "ready")
    heard = {w: sf.read(io.BytesIO(app.get(f"/voice-from-clips/{job}/clips/{clips[0]['id']}/{w}").content))[0] for w in ("before", "after")}
    assert np.abs(heard["before"] - original).max() < 1e-3
    assert np.abs(heard["after"] - original[:, 0]).max() < 1e-3
    part, _ = sf.read(io.BytesIO(app.get(f"/voice-from-clips/{job}/parts/{seen['parts'][0]['id']}").content))
    assert np.abs(part - original[: len(part), 0]).max() < 1e-3
    assert app.get(f"/voice-from-clips/{job}/clips/{clips[0]['id']}/job").status_code == 404


def test_one_model_at_a_time_and_none_left(app):
    job, _ = new(app, ("a.wav", file_of(talk(HOST))), ("b.wav", file_of(talk(GUEST))))
    go(app, job)
    wait(app, job, "ready")
    assert (Watched.most, Watched.loaded) == (1, 0)
    assert MODEL_LOCK.acquire(timeout=1)
    MODEL_LOCK.release()


def test_cancel_then_continue_does_not_redo_what_is_done(app, monkeypatch):
    reached, let_go = threading.Event(), threading.Event()

    class Slow(Left):
        def voice(self, sound):
            if len(Watched.calls) == 1:
                reached.set()
                let_go.wait(10)
            return super().voice(sound)

    monkeypatch.setitem(steps.STEPS, "voice_alone", Slow)
    job, _ = new(app, ("a.wav", file_of(talk(HOST))), ("b.wav", file_of(talk(HOST, HOST, HOST))))
    go(app, job)
    assert reached.wait(10)
    seen = app.post(f"/voice-from-clips/{job}/cancel").json()
    assert seen["state"] == "running" and seen["stopping"]
    assert app.delete(f"/voice-from-clips/{job}").status_code == 400
    let_go.set()
    seen = wait(app, job, "stopped")
    assert [c["done"] for c in seen["clips"]] == [["voice_alone"], []] and Watched.loaded == 0
    calls = len(Watched.calls)
    go(app, job)
    wait(app, job, "ready")
    assert len(Watched.calls) == calls + 3  # the three pieces of the second clip, from its beginning


def test_after_a_crash_the_work_is_shown_stopped_and_goes_on(app):
    job, _ = new(app, ("a.wav", file_of(talk(HOST))))
    path = work.folder(job) / "job.json"
    path.write_text(json.dumps(json.loads(path.read_text("utf-8")) | {"state": "running", "consent": True}), "utf-8")
    assert app.get("/voice-from-clips").json()[0]["state"] == "stopped"
    assert app.post(f"/voice-from-clips/{job}/start", json={}).status_code == 200
    wait(app, job, "ready")


def test_a_failure_is_said_in_plain_words_and_leaves_nothing_loaded(app, monkeypatch):
    class Broken(Left):
        def voice(self, sound):
            raise RuntimeError("CUDA out of memory. Tried to allocate 2 GiB")

    monkeypatch.setitem(steps.STEPS, "voice_alone", Broken)
    job, _ = new(app, ("a.wav", file_of(talk(HOST))))
    go(app, job)
    assert wait(app, job, "failed")["error"] == problems.GPU_MEMORY
    assert Watched.loaded == 0 and MODEL_LOCK.acquire(timeout=1)
    MODEL_LOCK.release()
    monkeypatch.setitem(steps.STEPS, "voice_alone", Left)
    go(app, job)
    assert wait(app, job, "ready")["error"] is None


def test_the_time_left_is_not_guessed_before_it_was_measured(app):
    job, _ = new(app, ("a.wav", file_of(talk(HOST))))
    assert app.get(f"/voice-from-clips/{job}").json()["left"]["sure"] is False
    go(app, job)
    assert wait(app, job, "ready")["left"] == {"seconds": 0, "sure": True, "done": 1.0}
    job, _ = new(app, ("b.wav", file_of(talk(GUEST))))
    assert app.get(f"/voice-from-clips/{job}").json()["left"]["sure"] is True


def test_clips_cannot_change_once_started_and_delete_leaves_nothing(app):
    job, clips = new(app, ("a.wav", file_of(talk(HOST))), ("b.wav", file_of(talk(GUEST))))
    assert app.delete(f"/voice-from-clips/{job}/clips/{clips[1]['id']}").status_code == 204
    go(app, job)
    wait(app, job, "ready")
    assert app.delete(f"/voice-from-clips/{job}/clips/{clips[0]['id']}").status_code == 400
    path = work.folder(job)
    assert app.delete(f"/voice-from-clips/{job}").status_code == 204
    assert not path.exists() and app.get(f"/voice-from-clips/{job}").status_code == 404


def test_the_pieces_of_a_long_clip_join_without_a_seam():
    class Same:
        def voice(self, sound):
            return sound

    for count in (RATE * 3, RATE * 10, RATE * 10 + 5, RATE * 25):
        sound = np.random.default_rng(2).uniform(-1, 1, (2, count)).astype(np.float32)
        assert np.abs(work.isolate(Same(), sound) - sound).max() < 1e-4


def test_two_pieces_that_differ_fade_into_each_other(monkeypatch):
    monkeypatch.setattr(work, "PIECE_S", 8)

    class Louder(steps.Separator):
        calls = 0

        def voice(self, sound):
            self.calls += 1
            return np.full_like(sound, self.calls)

    voice = work.isolate(Louder(), np.zeros((2, RATE * 25), np.float32))
    assert voice[0, 0] == 1 and voice[0, -1] == 4
    assert np.abs(np.diff(voice[0])).max() < 0.02


def test_a_part_is_heard_as_filmed_unless_the_background_was_loud(app):
    job, (clip,) = new(app, ("a.wav", file_of(talk(HOST))))
    kept = work.folder(job)
    (kept / "after").mkdir()
    sf.write(kept / "after" / f"{clip['id']}.flac", np.zeros(RATE * 6), RATE)
    for separated, silent in ((True, True), (False, False)):
        part = rules.Part(id="x", clip=clip["id"], start=0.0, end=2.0, print=np.zeros(1), background_db=0.0,
                          separated=separated)
        sound, rate = work.sound_of(job, part)
        assert len(sound) == 2 * rate and bool(np.abs(sound).max() < 0.001) is silent


@pytest.mark.parametrize("left, heard_dry", [(0.5, True), (0.999, False), (None, False)])
def test_less_echo_is_used_only_when_heard_and_when_the_voice_stays(app, monkeypatch, left, heard_dry):
    class Echo(steps.EchoRemover):
        name, licence = "made-up", "mit"

        def dry(self, sound, rate):  # None: takes so much that another voice is left
            return sound * left if left else talk(GUEST)[: len(sound), 0] + 0 * sound

    monkeypatch.setitem(steps.STEPS, "echo", Echo)
    job, _ = new(app, ("a.wav", file_of(talk(HOST))))
    go(app, job)
    assert wait(app, job, "ready", "failed")["state"] == "ready"
    (part,) = work.parts(job)
    assert part.dry is heard_dry
    heard = np.abs(work.sound_of(job, part)[0]).max()
    assert abs(heard - (0.15 if heard_dry else 0.3)) < 0.01


def test_the_components_must_be_there_before_the_work(app, monkeypatch, tmp_path):
    class Far(Tone):
        repo, revision, files = "somebody/far", "b" * 40, {"model.onnx": (3, "c" * 64)}

    monkeypatch.setattr("huggingface_hub.constants.HF_HUB_CACHE", str(tmp_path / "models"))
    monkeypatch.setitem(steps.STEPS, "who", Far)
    job, _ = new(app, ("a.wav", file_of(talk(HOST))))
    answer = go(app, job)
    assert answer.status_code == 400 and answer.json()["detail"] == "Download the components first."
    assert app.get(f"/voice-from-clips/{job}").json()["state"] == "new"


def test_two_people_at_once_and_short_breaths():
    say = steps.Speech
    assert rules.join([say(0, 2), say(2.3, 4), say(4, 5.2, True), say(5.2, 5.5), say(6, 17), say(17.2, 19)]) == [
        say(0, 4), say(4, 5.2, True), say(6, 17), say(17.2, 19)]


def test_noise_is_measured():
    voice = talk(HOST)[:, 0]
    assert rules.background_db(voice, voice) > 60
    assert rules.background_db(voice + 0.3 * talk(GUEST)[:, 0] / 0.3, voice) == pytest.approx(0, abs=0.5)
    noise = np.random.default_rng(3).standard_normal(len(voice)) * 0.1
    assert rules.floor_db(voice, RATE) > 30 > 15 > rules.floor_db(voice + noise, RATE)


# --- the voice


@pytest.fixture
def whole(app, monkeypatch):
    """The last stages, with a voice that copies the tone it is given."""
    monkeypatch.setattr(work, "LAST", ("words", "trials", "check"))
    SAID.clear()
    made = []

    def spoken(recordings, lines, check):
        assert Watched.loaded == 0  # never two models in memory
        made.append([text for _, text in recordings])
        sounds = []
        for _ in recordings:
            sounds.append([])
            for number, line in enumerate(lines):
                count = steps.SPEECH_RATE * 2 + 100 * (lines[0] == voice.CHECK_LINES[0]) + number + 1
                SAID[count] = line
                t = np.arange(count) / steps.SPEECH_RATE
                sounds[-1].append((0.3 * np.sin(2 * np.pi * HOST * t).astype(np.float32), steps.SPEECH_RATE))
        return sounds

    monkeypatch.setattr(voice, "spoken", spoken)
    app.made = made
    return app


def clips(count):
    return [(f"{n}.wav", file_of(talk(*[HOST] * 4, seconds=4.0 + n / 4))) for n in range(count)]


def test_from_the_clips_to_a_voice_that_speaks(whole):
    job, _ = new(whole, *clips(3))
    go(whole, job)
    seen = wait(whole, job, "ready", "failed")
    assert (seen["state"], seen["code"]) == ("ready", None)
    assert seen["voice"]["reasons"] == [] and seen["voice"]["words"] == 100
    assert {p["id"] for p in seen["parts"] if p["used"]} == set(seen["voice"]["parts"])
    assert whole.get(f"/voice-from-clips/{job}/voice").status_code == 200
    assert seen["left"]["done"] == 1.0 and Watched.most == 1 and Watched.loaded == 0

    # Words corrected: only the last stages are done again, and the text of the person is the one used
    part, listened = seen["voice"]["parts"][0], Watched.calls.count("voice")
    changed = whole.put(f"/voice-from-clips/{job}/parts/{part}", json={"words": "these are my own words now"}).json()
    assert changed["state"] == "sorted" and changed["voice"] is None
    assert whole.get(f"/voice-from-clips/{job}/voice").status_code == 404
    whole.made.clear()
    go(whole, job)
    wait(whole, job, "ready", "failed")
    assert Watched.calls.count("voice") == listened
    assert any("these are my own words now" in text for text in whole.made[0])


def test_a_part_taken_out_is_not_used_again(whole):
    job, _ = new(whole, *clips(4))
    go(whole, job)
    part = wait(whole, job, "ready", "failed")["voice"]["parts"][0]
    whole.put(f"/voice-from-clips/{job}/parts/{part}", json={"use": False})
    go(whole, job)
    seen = wait(whole, job, "ready", "failed")
    assert seen["voice"]["parts"] and part not in seen["voice"]["parts"]


def test_too_little_speech_is_said_then_a_clip_more_is_enough(whole):
    first, *others = clips(4)
    job, _ = new(whole, first)
    go(whole, job)
    seen = wait(whole, job, "ready", "failed")
    assert seen["voice"]["reasons"] == ["not_enough"] and seen["voice"]["needed"] > seen["voice"]["clean"]
    assert whole.post(f"/voice-from-clips/{job}/save", json={"name": "Narrator"}).status_code == 400
    for name, content in others:
        whole.put(f"/voice-from-clips/{job}/clips", params={"name": name}, content=content)
    go(whole, job)
    assert wait(whole, job, "ready", "failed")["voice"]["reasons"] == []


def test_a_failure_says_where_and_why(whole, monkeypatch):
    def broken(*_):
        raise MemoryError("not enough memory")

    monkeypatch.setattr(voice, "spoken", broken)
    job, _ = new(whole, *clips(3))
    go(whole, job)
    seen = wait(whole, job, "ready", "failed")
    assert (seen["state"], seen["code"], seen["error"]) == ("failed", "MEMORY (trials)", problems.MEMORY)


def test_a_card_that_fails_leaves_the_next_try_to_the_processor(whole, monkeypatch):
    from backend.services import accelerator

    def broken(*_):
        raise RuntimeError("CUDA error: device lost")

    gave_up = []
    monkeypatch.setattr(accelerator, "give_up_card", lambda *why: gave_up.append(why))
    monkeypatch.setattr(voice, "spoken", broken)
    job, _ = new(whole, *clips(3))
    go(whole, job)
    assert wait(whole, job, "ready", "failed")["state"] == "failed" and len(gave_up) == 1


@pytest.mark.parametrize("broken", [False, True])
def test_saving_adds_the_voice_and_gives_the_disk_back(whole, monkeypatch, broken):
    from backend.services import profiles

    calls = []

    async def create(data, db):
        calls.append((data.name, data.consent))
        return type("Profile", (), {"id": "p"})()

    async def sample(profile_id, path, text, db):
        if broken:
            raise ValueError("no")
        calls.append((profile_id, sf.info(path).duration >= 10, bool(text)))

    async def remove(profile_id, db):
        calls.append("removed")

    monkeypatch.setattr(profiles, "create_profile", create)
    monkeypatch.setattr(profiles, "add_profile_sample", sample)
    monkeypatch.setattr(profiles, "delete_profile", remove)
    job, _ = new(whole, *clips(3))
    go(whole, job)
    wait(whole, job, "ready", "failed")
    if broken:
        with pytest.raises(ValueError):
            whole.post(f"/voice-from-clips/{job}/save", json={"name": "Narrator"})
        assert calls == [("Narrator", True), "removed"] and work.folder(job).exists()
        return
    whole.post(f"/voice-from-clips/{job}/save", json={"name": "Narrator"})
    assert calls == [("Narrator", True), ("p", True, True)]
    assert whole.get(f"/voice-from-clips/{job}").status_code == 404


def test_trial_recordings_do_not_cache_voice_prompts(tmp_path, monkeypatch):
    calls = []

    class FakeBackend:
        async def create_voice_prompt(self, path, text, use_cache=True):
            calls.append((path, text, use_cache))
            return {"prompt": "ok"}, False

    async def fake_load(engine, size):
        return None

    async def fake_gen(backend, line, prompt, **kwargs):
        return np.zeros(steps.SPEECH_RATE, np.float32), steps.SPEECH_RATE

    monkeypatch.setattr("backend.backends.get_tts_backend_for_engine", lambda engine: FakeBackend())
    monkeypatch.setattr("backend.backends.load_engine_model", fake_load)
    monkeypatch.setattr("backend.utils.chunked_tts.generate_chunked_for_engine", fake_gen)
    monkeypatch.setattr(voice, "size", lambda: "0.6B")
    recording = tmp_path / "long.wav"
    voice.spoken([(recording, "hello world")], ["say this"], lambda done: None)
    assert calls == [(str(recording), "hello world", False)]

    from backend.services import accelerator

    async def card_breaks_once(backend, line, prompt, **kwargs):
        if not gave_up:
            raise RuntimeError("CUDA error: an illegal memory access was encountered")
        return await fake_gen(backend, line, prompt)

    gave_up = []
    monkeypatch.setattr(accelerator, "give_up_card", lambda *why: gave_up.append(why))
    monkeypatch.setattr("backend.utils.chunked_tts.generate_chunked_for_engine", card_breaks_once)
    assert len(voice.spoken([(recording, "hello world")], ["say this"], lambda done: None)[0]) == 1
    assert len(gave_up) == 1  # the same line, said again on the processor


@pytest.mark.parametrize("mode", ["error", "cancel"])
def test_voice_model_is_unloaded_on_failure_and_cancel_during_trials(whole, monkeypatch, mode):
    import asyncio

    from backend.utils.model_lock import CANCELLED

    events = []
    monkeypatch.setattr("backend.backends.unload_all_loaded_models", lambda: events.append("unload"))
    monkeypatch.setattr(work, "empty_card", lambda: events.append("empty"))

    def broken(recordings, lines, check):
        token = CANCELLED.get()
        events.append(("spoken", isinstance(token, threading.Event)))
        if mode == "cancel":
            token.set()
            raise asyncio.CancelledError
        raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(voice, "spoken", broken)
    job, _ = new(whole, *clips(3))
    go(whole, job)
    seen = wait(whole, job, "stopped", "failed", "ready")
    assert seen["state"] == ("stopped" if mode == "cancel" else "failed")
    after_spoken = events[events.index(("spoken", True)) + 1 :]
    assert "unload" in after_spoken and "empty" in after_spoken
    assert CANCELLED.get() is None


def test_generated_voice_wav_is_tagged_synthetic_while_reference_is_not(whole):
    from backend.utils import synthetic

    job, _ = new(whole, *clips(3))
    go(whole, job)
    wait(whole, job, "ready", "failed")
    response = whole.get(f"/voice-from-clips/{job}/voice")
    assert response.status_code == 200
    with sf.SoundFile(io.BytesIO(response.content)) as generated:
        assert generated.title == synthetic.TITLE
        assert generated.software.startswith("voix-studio")
        assert generated.comment == synthetic.COMMENT
    picked = work.load(job)["picked"]["name"]
    with sf.SoundFile(work.folder(job) / "voice" / f"{picked}.wav") as reference:
        assert reference.title != synthetic.TITLE


def test_save_is_refused_while_job_is_running(whole, monkeypatch):
    from backend.services import profiles

    created = []

    async def create(data, db):
        created.append(data.name)
        return type("Profile", (), {"id": "p"})()

    monkeypatch.setattr(profiles, "create_profile", create)
    job, _ = new(whole, *clips(3))
    go(whole, job)
    wait(whole, job, "ready", "failed")
    monkeypatch.setitem(work._running, job, type("W", (), {"stop": threading.Event(), "join": lambda self, *_: None})())
    answer = whole.post(f"/voice-from-clips/{job}/save", json={"name": "Narrator"})
    assert answer.status_code == 400 and created == []


def test_a_file_held_by_another_program_does_not_lose_the_voice(tmp_path, monkeypatch):
    """Windows refuses to replace an open file. Seen for real at 90 %: the screen was reading the speeds."""
    monkeypatch.setattr(config, "get_data_dir", lambda: tmp_path)
    work._remember_speed("words", 1.0)
    held = (tmp_path / "voice-from-clips" / "speed.json").open(encoding="utf-8")
    threading.Timer(0.5, held.close).start()
    work._remember_speed("words", 2.0)
    assert list(work._speeds().values()) == [2.0]

    def refused(*_):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(work.weights, "put", refused)
    work._remember_speed("words", 3.0)  # noted in the log, the work goes on
    assert list(work._speeds().values()) == [2.0]


def ready_job(whole, monkeypatch):
    from backend.services import profiles

    async def done(*_):
        return type("Profile", (), {"id": "p"})()

    monkeypatch.setattr(profiles, "create_profile", done)
    monkeypatch.setattr(profiles, "add_profile_sample", done)
    job, _ = new(whole, *clips(3))
    go(whole, job)
    wait(whole, job, "ready", "failed")
    return job, work.folder(job)


@pytest.mark.parametrize("ask", ["save", "start again"])
def test_a_clip_still_played_does_not_stop_save_nor_start_again(whole, monkeypatch, ask):
    """Windows refuses to delete an open file: the voice goes away at once, its last files at the next start."""
    job, place = ready_job(whole, monkeypatch)
    with next((place / "before").glob("*.flac")).open("rb"):
        answer = (whole.post(f"/voice-from-clips/{job}/save", json={"name": "Narrator"}) if ask == "save"
                  else whole.delete(f"/voice-from-clips/{job}"))
        assert answer.status_code == (200 if ask == "save" else 204)
        assert whole.get("/voice-from-clips").json() == []
    work.clean()
    assert not place.exists()


def test_a_voice_is_saved_even_when_nothing_can_be_deleted(whole, monkeypatch, caplog):
    job, place = ready_job(whole, monkeypatch)
    with (place / "job.json").open("rb"):
        assert whole.post(f"/voice-from-clips/{job}/save", json={"name": "Narrator"}).status_code == 200
    assert "could not be deleted" in caplog.text and job not in caplog.text and "job.json" not in caplog.text


def test_a_clip_still_played_can_be_removed(app):
    job, (clip, _) = new(app, *clips(2))
    with next((work.folder(job) / "before").glob(f"{clip['id']}.flac")).open("rb"):
        assert app.delete(f"/voice-from-clips/{job}/clips/{clip['id']}").status_code == 204


def test_the_cleaning_stays_in_the_work_folder(app, tmp_path):
    job, _ = new(app, *clips(1))
    root, elsewhere = work._root(), tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept.txt").write_text("x")
    (root / "notes").mkdir()
    left, link = root / str(uuid.uuid4()), root / str(uuid.uuid4())
    left.mkdir()
    for place in (link, left / "inside"):
        try:
            place.symlink_to(elsewhere, target_is_directory=True)
        except OSError:  # Windows without the right to make links: a junction needs none
            import _winapi

            _winapi.CreateJunction(str(elsewhere), str(place))
    work.clean()
    assert not left.exists() and link.exists() and (root / "notes").exists() and work.folder(job).exists()
    assert (elsewhere / "kept.txt").exists()
