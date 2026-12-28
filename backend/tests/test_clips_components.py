"""The components of « Make a voice from clips », without their weights: made-up numbers, made-up sounds."""

import hashlib
import json

import numpy as np
import pytest
import torch

from backend.clips import components, rules, steps
from backend.clips.networks import Ecapa, fbank

RATE = steps.SPEECH_RATE


def test_the_network_has_the_layers_of_the_published_weights():
    with torch.device("meta"):
        who = Ecapa()
    names = sorted(f"{k} {tuple(v.shape)}" for k, v in who.state_dict().items())
    seen = hashlib.sha256("\n".join(names).encode()).hexdigest()
    assert seen == "a935bec92e2078e60faf1e4907f74cb66c22b26bdcf7326bfca33829f83c92e2"


@pytest.mark.parametrize("samples", [44100 * 3 + 77, 100])
def test_a_sound_left_as_it_is_by_the_network_comes_back_the_same(monkeypatch, samples):
    class Same:
        def run(self, _, entry):
            count = entry["feat_erb"].shape[2]
            assert entry["feat_erb"].shape == (1, 1, count, 32) and entry["feat_spec"].shape == (1, 2, count, 96)
            turn = np.zeros((1, 5, count, 96, 2), np.float32)
            turn[0, 2, ..., 0] = 1  # the moment itself
            return np.ones((1, 1, count, 32), np.float32), turn

    monkeypatch.setattr(components, "_session", lambda path: Same())
    step = components.DeepFilterVoice()
    step.load(components.Path("."), "cpu")
    t = np.arange(samples) / 44100
    sound = np.stack([np.sin(2 * np.pi * 300 * t) + np.sin(2 * np.pi * 9000 * t)] * 2).astype(np.float32) * 0.1
    voice = step.voice(sound)
    assert voice.shape == sound.shape and voice.dtype == np.float32
    middle = slice(samples // 4, samples // 2)
    assert np.abs(voice - sound)[:, middle].max() < (0.002 if samples > 1000 else 0.2)


def test_a_file_that_would_run_code_is_refused(tmp_path):
    class Evil:
        def __reduce__(self):
            return (print, ("this must never run",))

    torch.save({"fc": Evil()}, tmp_path / "embedding_model.ckpt")
    with pytest.raises(Exception, match="(?i)weights.only"):
        components.EcapaPrint().load(tmp_path, "cpu")


def test_the_bands_follow_the_pitch_and_not_the_volume():
    t = np.arange(RATE) / RATE
    sound = torch.tensor(np.concatenate([0.1 * np.sin(2 * np.pi * hz * t) for hz in (300, 3000)]), dtype=torch.float32)
    bands = fbank(sound)
    assert bands.shape == (1, 201, 80) and bands[0, 50].argmax() < 20 < bands[0, 150].argmax()
    assert torch.allclose(bands, fbank(sound * 0.5), atol=1e-2)
    # The same sound in SpeechBrain 1.1.0 itself
    some = [float(bands[0, i, j]) for i, j in ((50, 5), (50, 40), (150, 5), (150, 40), (150, 57))]
    assert np.allclose(some, [12.61, 14.95, -14.6, -16.2, -14.85], atol=0.05)


def test_a_voice_print_has_length_one_even_for_a_very_short_or_silent_sound(tmp_path, monkeypatch):
    def small():
        return Ecapa(16, 24)

    torch.manual_seed(0)
    torch.save(small().state_dict(), tmp_path / "embedding_model.ckpt")
    monkeypatch.setattr("backend.clips.networks.Ecapa", small)
    step = components.EcapaPrint()
    step.load(tmp_path, "cpu")
    for sound in (np.random.default_rng(0).standard_normal(RATE * 2), np.ones(40), np.zeros(RATE)):
        vector = step.voice_print(sound.astype(np.float32))
        assert vector.shape == (192,) and abs(np.linalg.norm(vector) - 1) < 1e-3


# --- who speaks when


class Room:
    """Stands for the session: people speak at the seconds given, wherever the window is."""

    def __init__(self, *spoken, seconds):
        self.spoken, self.windows = spoken, 0
        self.clock = np.zeros(int(seconds * RATE) + 160000, np.float32)
        self.clock[: int(seconds * RATE)] = np.arange(int(seconds * RATE)) / RATE + 1  # a sound that says its time

    def get_inputs(self):
        return [type("Entry", (), {"name": "input_values"})]

    def run(self, _, entry):
        self.windows += 1
        sound = entry["input_values"]
        assert sound.shape == (1, 1, 160000) and sound.dtype == np.float32
        chances = np.full((1, 589, 7), 1e-6)
        for frame in range(589):
            now = sound[0, 0, 495 + 270 * frame] - 1
            people = sum(a <= now < b for a, b in self.spoken) if now >= 0 else 0
            chances[0, frame, {0: 0, 1: 1 + self.windows % 3, 2: 4 + self.windows % 3}[people]] = 1
        return [np.log(chances)]


def hear(*spoken, seconds):
    step = components.PyannoteSpeech()
    step.session = Room(*spoken, seconds=seconds)
    return step.speech(step.session.clock[: int(seconds * RATE)]), step


@pytest.mark.parametrize("seconds", [4, 10, 23.7])
def test_speech_is_found_where_it_is_whatever_the_window(seconds):
    found, _ = hear((1, 3), (seconds - 0.9, seconds), seconds=seconds)
    assert len(found) == 2 and not any(s.together for s in found)
    for (start, end, _), (a, b) in zip(found, [(1, 3), (seconds - 0.9, seconds)]):
        assert abs(start - a) < 0.03 and abs(end - b) < 0.03 and end <= seconds


@pytest.mark.parametrize("seconds", [9.5, 12, 26])
def test_the_moment_with_two_people_is_a_piece_of_its_own(seconds):
    found, _ = hear((1, 9), (5, 6.5), seconds=seconds)
    assert [s.together for s in found] == [False, True, False]
    assert abs(found[1].start - 5) < 0.03 and abs(found[1].end - 6.5) < 0.03
    assert [s.together for s in rules.join(found)] == [False, True, False]


def test_somebody_who_never_breathes_is_cut_in_parts():
    found, _ = hear((0, 40), seconds=40)
    assert found[0].start == 0 and abs(found[-1].end - 40) < 0.03
    assert all(a.end == b.start for a, b in zip(found, found[1:]))
    assert max(s.end - s.start for s in found) <= rules.LONGEST_S


@pytest.mark.parametrize("seconds", [5, 10])
def test_silence_is_not_speech(seconds):
    assert hear(seconds=seconds)[0] == []
    assert len(hear((1, 3), seconds=seconds)[0]) == 1


# --- echo


def room(late):
    """Syllables made of pulses, and the same in a room."""
    from scipy.signal import lfilter

    rng = np.random.default_rng(3)
    voice, at = np.zeros(RATE * 6), 0
    while at < RATE * 5.5:
        size = int(RATE * rng.uniform(0.12, 0.3))
        sound = (np.arange(size) * rng.uniform(100, 160) / RATE % 1 < 0.1) - 0.1
        for hz in rng.uniform([300, 900, 2200], [800, 2000, 3200]):
            sound = lfilter([0.03], [1, -1.94 * np.cos(2 * np.pi * hz / RATE), 0.97**2], sound)
        voice[at : at + size] = sound / np.abs(sound).max() * np.hanning(size) * 0.3
        at += size + int(RATE * rng.choice([0.03, 0.03, 0.03, 0.4]))
    size = int(0.3 * RATE)
    tail = rng.standard_normal(size) * 10 ** (-3 * np.arange(size) / size) * late
    tail[0] = 1
    early = tail.copy()
    early[int(0.05 * RATE) :] = 0
    noise = 2e-4 * rng.standard_normal(len(voice))
    return [(np.convolve(voice, h)[: len(voice)] + noise).astype(np.float32) for h in (tail, early)]


def apart(sound, other):
    return 10 * np.log10(np.sum(sound**2) / np.sum((sound - other) ** 2))


def test_echo_goes_down_and_a_dry_voice_is_left_alone():
    step = components.WpeEcho()
    heard, wanted = room(0.08)
    dry = step.dry(heard, RATE)
    assert dry.shape == heard.shape and dry.dtype == np.float32
    assert apart(wanted, dry) > apart(wanted, heard) + 1.5
    assert rules.background_db(heard, heard - dry) > rules.ECHO_DB
    near, _ = room(0)
    assert rules.background_db(near, near - step.dry(near, RATE)) < rules.ECHO_DB


@pytest.mark.parametrize("sound", [np.zeros(RATE), np.zeros(10), np.ones(200)])
def test_echo_of_nothing_is_nothing(sound):
    dry = components.WpeEcho().dry(sound.astype(np.float32), RATE)
    assert dry.shape == sound.shape and np.isfinite(dry).all()


# --- laughter, shouts, music


@pytest.mark.parametrize("when", [1, 2])
def test_a_laugh_is_heard_anywhere_in_a_long_part(tmp_path, when):
    from transformers import ASTConfig, ASTFeatureExtractor, ASTForAudioClassification

    names = [n for group in components.AstSounds.LABELS.values() for n in group] + ["Speech"]
    small = ASTConfig(hidden_size=16, num_hidden_layers=1, num_attention_heads=2, intermediate_size=16,
                      id2label=dict(enumerate(names)), label2id={n: i for i, n in enumerate(names)})
    ASTForAudioClassification(small).save_pretrained(tmp_path)
    ASTFeatureExtractor().save_pretrained(tmp_path)
    step = components.AstSounds()
    step.load(tmp_path, "cpu")
    real, heard = step.model, []

    def listen(**entry):
        heard.append(entry["input_values"].shape)
        answer = real(**entry)
        answer.logits[:] = -9
        answer.logits[0, names.index("Giggle")] = 2.0 if len(heard) == when else -9
        return answer

    listen.config = real.config
    step.model = listen
    tags = step.tags(np.random.default_rng(0).standard_normal(RATE * 12).astype(np.float32) * 0.1)
    assert heard == [(1, 1024, 128)] * 2
    assert tags["laugh"] > 0.8 and tags["shout"] < 0.01 and tags["music"] < 0.01


# --- what is declared


def test_every_component_says_its_licence_and_its_files():
    assert set(steps.STEPS) == set(steps.KINDS)
    assert {s.licence for s in steps.STEPS.values()} <= {"MIT", "Apache-2.0", "BSD-3-Clause"}
    for step in steps.STEPS.values():
        assert bool(step.files) == bool(step.repo)
    json.dumps([s.files for s in steps.STEPS.values()])
