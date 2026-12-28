"""The timbre of a voice: what each slider changes, and that the synthetic-voice mark survives all of it.

    python -m unittest backend.tests.test_timbre
"""

import asyncio
import itertools
import json
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

import numpy as np
import soundfile as sf
from scipy.signal import lfilter
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend import config
from backend.backends.base import run_stoppable
from backend.database import Base, Generation, GenerationVersion, StoryItem, VoiceProfile
from backend.routes.history import get_generation
from backend.services import game_lines, task_queue, versions
from backend.utils import synthetic
from backend.utils.effects import BUILTIN_PRESETS, EFFECT_REGISTRY, apply_effects, validate_effects_chain

RATE = 24000


def speech(seconds=4):
    """A speech-like sound computed here: pulses at 120 Hz through vowel resonances. Nobody's voice."""
    rng = np.random.default_rng(1)
    t = np.arange(RATE * seconds) / RATE
    pulses = (np.diff(np.floor(np.cumsum(120 + 10 * np.sin(2 * np.pi * 0.7 * t)) / RATE), prepend=0) > 0).astype(float)
    source, sound = pulses + 0.02 * rng.standard_normal(t.size), np.zeros(t.size)
    vowels = [(730, 1090, 2440), (270, 2290, 3010), (530, 1840, 2480), (300, 870, 2240), (660, 1720, 2410)]
    step = RATE // 4
    for number, start in enumerate(range(0, t.size, step)):
        piece = source[start : start + step]
        for frequency in vowels[number % 5]:
            r = np.exp(-np.pi * 90 / RATE)
            piece = lfilter([1 - r], [1, -2 * r * np.cos(2 * np.pi * frequency / RATE), r * r], piece)
        sound[start : start + step] = piece * np.hanning(piece.size) ** 0.5
    return (0.4 * sound / np.abs(sound).max()).astype(np.float32)


def timbre(**params):
    return [{"type": "timbre", "enabled": True, "params": params}]


def pitch(audio):
    import librosa

    found, voiced, _ = librosa.pyin(audio, fmin=60, fmax=400, sr=RATE)
    return float(np.nanmedian(found[voiced]))


def spectrum(audio):
    """The average spectrum on a semitone scale, smoothed so that only the resonances are left."""
    from scipy.ndimage import gaussian_filter1d

    frames = np.lib.stride_tricks.sliding_window_view(audio, 512)[::128] * np.hanning(512)
    power = np.mean(np.abs(np.fft.rfft(frames)) ** 2, 0)
    notes = 250 * 2 ** (np.arange(0, 54, 0.25) / 12)
    return gaussian_filter1d(np.log(np.interp(notes, np.fft.rfftfreq(512, 1 / RATE), power) + 1e-9), 5)


def resonance_shift(before, after):
    """How many semitones the resonances moved."""
    a, b = spectrum(before), spectrum(after)
    fit = {k: np.corrcoef(a[max(0, -k) : len(a) - max(0, k)], b[max(0, k) : len(b) + min(0, k)])[0, 1] for k in range(-32, 33)}
    return max(fit, key=fit.get) / 4


def found_mark(audio):
    return float(synthetic._watermarker().get_watermark(audio, sample_rate=RATE).mean())


