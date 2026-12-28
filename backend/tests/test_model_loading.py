"""One model is loaded or unloaded at a time, whatever the engine, the cancels and the failures.

The models here are toys of a few KB, made on the spot, read by the real ``transformers`` loader.
"""

import asyncio
import random
import tempfile
import threading
import time
import unittest
from unittest import mock

import torch
from transformers import BertConfig, BertModel

from backend import backends
from backend.backends.base import run_stoppable
from backend.backends.chatterbox_backend import ChatterboxTTSBackend
from backend.backends.kokoro_backend import KokoroTTSBackend
from backend.backends.luxtts_backend import LuxTTSBackend
from backend.backends.pytorch_backend import PyTorchSTTBackend, PyTorchTTSBackend
from backend.backends.qwen_custom_voice_backend import QwenCustomVoiceBackend
from backend.backends.qwen_llm_backend import PyTorchQwenLLMBackend
from backend.backends.qwen_voice_design_backend import QwenVoiceDesignBackend
from backend.utils.model_lock import run_alone

TRIALS = 150


class Broken(OSError):
    pass


plan = threading.local()  # what the loading running in this thread will do


class Toy(BertModel):
    def __init__(self, config):  # called when transformers has already changed torch for every thread
        time.sleep(getattr(plan, "inside", 0))
        super().__init__(config)
        if getattr(plan, "fail", False):
            raise Broken("Error while deserializing header: incomplete metadata")


class Loads:
    """The real loader on a toy, slowed down at will, counting how many run together."""

    def __init__(self, folder):
        self.folder, self.now, self.peak, self.total = folder, 0, 0, 0
        self.delay, self.fail = (0.0, 0.0), False
        self.count = threading.Lock()

    def __call__(self, *_args, **_kwargs):
        with self.count:
            self.now, self.total = self.now + 1, self.total + 1
            self.peak = max(self.peak, self.now)
        before, plan.inside = self.delay
        plan.fail = self.fail
        try:
            time.sleep(before)
            model = Toy.from_pretrained(self.folder, torch_dtype=torch.bfloat16)
            model.model = mock.Mock(talker=model)
            return model
        finally:
            with self.count:
                self.now -= 1


def works(model) -> bool:
    """What failed for the tester: a model made of nothing, and torch left in another precision."""
    with torch.no_grad():
        model(input_ids=torch.tensor([[1, 2, 3]]))
    torch.nn.Linear(2, 2)(torch.zeros(1, 2))
    return torch.get_default_dtype() == torch.float32


