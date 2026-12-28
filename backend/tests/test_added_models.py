"""Added models: what is refused, what is never deleted, and the watermark on every sound. No model is loaded here."""

import asyncio
import http.server
import io
import json
import logging
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import httpx
import numpy as np
import soundfile as sf
from fastapi import HTTPException

from backend import backends, config, engines
from backend.backends import added_backend
from backend.routes import added_models as routes
from backend.services import added_models, profiles
from backend.utils import problems, synthetic, vault
from backend.utils.chunked_tts import generate_chunked
from backend.utils.problems import (
    FOLDER_CHANGED,
    RECORDING,
    SERVER_REFUSED,
    SERVER_SOUND,
    VOICE_GONE,
    Failure,
    code_of,
    explain,
)

QWEN = {"model_type": "qwen3_tts", "tts_model_type": "base", "tokenizer_type": "qwen3_tts_tokenizer_12hz"}
QWEN_FILES = dict.fromkeys([*added_models.QWEN_NEEDS, "model.safetensors", "vocab.json", "merges.txt"], 10)


def recognise(files, settings=QWEN):
    return added_models.recognise(files, lambda name: settings if name == "config.json" else {})


class Tone(engines.VoiceEngine):
    """The smallest engine: no weights, a voice it computes."""

    name, can, voices, licence = "Tone", "voices", ["Low", "High"], "mit"

    def speak(self, text, voice, language, seed, instruct):
        return np.sin(np.arange(24000) * (0.05 if voice == "Low" else 0.1)).astype(np.float32) * 0.3, 24000


class Copier(Tone):
    name, can, voices = "Copier", "copy", []


class Server(http.server.BaseHTTPRequestHandler):
    status, answer, asked = 200, b"", []

    def do_POST(self):
        type(self).key = self.headers["Authorization"]
        type(self).asked.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(self.status)
        if self.status == 307:
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/elsewhere")
        self.end_headers()
        self.wfile.write(self.answer)

    def log_message(self, *_):
        pass