class Sliders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.audio = speech()

    def test_pitch_moves_the_note_and_not_the_length(self):
        out = apply_effects(self.audio, RATE, timbre(pitch=4))
        self.assertAlmostEqual(12 * np.log2(pitch(out) / pitch(self.audio)), 4, delta=0.5)
        self.assertAlmostEqual(len(out) / len(self.audio), 1, delta=0.01)

    def test_depth_moves_the_resonances_and_not_the_note(self):
        for depth in (-3, 3):
            out = apply_effects(self.audio, RATE, timbre(depth=depth))
            self.assertAlmostEqual(12 * np.log2(pitch(out) / pitch(self.audio)), 0, delta=0.4)
            self.assertAlmostEqual(resonance_shift(self.audio, out), depth, delta=1.25)
            self.assertAlmostEqual(len(out) / len(self.audio), 1, delta=0.01)

    def test_speed_changes_the_length_and_not_the_note(self):
        out = apply_effects(self.audio, RATE, timbre(speed=1.25))
        self.assertAlmostEqual(len(self.audio) / len(out), 1.25, delta=0.02)
        self.assertAlmostEqual(12 * np.log2(pitch(out) / pitch(self.audio)), 0, delta=0.4)

    def test_brightness_raises_the_high_sounds(self):
        def high(audio):
            power = np.abs(np.fft.rfft(audio)) ** 2
            return 10 * np.log10(power[np.fft.rfftfreq(len(audio), 1 / RATE) > 3000].sum() / power.sum())

        plain, bright, dark = (high(apply_effects(self.audio, RATE, timbre(brightness=b))) for b in (0, 6, -6))
        self.assertGreater(bright, plain + 2)
        self.assertLess(dark, plain - 2)

    def test_never_clips(self):
        loud = self.audio / np.abs(self.audio).max() * 0.98
        for chain in [timbre(brightness=EFFECT_REGISTRY["timbre"]["params"]["brightness"]["max"], depth=2),
                      *[p["effects_chain"] for p in BUILTIN_PRESETS.values()]]:
            self.assertLessEqual(np.abs(apply_effects(loud, RATE, chain)).max(), 1.0)

    def test_out_of_range_is_refused(self):
        self.assertIsNotNone(validate_effects_chain(timbre(pitch=99)))
        self.assertIsNone(validate_effects_chain(timbre(pitch=-2, depth=1, speed=1.1, brightness=3)))

    def test_mark_found_on_every_extreme_combination(self):
        """Every corner of the four sliders, alone and through each preset filter: 1.0 or the range is too wide."""
        ranges = {k: (p["min"], p["max"]) for k, p in EFFECT_REGISTRY["timbre"]["params"].items()}
        filters = [[], BUILTIN_PRESETS["radio"]["effects_chain"], BUILTIN_PRESETS["phone"]["effects_chain"]]
        self.assertLess(found_mark(self.audio), 0.5)  # the detector does say no
        weak = {}
        for corner in itertools.product(*ranges.values()):
            for number, after in enumerate(filters):
                out = apply_effects(self.audio, RATE, timbre(**dict(zip(ranges, corner))) + after)
                mark = found_mark(np.round(out * 32767) / 32768)  # as written in a 16-bit file
                if mark < 1:
                    weak[(*corner, number)] = mark
        self.assertEqual(weak, {})