class Loading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        BertModel(BertConfig(vocab_size=8, hidden_size=8, num_hidden_layers=1, num_attention_heads=1,
                             intermediate_size=8, max_position_embeddings=8)).save_pretrained(cls.folder.name)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def setUp(self):
        self.loads = loads = Loads(self.folder.name)

        def direct(backend, *_size):
            """Engines whose library is not needed here: their own way in, the toy as the weights."""
            setattr(backend, "_model" if isinstance(backend, KokoroTTSBackend) else "model", loads())

        for patch in (
            mock.patch("qwen_tts.Qwen3TTSModel.from_pretrained", loads),
            mock.patch("transformers.WhisperProcessor.from_pretrained", mock.Mock()),
            mock.patch("transformers.WhisperForConditionalGeneration.from_pretrained", loads),
            mock.patch("transformers.AutoTokenizer.from_pretrained", mock.Mock()),
            mock.patch("transformers.AutoModelForCausalLM.from_pretrained", loads),
            mock.patch.object(ChatterboxTTSBackend, "_load_model_sync", direct),
            mock.patch.object(KokoroTTSBackend, "_load_model_sync", direct),
            mock.patch.object(LuxTTSBackend, "_load_model_sync", direct),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(torch.set_default_dtype, torch.float32)

    def engines(self):
        """As the application holds them: a cancel leaves the call running behind."""
        made = (PyTorchTTSBackend, QwenCustomVoiceBackend, QwenVoiceDesignBackend, ChatterboxTTSBackend,
                KokoroTTSBackend, LuxTTSBackend, PyTorchSTTBackend, PyTorchQwenLLMBackend)
        return [backends._track_activity(make()) for make in made]

    @staticmethod
    def sizes(engine):
        if isinstance(engine, PyTorchSTTBackend):
            return ["base", "small"]
        if isinstance(engine, (PyTorchTTSBackend, QwenCustomVoiceBackend)):
            return ["0.6B", "1.7B"]
        if isinstance(engine, PyTorchQwenLLMBackend):
            return ["0.6B"]
        return ["1.7B"] if isinstance(engine, QwenVoiceDesignBackend) else ["default"]

    def test_cancels_failures_and_changes_of_engine_never_break_the_next_sound(self):
        seed = random.randrange(10**6)
        dice = random.Random(seed)

        async def play():
            engines = self.engines()
            for trial in range(TRIALS):
                note = f"seed {seed}, trial {trial}"
                for _ in range(dice.randint(1, 3)):
                    engine = dice.choice(engines)
                    self.loads.delay = (dice.uniform(0, 0.01), dice.uniform(0, 0.01))
                    self.loads.fail = dice.random() < 0.25
                    task = asyncio.create_task(engine.load_model(dice.choice(self.sizes(engine))))
                    await asyncio.sleep(dice.uniform(0, 0.02))
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    if dice.random() < 0.3:
                        await asyncio.to_thread(dice.choice(engines).unload_model)
                self.loads.fail, self.loads.delay = False, (0.0, 0.0)
                engine = dice.choice(engines)
                await engine.load_model(self.sizes(engine)[0])
                model = getattr(engine, "model", None) or engine._model
                # as a sound does; a cancelled loading may still be running behind
                self.assertTrue(await run_alone(works, model), note)
                self.assertEqual(self.loads.peak, 1, note)

        asyncio.run(play())
        self.assertGreater(self.loads.total, TRIALS / 3)  # it did load; a slow PC cancels more of them before they start (74 of 150 seen)

    def test_a_failed_loading_leaves_nothing_behind(self):
        for engine in self.engines():
            with self.subTest(type(engine).__name__):
                self.loads.fail = True
                with self.assertRaises(Broken):
                    asyncio.run(engine.load_model(self.sizes(engine)[0]))
                self.assertFalse(engine.is_loaded())
                self.assertEqual(torch.get_default_dtype(), torch.float32)
                self.loads.fail = False
                asyncio.run(engine.load_model(self.sizes(engine)[0]))
                self.assertTrue(engine.is_loaded())

    def test_a_loading_cancelled_while_it_waits_never_starts(self):
        async def play():
            first, second = self.engines()[:2]
            self.loads.delay = (0.3, 0.0)
            running = asyncio.create_task(first.load_model("0.6B"))
            await asyncio.sleep(0.05)
            waiting = asyncio.create_task(second.load_model("0.6B"))
            await asyncio.sleep(0.05)
            waiting.cancel()
            await running
            await asyncio.sleep(0.4)
            return second.is_loaded()

        self.assertFalse(asyncio.run(play()))
        self.assertEqual(self.loads.total, 1)

    def test_the_server_answers_while_an_unloading_waits(self):
        """An unloading asked in the middle of a loading must not hold the event loop."""
        from backend.routes import models as routes

        async def play():
            engine = self.engines()[0]
            self.loads.delay = (3.0, 0.0)  # far above the limit below: a slow PC must not fail
            with mock.patch("backend.services.tts.get_tts_backend", lambda: engine):
                loading = asyncio.create_task(engine.load_model("0.6B"))
                await asyncio.sleep(0.05)
                unloading = asyncio.create_task(routes.unload_model())
                started = time.monotonic()
                await asyncio.sleep(0.02)
                late = time.monotonic() - started
                await asyncio.gather(loading, unloading)
            return late, engine.is_loaded()

        late, loaded = asyncio.run(play())
        self.assertLess(late, 1.5)
        self.assertFalse(loaded)

    def test_a_cancel_stops_the_speech_through_the_way_the_application_calls_it(self):
        steps = []
        talker = torch.nn.Identity()

        class Speaks:
            async def generate(self):
                def work():
                    for _ in range(200):
                        talker(torch.zeros(1))
                        steps.append(1)
                        time.sleep(0.005)
                return await run_stoppable(work, talker)

        async def play():
            task = asyncio.create_task(backends._track_activity(Speaks()).generate())
            await asyncio.sleep(0.1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.sleep(0.05)
            reached = len(steps)
            await asyncio.sleep(0.1)
            return reached

        reached = asyncio.run(play())
        self.assertEqual(len(steps), reached)
        self.assertLess(reached, 100)


if __name__ == "__main__":
    unittest.main()