class AddedModels(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(config.set_data_dir, config.get_data_dir())
        self.folder = Path(folder.name)
        config.set_data_dir(folder.name)

    def refused(self, says, work, *args, **kwargs):
        with self.assertRaises(added_models.Refused) as caught:
            work(*args, **kwargs)
        self.assertIn(says, str(caught.exception))

    def test_families(self):
        self.assertEqual(recognise(QWEN_FILES)["can"], "copy")
        own = {**QWEN, "tts_model_type": "custom_voice", "talker_config": {"spk_id": {"alto": 1}}}
        self.assertEqual(recognise(QWEN_FILES, own)["voices"], ["alto"])
        turbo = recognise({**dict.fromkeys(added_models.TURBO_NEEDS, 10), "conds.pt": 10, "run.py": 10})
        self.assertEqual(turbo["engine"], "chatterbox_turbo")
        self.assertFalse({"conds.pt", "run.py"} & turbo["files"].keys())

    def test_refusals(self):
        for name in ("pytorch_model.bin", "model.pt", "model.pth", "model.pkl"):
            self.refused("safetensors only", recognise, {"config.json": 10, name: 10}, {"model_type": "other"})
        self.refused("Voix Studio reads: Qwen3-TTS", recognise, {"config.json": 10, "model.safetensors": 10}, {"model_type": "other"})
        self.refused("never runs code", recognise, QWEN_FILES, {**QWEN, "auto_map": {"AutoModel": "x.Model"}})
        shards = {k: v for k, v in QWEN_FILES.items() if k != "model.safetensors"} | {added_models.INDEX: 10}
        index = {"weight_map": {"a": "../../outside.safetensors"}}
        self.refused("cannot be read", added_models.recognise, shards, lambda n: QWEN if n == "config.json" else index)
        for place in ("author/../other", "https://example.com/author/model", "model"):
            self.refused("Hugging Face", added_models.repo_and_revision, place)
        for place in ("\\\\server\\share", "relative", str(self.folder / "absent")):
            self.refused("not on this PC", added_models.inspect_folder, place)

    def test_other_families(self):
        chatterbox = {"s3gen.safetensors": 10, "ve.safetensors": 10, "conds.pt": 10}
        english = recognise({**chatterbox, "t3_cfg.safetensors": 10, "tokenizer.json": 10})
        self.assertEqual((english["engine"], english["can"]), ("chatterbox_english", "copy"))
        self.assertNotIn("conds.pt", english["files"])
        several = {**chatterbox, "t3_mtl23ls_v2.safetensors": 10, "grapheme_mtl_merged_expanded_v1.json": 10}
        self.assertIn("fr", recognise(several)["languages"])
        self.assertNotIn("zh", recognise(several)["languages"])
        self.refused("safetensors only", recognise, {**{k: v for k, v in several.items() if k != "s3gen.safetensors"}, "s3gen.pt": 1})
        kokoro = {"istftnet": {}, "plbert": {}, "vocab": {}}
        files = {"config.json": 10, "kokoro-v1_0.safetensors": 10, "voices/ff_one.safetensors": 10, "voices/af_two.pt": 10}
        found = recognise(files, kokoro)
        self.assertEqual((found["voices"], found["languages"]), (["ff_one"], ["fr"]))
        self.assertEqual(added_models.voice_language(found, "ff_one"), "fr")
        self.refused("safetensors only", recognise, {"config.json": 10, "kokoro-v1_0.pth": 10, "voices/af_two.pt": 10}, kokoro)
        self.refused("compressed or converted", recognise, files, {**kokoro, "quantization": {}})

    def test_converted_tags_refused_for_kokoro_and_chatterbox(self):
        kokoro = {"istftnet": {}, "plbert": {}, "vocab": {}}
        cases = [
            ("chatterbox_turbo", dict.fromkeys(added_models.TURBO_NEEDS, 10), {}),
            ("chatterbox_english", dict.fromkeys(added_models.CHATTERBOX_NEEDS, 10), {}),
            ("chatterbox", dict.fromkeys(added_models.MULTILINGUAL_NEEDS, 10), {}),
            ("kokoro", {"config.json": 10, "kokoro-v1_0.safetensors": 10, "voices/ff_one.safetensors": 10}, kokoro),
        ]
        for label, files, settings in cases:
            read = lambda name, s=settings: s if name == "config.json" else {}  # noqa: E731
            self.assertEqual(added_models.recognise(files, read)["engine"], label)
            for tag in ("mlx", "gguf"):
                with self.subTest(engine=label, tag=tag):
                    with self.assertRaises(added_models.Refused) as caught:
                        added_models.recognise(files, read, tags=(tag,))
                    self.assertEqual(caught.exception.code, "model-converted")
                    self.assertIn("compressed or converted", str(caught.exception))

    def test_added_chatterbox_and_kokoro_refusals_keep_their_code(self):
        chatterbox = added_backend._chatterbox(
            {"id": "added-copy-cb-000001", "name": "TestCB", "engine": "chatterbox", "languages": ["en", "fr"]}
        )
        with self.assertRaises(ValueError) as caught:
            asyncio.run(chatterbox.generate("Hello.", {}, language="zh"))
        self.assertIsInstance(caught.exception, Failure)
        self.assertEqual(code_of(caught.exception), "WRONG_LANGUAGE")
        self.assertEqual(explain(caught.exception), problems.WRONG_LANGUAGE)

        kokoro = added_backend._kokoro(
            {"id": "added-voices-kk-000001", "name": "TestKK", "engine": "kokoro", "voices": ["ff_one"],
             "files": {"kokoro-v1_0.safetensors": 10}}
        )
        with self.assertRaises(ValueError) as caught:
            asyncio.run(kokoro.generate("Hello.", {"preset_voice_id": "af_missing"}))
        self.assertIsInstance(caught.exception, Failure)
        self.assertEqual(code_of(caught.exception), "VOICE_GONE")
        self.assertEqual(explain(caught.exception), VOICE_GONE)

    def test_kokoro_voice_file_must_have_one_tensor(self):
        import torch

        entry = {
            "id": "added-voices-kk-000001", "name": "TestKK", "engine": "kokoro", "voices": ["ff_one"],
            "files": {"kokoro-v1_0.safetensors": 10, "voices/ff_one.safetensors": 10},
        }
        backend = added_backend._kokoro(entry)
        fake_model = SimpleNamespace(
            load_state_dict=lambda *_, **__: SimpleNamespace(unexpected_keys=[], missing_keys=[]),
        )
        for tensors in ({}, {"a": torch.zeros(1, 1, 256), "b": torch.zeros(1, 1, 256)}):
            with self.subTest(count=len(tensors)):
                def fake_load(path, payload=tensors):
                    return payload if Path(path).name == "ff_one.safetensors" else {}

                with (
                    mock.patch.object(backend, "_get_model_path", return_value=str(self.folder)),
                    mock.patch.dict(sys.modules, kokoro=SimpleNamespace(KModel=lambda **_: fake_model)),  # not installed by `dev`
                    mock.patch("safetensors.torch.load_file", side_effect=fake_load),
                    self.assertRaises(ValueError) as caught,
                ):
                    backend._load_model_sync()
                self.assertEqual(explain(caught.exception), FOLDER_CHANGED)
                self.assertEqual(code_of(caught.exception), "FOLDER_CHANGED")

    def test_what_cannot_come_in_says_why_and_what_to_do(self):
        cases = {
            "LoRA": ({"adapter_config.json": 1, "adapter_model.safetensors": 1}, {}),
            "GGUF": ({"model-q4.gguf": 1}, {}),
            "MLX": ({"weights.npz": 1}, {}),
            "ONNX": ({"config.json": 1, "onnx/model.onnx": 1}, {}),
            "LuxTTS": ({"config.json": 1, "fm_decoder.onnx": 1, "vocoder/vocos.bin": 1, "model.pt": 1}, {}),
            "TADA": ({"config.json": 1, "model.safetensors": 1}, {"architectures": ["TadaForCausalLM"]}),
            "hidden code": ({"config.json": 1, "pytorch_model.bin": 1}, {}),
            "not known": ({"config.json": 1, "model.safetensors": 1}, {"model_type": "other"}),
        }
        for says, (files, settings) in cases.items():
            with self.subTest(says):
                self.refused(says, recognise, files, settings)
                self.refused("voice server", recognise, files, settings)

    def test_hub_never_leaves_hugging_face_and_needs_no_account(self):
        def answer(request):
            if "restricted" in str(request.url):
                return httpx.Response(200, json={"id": "author/restricted", "sha": "a" * 40, "gated": "auto"})
            return httpx.Response(302, headers={"Location": "https://example.com/model"})

        def client():
            return httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=True,
                                event_hooks={"request": [added_models._only_hub]})

        with mock.patch.object(added_models, "_hub_client", client):
            self.refused("another site", added_models.inspect_hub, "author/model")
            self.refused("restricted", added_models.inspect_hub, "author/restricted")

    def test_removing_keeps_the_folder_of_the_person(self):
        own = self.folder / "mine"
        for name in QWEN_FILES:
            (own / name).parent.mkdir(parents=True, exist_ok=True)
            (own / name).write_text(json.dumps(QWEN if name == "config.json" else {}))
        entry = added_models.add(added_models.inspect_folder(str(own)))
        self.assertIn(entry["id"], [c.model_name for c in backends.get_tts_model_configs()])
        self.assertTrue(profiles.can_clone(entry["id"]))
        self.assertEqual(added_models.checked_folder(entry["id"]), str(own.resolve()))
        added_models.remove(entry["id"])
        self.assertTrue((own / "model.safetensors").is_file())
        self.assertIsNotNone(backends.engine_unavailable_reason(entry["id"]))

    def test_removing_deletes_what_the_app_downloaded(self):
        with mock.patch("huggingface_hub.constants.HF_HUB_CACHE", str(self.folder / "cache")):
            entry = added_models.add({**recognise(QWEN_FILES), "source": "hub", "name": "m", "repo": "author/m"})
            folder = Path(entry["folder"])
            folder.mkdir(parents=True)
            (folder / "model.safetensors").write_text("x")
            with mock.patch.object(Path, "rename", side_effect=PermissionError):
                self.refused("in use", added_models.remove, entry["id"])
            self.assertTrue((folder / "model.safetensors").is_file())
            added_models.remove(entry["id"])
            self.assertEqual(list(folder.parent.iterdir()), [])
            self.assertEqual(added_models.entries(), [])

    def server(self, voices="one", copies=False, key=""):
        running = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=running.serve_forever, daemon=True).start()
        self.addCleanup(running.server_close)
        self.addCleanup(running.shutdown)
        Server.status, Server.asked = 200, []
        wav = io.BytesIO()
        sf.write(wav, np.full(24000, 0.1, dtype=np.float32), 24000, format="WAV")
        Server.answer = wav.getvalue()
        found = added_models.inspect_server(f"127.0.0.1:{running.server_port}", "m", voices, copies)
        return backends.get_tts_backend_for_engine(added_models.add(found, key)["id"])

    def test_a_voice_speaks_again_when_its_model_is_added_again(self):
        first = self.server(voices="alto").entry
        voice = SimpleNamespace(id="v", voice_type="preset", preset_engine=first["id"], preset_voice_id="alto",
                                default_engine=first["id"])
        added_models.remove(first["id"])
        with self.assertRaisesRegex(ValueError, "no longer in Models"):
            profiles.validate_profile_engine(voice, first["id"])
        place = {"source": "server", "place": first["address"], "model": "m", "voices": "alto", "name": "Another name"}
        again = asyncio.run(routes.add(routes.Source(**place)))
        self.assertEqual(again.id, first["id"])
        profiles.validate_profile_engine(voice, profiles.own_model(voice)[0])
        speaker = backends.get_tts_backend_for_engine(again.id)
        self.assertTrue(asyncio.run(speaker.generate("Hello.", {"preset_voice_id": "alto"}))[0].size)
        with self.assertRaises(HTTPException) as caught:  # the same server twice would be two models of one name
            asyncio.run(routes.add(routes.Source(**place)))
        self.assertEqual(caught.exception.__cause__.code, "model-already-added")

    def test_server_elsewhere_is_accepted_first(self):
        far = routes.Source(source="server", place="http://192.0.2.1:8000", model="m", voices="one")
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(routes.add(far))
        self.assertIn("not on this PC", caught.exception.detail)
        self.assertEqual(added_models.entries(), [])
        self.assertFalse(added_models.server_address("127.0.0.1:8000")[1])
        for place in ("http://127.0.0.1.example.com", "http://192.168.1.2:8000"):
            self.assertTrue(added_models.server_address(place)[1])

    def test_server_answers_are_limited(self):
        backend, voice = self.server(), {"preset_voice_id": "one"}
        Server.status = 307  # the one that sends the text again
        with self.assertRaisesRegex(ValueError, SERVER_REFUSED):
            asyncio.run(backend.generate("Hello.", voice))
        self.assertEqual([path for path, _ in Server.asked], ["/v1/audio/speech"])
        Server.status = 200
        with mock.patch.object(added_backend, "ANSWER_BYTES", 1000), self.assertRaisesRegex(ValueError, SERVER_SOUND):
            asyncio.run(backend.generate("Hello.", voice))
        Server.answer = b"not a sound"
        with self.assertRaisesRegex(ValueError, SERVER_SOUND):
            asyncio.run(backend.generate("Hello.", voice))

    def test_the_key_is_only_in_the_vault(self):
        secret, kept = "sk-NOT-a-real-key", {}
        with mock.patch.multiple(vault, available=lambda: True, keep=lambda name, *both: kept.update({name: both}), read=kept.get, forget=kept.pop), \
                self.assertLogs(level="DEBUG") as logs:
            logging.getLogger("test").debug("one line, or there is nothing to look in")
            backend = self.server(key=secret)
            engine = backend.entry["id"]
            asyncio.run(backend.generate("Hello.", {"preset_voice_id": "one"}))
            self.assertEqual(Server.key, f"Bearer {secret}")
            Server.status = 401
            with self.assertRaisesRegex(ValueError, "right key") as caught:
                asyncio.run(backend.generate("Hello.", {"preset_voice_id": "one"}))
            shown = routes._shown(added_models.get(engine)).model_dump_json()
            files = "".join(p.read_text(errors="replace") for p in self.folder.rglob("*") if p.is_file())
            for place in (*logs.output, shown, files, repr(caught.exception), json.dumps(Server.asked)):
                self.assertNotIn(secret, place)
            self.assertIn('"has_key":true', shown)
            address = backend.entry["address"]
            self.assertEqual(kept, {engine: (address, secret)})
            # the list changed by another program: the new address gets neither the key nor the text
            Server.status, Server.asked = 200, []
            backend.entry = {**backend.entry, "address": address.replace("127.0.0.1", "localhost")}
            with self.assertRaisesRegex(ValueError, "add it again with its key"):
                asyncio.run(backend.generate("Hello.", {"preset_voice_id": "one"}))
            self.assertEqual(Server.asked, [])
            with mock.patch.object(vault, "read", side_effect=OSError), self.assertRaises(ValueError) as unread:
                asyncio.run(backend.generate("Hello.", {"preset_voice_id": "one"}))
            self.assertEqual(code_of(unread.exception), "KEY_UNREADABLE")
            self.refused("already in your list", added_models.add,
                         added_models.inspect_server(address, "m", "one", False), "another-key")
            self.assertEqual(kept, {engine: (address, secret)})
            added_models.remove(engine)
            self.assertEqual(kept, {})
            with mock.patch("os.replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
                self.server(key=secret)
            self.assertEqual(kept, {})
            for wrong in ("two words", "cl\u00e9", "a\nb"):
                with self.assertRaises(added_models.Refused) as caught:
                    added_models.checked_key(wrong)
                self.assertNotIn(wrong, str(caught.exception))
        with mock.patch.object(vault, "available", lambda: False):
            self.refused("only be kept safely on Windows", added_models.checked_key, secret)

    @unittest.skipUnless(vault.available(), "the vault is the one of Windows")
    def test_windows_keeps_a_key(self):
        name = f"test-{uuid.uuid4().hex}"
        self.addCleanup(vault.forget, name)
        self.assertIsNone(vault.read(name))
        vault.keep(name, "http://a/v1", "sk-NOT-a-real-key")
        self.assertEqual(vault.read(name), ("http://a/v1", "sk-NOT-a-real-key"))
        vault.forget(name)
        self.assertIsNone(vault.read(name))

    def test_the_report_says_what_failed_and_nothing_private(self):
        from backend import codes, diagnose

        data = self.folder / "data"
        self.addCleanup(setattr, diagnose._file, "path", diagnose._file.path)
        diagnose.open_log(data)
        self.enterContext(mock.patch.object(diagnose, "models_on_disk", lambda _folder: []))
        build = lambda: diagnose.build(data, port=9)
        backend, voice = self.server(voices="Secret-voice"), {"preset_voice_id": "Secret-voice"}
        said = {}
        for name, status, answer in (("SERVER_REFUSED", 500, b""), ("SERVER_SOUND", 200, b"<html>")):
            Server.status, Server.answer = status, answer
            try:
                asyncio.run(backend.generate("Typed text.", voice))
            except ValueError:
                logging.getLogger("test").exception("sound not made")
            said[name] = build()
            self.assertIn(f"code: {name}\n", said[name])
        self.assertIn("answer 500, 200 expected", said["SERVER_REFUSED"])
        self.assertIn("6 bytes received", said["SERVER_SOUND"])
        entry = {"id": "x", "engine": "qwen", "source": "folder", "folder": str(self.folder), "files": {"model.safetensors": 3}}
        with mock.patch.object(added_models, "get", return_value=entry), self.assertRaises(ValueError) as caught:
            added_models.checked_folder("x")
        self.assertIn("model.safetensors: 3 bytes expected", caught.exception.detail)
        logging.getLogger("test").error("sound not made", exc_info=caught.exception)
        self.assertIn("model.safetensors: 3 bytes expected", build())
        self.assertEqual(codes.recognise("\n".join(caught.exception.__notes__)), "FOLDER_CHANGED")
        for private in ("Typed text", "Secret-voice", str(self.folder)):
            self.assertNotIn(private, build() + caught.exception.detail)

    def test_a_server_that_does_not_copy_is_refused(self):
        backend = self.server(copies=True)
        recording = self.folder / "recording.wav"
        sf.write(recording, np.full(48000, 0.1), 24000)
        with mock.patch("backend.services.speakers.same_voice", return_value=False), self.assertRaises(ValueError):
            asyncio.run(backend.create_voice_prompt(str(recording), "Hello."))
        with self.assertRaisesRegex(ValueError, "cannot copy a recording"):
            asyncio.run(self.server().create_voice_prompt(str(recording), "Hello."))

    def test_every_sound_is_marked_or_there_is_none(self):
        voices = {"preset_voice_id": "one"}, {"preset_voice_id": "Low"}
        with mock.patch.object(engines, "ENGINES", [Tone]):
            written = backends.get_tts_backend_for_engine(Tone.entry()["id"])
            self.addCleanup(backends.forget_tts_backend, Tone.entry()["id"])
            for backend, voice in zip((self.server(), written), voices):
                with mock.patch.object(synthetic, "watermark", side_effect=lambda audio, _rate: audio * 0) as mark:
                    audio, _ = asyncio.run(generate_chunked(backend, "Hello.", voice))
                mark.assert_called_once()
                self.assertFalse(audio.any())
                with mock.patch.object(synthetic, "watermark", side_effect=RuntimeError("no mark")), \
                        self.assertRaisesRegex(RuntimeError, "no mark"):
                    asyncio.run(generate_chunked(backend, "Hello.", voice))

    def test_an_engine_is_one_class(self):
        with mock.patch.object(engines, "ENGINES", [Tone, Copier]):
            low = added_models.PREFIX + "voices-test-added-models"
            self.assertIn(low, [c.engine for c in backends.get_tts_model_configs()])
            self.assertTrue(added_models.ready(added_models.get(low)))
            tone, copier = (added_backend.make_backend(e.entry()["id"]) for e in (Tone, Copier))
            for prompt in ({"preset_voice_id": "Nobody"}, {}, {"ref_audio": "a.wav", "ref_text": ""}):
                with self.assertRaises(ValueError):
                    asyncio.run(tone.generate("Hello.", prompt))
            with self.assertRaisesRegex(ValueError, RECORDING):
                asyncio.run(copier.generate("Hello.", {"ref_audio": str(self.folder / "absent.wav")}))
            added_models.remove(low)
            self.assertIsNotNone(added_models.get(low))

        class Unsafe(Tone):
            repo, revision, files = "author/model", "a" * 40, {"model.bin": (1, "0" * 64)}

        with self.assertRaisesRegex(ValueError, "safetensors"):
            Unsafe.entry()


if __name__ == "__main__":
    unittest.main()