class OnASound(unittest.TestCase):
    """A timbre on a finished sound: made from the clean take, every version kept."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        previous = config.get_data_dir()
        self.addCleanup(config.set_data_dir, previous)
        config.set_data_dir(folder.name)
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.addCleanup(engine.dispose)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        self.clean = config.get_generations_dir() / "g.wav"
        sf.write(self.clean, speech(2), RATE)
        self.db.add(Generation(id="g", profile_id="p", text="Hi", language="en", audio_path=str(self.clean), duration=2))
        self.db.commit()
        self.original = versions.create_version("g", "original", str(self.clean), self.db, is_default=True)

    def files(self):
        return len(list(config.get_generations_dir().glob("*.wav")))

    def test_the_last_timbre_is_the_one_heard(self):
        for value in (1.25, 0.8):
            shown = versions.set_timbre("g", timbre(speed=value), self.db)
        self.assertEqual(self.db.query(GenerationVersion).count(), 3)
        self.assertEqual(self.files(), 3)
        self.assertTrue(shown.is_default)
        gen = self.db.get(Generation, "g")
        self.assertEqual(gen.audio_path, shown.audio_path)
        self.assertAlmostEqual(gen.duration, 2.5, delta=0.05)  # from the clean take: not 0.8 over 1.25

    def test_natural_gives_the_clean_take_back(self):
        versions.set_timbre("g", timbre(speed=1.25), self.db)
        shown = versions.set_timbre("g", [], self.db)
        self.assertEqual(shown.id, self.original.id)
        self.assertEqual((self.db.query(GenerationVersion).count(), self.files()), (2, 2))
        self.assertAlmostEqual(self.db.get(Generation, "g").duration, 2, delta=0.01)

    def test_one_sound_asked_alone_says_which_timbre_is_heard(self):
        """The studio follows one sound: without its versions it could not show nor change the timbre."""
        self.db.add(VoiceProfile(id="p", name="Keeper"))
        self.db.get(Generation, "g").profile_id = "p"
        self.db.commit()
        shown = versions.set_timbre("g", timbre(speed=1.25), self.db)
        asked = asyncio.run(get_generation("g", self.db))
        self.assertEqual(asked.active_version_id, shown.id)
        self.assertEqual(len(asked.versions), 2)

    def test_a_timbre_used_in_a_story_is_kept(self):
        used = versions.set_timbre("g", timbre(speed=1.25), self.db)
        self.db.add(StoryItem(id="i", story_id="s", generation_id="g", version_id=used.id, start_time_ms=0))
        self.db.commit()
        versions.set_timbre("g", [], self.db)
        self.assertIsNotNone(self.db.get(GenerationVersion, used.id))
        self.assertEqual(self.files(), 2)

    def test_a_line_says_when_its_voice_got_another_timbre(self):
        """So the batch can follow the voice without speaking the lines again."""
        self.db.add(VoiceProfile(id="p", name="Keeper", effects_chain=json.dumps(timbre(speed=1.25))))
        self.db.commit()
        game_lines.save("q", {"cast": {"K": "Keeper"}, "lines": [
            {"id": "a", "character": "K", "text": "Hi", "tone": "neutral", "version": 1, "chosen": "", "takes": ["g"]}]})
        take = game_lines.view(self.db, "q")["lines"][0]["takes"][0]
        self.assertEqual(take["timbre"], timbre(speed=1.25))
        versions.set_timbre("g", take["timbre"], self.db)
        self.assertIsNone(game_lines.view(self.db, "q")["lines"][0]["takes"][0]["timbre"])


class Cancel(unittest.TestCase):
    def test_a_sound_cancelled_before_its_first_step_is_not_left_running(self):
        """Cancelling a whole batch reached the next job between its start and its first line: it waited forever."""
        async def play():
            failed = []

            async def note(generation_id, error):
                failed.append((generation_id, error))

            async def job():
                await asyncio.sleep(5)

            with mock.patch.object(task_queue, "_force_fail_if_active", note):
                task_queue.init_queue(force=True)
                task_queue.enqueue_generation("next", job())
                while task_queue.cancel_generation("next") != "running":
                    task_queue._queued_generation_ids.add("next")
                    task_queue._cancelled_generation_ids.clear()
                    await asyncio.sleep(0)
                await asyncio.wait_for(task_queue._generation_queue.join(), 2)
                task_queue._generation_worker_task.cancel()
            return failed

        self.assertEqual(asyncio.run(play()), [("next", "Generation cancelled")])

    def test_cancel_stops_the_computation_and_not_the_next_one(self):
        """It went on behind: the next sound took 142 s instead of 20."""
        import torch

        model, steps = torch.nn.Identity(), {"first": 0, "next": 0}

        def speak(name, count):
            for _ in range(count):
                model(torch.zeros(1))
                steps[name] += 1
                time.sleep(0.01)
            return name

        async def play():
            first = asyncio.create_task(run_stoppable(lambda: speak("first", 300), model))
            await asyncio.sleep(0.1)
            first.cancel()
            done = await run_stoppable(lambda: speak("next", 20), model)
            stopped_at = steps["first"]
            await asyncio.sleep(0.1)
            return done, stopped_at

        done, stopped_at = asyncio.run(play())
        self.assertEqual((done, steps["next"]), ("next", 20))
        self.assertLess(stopped_at, 40)
        self.assertEqual(steps["first"], stopped_at)
        self.assertFalse(model._forward_pre_hooks)

    def test_a_model_whose_loading_was_cancelled_is_not_loaded_twice(self):
        """The second loading ran beside the first one and broke the sound asked after the cancel."""
        from backend.backends.pytorch_backend import PyTorchTTSBackend

        loads = []

        def slow(*_args, **_kwargs):
            loads.append("in")
            time.sleep(0.2)
            loads.append("out")
            return object()

        async def play():
            backend = PyTorchTTSBackend("0.6B")
            first = asyncio.create_task(backend.load_model_async("0.6B"))
            await asyncio.sleep(0.05)
            first.cancel()
            await backend.load_model_async("0.6B")

        fake = types.SimpleNamespace(Qwen3TTSModel=types.SimpleNamespace(from_pretrained=slow))
        with mock.patch.dict(sys.modules, qwen_tts=fake):
            asyncio.run(play())
        self.assertEqual(loads, ["in", "out"])


if __name__ == "__main__":
    unittest.main()
