"""A download never holds the model lock, and nothing on the event loop waits for it.

The hub is a small slow server on this computer, the models are toys of a few KB: the real ``huggingface_hub`` and
``transformers`` code downloads and loads them.
"""

import asyncio
import contextlib
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import huggingface_hub
import soundfile as sf
from huggingface_hub import constants
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from transformers import BertConfig, BertModel

from backend import backends, config
from backend.backends.pytorch_backend import PyTorchTTSBackend
from backend.database import Base, Generation, GenerationVersion, VoiceProfile
from backend.mcp_server import events  # noqa: F401 (already read in the real server, one second to read)
from backend.services import generation as generation_service, readiness, versions
from backend.tests.test_timbre import RATE, speech, timbre
from backend.utils import audio, hf_offline_patch
from backend.utils.download_state import is_download_in_progress, verified_snapshot_complete
from backend.utils.effects import apply_effects
from backend.utils.model_lock import MODEL_LOCK, run_alone
from backend.utils.problems import CANCELLED
from backend.utils.progress import get_progress_manager
from backend.utils.synthetic import watermark

SLOW = 3.0  # seconds a download takes
SOON = 1.5  # what does not wait for it is done by then
COMMIT = "a" * 40
BIG, SMALL = (backends.get_model_config(name) for name in ("qwen-tts-1.7B", "qwen-tts-0.6B"))


class Hub(ThreadingHTTPServer):
    """What huggingface.co answers for a repository, with ``delay`` before each weight file."""

    def __init__(self, files):
        self.files, self.delay, self.broken, self.sent = files, 0.0, False, []
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Answer(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?")[0]
        if "/api/models/" in path:
            body = json.dumps({"id": "toy", "sha": COMMIT, "siblings": [{"rfilename": f} for f in self.server.files]})
            return self.answer(200, body.encode())
        name = path.split("/resolve/")[-1].split("/", 1)[-1]
        body = self.server.files.get(name)
        if body is None:
            return self.answer(404, b"", {"X-Error-Code": "EntryNotFound"})
        if self.command == "GET":
            if name.endswith(".safetensors"):
                time.sleep(self.server.delay)
                if self.server.broken:
                    return self.answer(404, b"")
            self.server.sent.append(name)
        self.answer(200, body, {"ETag": f'"{name}-{len(body)}"', "X-Repo-Commit": COMMIT})

    def answer(self, status, body, headers=()):
        self.send_response(status)
        for key, value in {"Content-Length": str(len(body)), **dict(headers)}.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)


def toy(path, cache_dir, **_kwargs):
    model = BertModel.from_pretrained(path, cache_dir=cache_dir)
    model.model = mock.Mock(talker=model)
    return model


class Downloads(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            BertModel(BertConfig(vocab_size=8, hidden_size=8, num_hidden_layers=1, num_attention_heads=1,
                                 intermediate_size=8, max_position_embeddings=8)).save_pretrained(folder)
            cls.files = {p.name: p.read_bytes() for p in Path(folder).iterdir()}
        watermark(speech(1), RATE)  # its own network is loaded once, before anything is timed

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.hub = Hub(self.files | {"pytorch_model.bin": b"the same weights, in the old format"})
        self.addCleanup(self.hub.server_close)
        self.addCleanup(self.hub.shutdown)
        address = f"http://127.0.0.1:{self.hub.server_port}"
        for patch in (
            mock.patch.object(constants, "ENDPOINT", address),
            mock.patch.object(huggingface_hub.file_download, "HUGGINGFACE_CO_URL_TEMPLATE",
                              address + "/{repo_id}/resolve/{revision}/{filename}"),
            mock.patch.object(constants, "HF_HUB_CACHE", folder.name),
            mock.patch("qwen_tts.Qwen3TTSModel.from_pretrained", toy),
            mock.patch.object(hf_offline_patch, "_stay_offline", True),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        before = constants.HF_HUB_OFFLINE
        hf_offline_patch._set_flags(True)
        self.addCleanup(hf_offline_patch._set_flags, before)

    def load(self, model, force=False):
        return backends.track_model_download(model, lambda: PyTorchTTSBackend().load_model(model.model_size), force=force)

    @contextlib.asynccontextmanager
    async def downloading(self):
        """The large model is on its way, as after a click on Download."""
        self.hub.delay = SLOW
        task = asyncio.create_task(self.load(BIG, force=True))
        await asyncio.sleep(0.5)
        self.assertFalse(task.done())
        yield task
        await asyncio.gather(task, return_exceptions=True)

    async def test_a_sound_asked_during_a_download_does_not_wait_for_it(self):
        await self.load(SMALL)
        async with self.downloading() as download:
            start = time.monotonic()
            await self.load(SMALL)  # on the disk, not in memory
            await run_alone(watermark, speech(1), RATE)
            self.assertLess(time.monotonic() - start, SOON)
            self.assertFalse(download.done())
        self.assertIsNone(download.exception())
        self.assertTrue(verified_snapshot_complete(BIG.hf_repo_id))

    async def test_an_effect_after_a_cancelled_download_does_not_wait_for_it(self):
        async with self.downloading() as download:
            download.cancel()
            start = time.monotonic()
            await asyncio.to_thread(watermark, speech(1), RATE)
            self.assertLess(time.monotonic() - start, SOON)
        await asyncio.sleep(SLOW)  # what was on its way arrives, and counts
        self.assertFalse(is_download_in_progress(BIG.hf_repo_id))
        self.assertTrue(verified_snapshot_complete(BIG.hf_repo_id))

    async def test_a_download_waiting_for_another_one_says_so(self):
        def shown():
            told = get_progress_manager().get_progress(SMALL.model_name) or {}
            return told.get("filename"), readiness.model_capability("speech", SMALL)["waiting"]

        async with self.downloading():
            second = asyncio.create_task(self.load(SMALL))
            await asyncio.sleep(0.3)
            self.assertEqual(shown(), (backends.WAITING_FOR_DOWNLOAD, True))
            second.cancel()
            await asyncio.gather(second, return_exceptions=True)
            self.assertNotEqual(readiness.model_capability("speech", SMALL)["state"], "downloading")
            second = asyncio.create_task(self.load(SMALL))
        await second
        self.assertEqual(readiness.model_capability("speech", SMALL)["state"], "ready")
        self.assertFalse(shown()[1])

    async def test_two_downloads_of_one_model_fetch_it_once(self):
        self.hub.delay = 0.3
        await asyncio.gather(self.load(BIG), self.load(BIG))
        self.assertEqual(sorted(self.hub.sent), sorted(self.files))  # each file once, and not the second format

    async def test_a_download_cut_short_is_not_installed(self):
        self.hub.broken = True
        with self.assertRaises(OSError):
            await self.load(BIG)
        self.assertTrue(is_download_in_progress(BIG.hf_repo_id))
        self.hub.broken = False
        await self.load(BIG)
        self.assertTrue(verified_snapshot_complete(BIG.hf_repo_id))

    async def test_a_download_stopped_by_the_person_goes_on_later(self):
        big = b"x" * 40_000_000  # several pieces, the hub client receives 10 MB at a time
        self.hub.files["model.safetensors"] = big
        with mock.patch.object(backends.base, "mark_download_verified") as verified:
            with self.assertRaises(backends.base.DownloadStopped):
                await asyncio.to_thread(backends.base.fetch_files, BIG.model_name, (BIG.hf_repo_id,), lambda: True)
            verified.assert_not_called()
        self.assertIsNone(get_progress_manager().get_progress(BIG.model_name))
        await asyncio.to_thread(backends.base.fetch_files, BIG.model_name, (BIG.hf_repo_id,))
        self.assertTrue(verified_snapshot_complete(BIG.hf_repo_id))

    async def test_only_the_download_goes_online(self):
        await self.load(SMALL)
        async with self.downloading():
            def offline():
                with hf_offline_patch.force_offline_if_cached(True):
                    return bool(constants.HF_HUB_OFFLINE)

            self.assertTrue(await asyncio.to_thread(offline))
        self.assertIs(constants.HF_HUB_OFFLINE, True)


class Asked:
    """The model lock, telling when a call finds it taken."""

    def __init__(self):
        self.waiting = threading.Event()

    def __enter__(self):
        if not MODEL_LOCK.acquire(blocking=False):
            self.waiting.set()
            MODEL_LOCK.acquire()

    def __exit__(self, *_error):
        MODEL_LOCK.release()


class Saving(unittest.IsolatedAsyncioTestCase):
    """The end of a sound with an effect, while another model holds the lock."""

    @classmethod
    def setUpClass(cls):
        apply_effects(speech(1), RATE, timbre(pitch=-3))  # its libraries are read before anything is timed

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(config.set_data_dir, config.get_data_dir())
        config.set_data_dir(folder.name)
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.addCleanup(engine.dispose)
        self.session = sessionmaker(bind=engine)
        with self.session() as db:
            db.add(VoiceProfile(id="v", name="Keeper"))
            db.add(Generation(id="g", profile_id="v", text="Hold.", language="en", status="generating"))
            db.commit()

    async def run_sound(self, cancels=0, **options):
        """Make the sound with the lock held at the end; tell if the event loop answered while a call waited for it.

        Without a cancel, the loop itself has the lock released, once a call waits: a loop that waits there cannot, at
        any speed of the PC. The 30 seconds only end a test that fails.
        """
        saving = asyncio.Event()
        taken, answered, lock = threading.Event(), threading.Event(), Asked()
        in_time = False

        def hold():
            nonlocal in_time
            with MODEL_LOCK:
                taken.set()
                in_time = answered.wait(1 if cancels else 30)

        holder = threading.Thread(target=hold)

        async def speak(*_args, **_kwargs):
            holder.start()
            await asyncio.to_thread(taken.wait)
            saving.set()
            return speech(1), RATE

        async def nothing(*_args, **_kwargs):
            return {}

        engine = SimpleNamespace(is_loaded=lambda: True, device="cpu")
        with (
            mock.patch.object(generation_service, "get_db", lambda: iter([self.session()])),
            mock.patch.object(backends, "get_tts_backend_for_engine", lambda _engine: engine),
            mock.patch.object(backends, "load_engine_model", nothing),
            mock.patch.object(generation_service.profiles, "create_voice_prompt_for_profile", nothing),
            mock.patch("backend.utils.chunked_tts.generate_chunked_for_engine", speak),
            mock.patch("backend.utils.model_lock.MODEL_LOCK", lock),
        ):
            sound = asyncio.create_task(generation_service.run_generation(
                generation_id="g", profile_id="v", text="Hold.", language="en", engine="qwen", model_size="0.6B",
                seed=None, **options))
            speaking = asyncio.create_task(saving.wait())
            await asyncio.wait({sound, speaking}, return_when=asyncio.FIRST_COMPLETED)
            speaking.cancel()  # a sound that fails before it speaks shows its error below
            for _ in range(cancels):
                await asyncio.sleep(0.2)
                sound.cancel()
            if not cancels:
                while not lock.waiting.is_set() and not sound.done():
                    await asyncio.sleep(0.01)
                if lock.waiting.is_set():
                    answered.set()
            await sound
            if saving.is_set():
                await asyncio.to_thread(holder.join)
        with self.session() as db:
            sound = db.get(Generation, "g")
            # the takes before a cancelled one are still there to be heard
            lost = cancels and options["mode"] == "generate"
            self.assertEqual((sound.status, sound.error), ("failed", CANCELLED) if lost else ("completed", None))
        return in_time

    async def test_the_server_answers_while_a_new_sound_waits_for_its_effect(self):
        self.assertTrue(await self.run_sound(mode="generate", effects_chain=timbre(pitch=-3)))
        with self.session() as db:
            self.assertEqual(db.query(GenerationVersion).count(), 2)

    async def test_the_server_answers_while_a_new_take_waits_for_its_effect(self):
        file = config.get_generations_dir() / "g.wav"
        sf.write(file, speech(1), RATE)
        with self.session() as db:
            versions.create_version("g", "original", str(file), db, is_default=True)
            versions.set_timbre("g", timbre(pitch=-3), db)
        self.assertTrue(await self.run_sound(mode="regenerate", version_id="new"))
        with self.session() as db:
            self.assertEqual(db.query(GenerationVersion).count(), 4)

    def kept(self):
        with self.session() as db:
            rows = {v.id: (v.label, v.is_default) for v in db.query(GenerationVersion)}
            sound = db.get(Generation, "g")
            return rows, {p.name for p in config.get_generations_dir().iterdir()}, sound.audio_path, sound.duration

    async def test_a_sound_cancelled_while_it_is_saved_leaves_nothing(self):
        before = self.kept()
        for cancels in (1, 2, 3):
            for chain in (None, timbre(pitch=-3)):
                with self.subTest(cancels=cancels, effect=bool(chain)):
                    # without an effect nothing waits for the lock: the file itself is slow to write
                    slow = mock.patch("backend.utils.audio.save_audio", side_effect=self.slowly(audio.save_audio))
                    with contextlib.nullcontext() if chain else slow:
                        await self.run_sound(cancels=cancels, mode="generate", effects_chain=chain)
                    self.assertEqual(self.kept(), before)

    @staticmethod
    def slowly(work):
        def slow(*args):
            work(*args)
            time.sleep(1)
        return slow

    async def test_a_new_take_cancelled_while_it_is_saved_keeps_the_ones_before(self):
        file = config.get_generations_dir() / "g.wav"
        sf.write(file, speech(1), RATE)
        with self.session() as db:
            versions.create_version("g", "original", str(file), db, is_default=True)
            versions.set_timbre("g", timbre(pitch=-3), db)
        before = self.kept()
        for cancels in (1, 2):
            await self.run_sound(cancels=cancels, mode="regenerate", version_id="new")
            self.assertEqual(self.kept(), before)

    async def test_undoing_a_take_leaves_the_file_of_an_effect_not_recorded_yet(self):
        file = config.get_generations_dir() / "g.wav"
        sf.write(file, speech(1), RATE)
        with self.session() as db:
            versions.create_version("g", "original", str(file), db, is_default=True)
            before = versions.undo_point("g", db)
            take, effect = (config.get_generations_dir() / f"g_{name}.wav" for name in ("take", "effect"))
            for made in (take, effect):
                sf.write(made, speech(1), RATE)
            versions.create_version("g", "take-2", str(take), db, is_default=True)
            # a file held open by another program cannot be deleted: the sound before is heard all the same
            with mock.patch.object(Path, "unlink", side_effect=PermissionError), self.assertRaises(PermissionError):
                versions.undo("g", before, db)
            self.assertEqual(db.get(Generation, "g").audio_path, str(file))
            versions.create_version("g", "take-2", str(take), db, is_default=True)
            versions.undo("g", before, db)
        self.assertEqual((take.exists(), effect.exists()), (False, True))

    async def test_a_timbre_chosen_while_a_new_take_is_cancelled_stays(self):
        file = config.get_generations_dir() / "g.wav"
        sf.write(file, speech(1), RATE)
        with self.session() as db, self.session() as other:
            versions.create_version("g", "original", str(file), db, is_default=True)
            before = versions.undo_point("g", db)
            take = config.get_generations_dir() / "g_take.wav"
            sf.write(take, speech(1), RATE)
            versions.create_version("g", "take-2", str(take), db, is_default=True)
            chosen = versions.set_timbre("g", timbre(pitch=-3), other)
            versions.undo("g", before, db)
        rows, files, shown, _ = self.kept()
        self.assertEqual([label for label, _ in rows.values()], ["original", "timbre"])
        self.assertTrue(rows[chosen.id][1])
        self.assertEqual((shown, len(files), take.exists()), (chosen.audio_path, 2, False))


if __name__ == "__main__":
    unittest.main()
