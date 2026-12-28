"""A sound is made with the voice asked for, and with the model advised for that voice. Never another one in silence."""

import asyncio
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from backend import config, database, models
from backend.backends.kokoro_backend import KokoroTTSBackend
from backend.backends.qwen_custom_voice_backend import QwenCustomVoiceBackend
from backend.backends.qwen_voice_design_backend import QwenVoiceDesignBackend
from backend.mcp_server import server
from backend.routes import generations, openai_compat, speak
from backend.services import export_import, game_lines, profiles, readiness
from backend.utils.tasks import get_task_manager

# The same table is read by app/src/lib/voiceModel.test.ts: the screen and the server choose the same model
CASES = json.loads((Path(__file__).parents[2] / "app/src/lib/voiceModelCases.json").read_text(encoding="utf-8"))


class RightVoice(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(config.set_data_dir, config.get_data_dir())
        config.set_data_dir(folder.name)
        database.init_db()
        self.db = next(database.get_db())
        self.addCleanup(self.db.close)
        for name, advised in (("Keeper", None), ("Miller", "qwen-tts-0.6B"), ("Guard", "chatterbox-turbo")):
            self.db.add(database.VoiceProfile(id=name, name=name, recommended_model=advised))
        self.db.commit()

    def asked(self, voice, **options):
        """(engine, size) the server goes for."""
        wanted = mock.Mock(side_effect=HTTPException(409))
        with mock.patch.object(readiness, "require_speech_model_downloaded", wanted), self.assertRaises(HTTPException):
            request = models.GenerationRequest(profile_id=voice, text="Hold.", require_downloaded=True, **options)
            asyncio.run(generations.generate_speech(request, self.db))
        return wanted.call_args.args

    def test_the_model_advised_for_the_voice_is_used_unless_another_is_asked(self):
        self.assertEqual(self.asked("Keeper"), ("qwen", "1.7B"))
        self.assertEqual(self.asked("Miller"), ("qwen", "0.6B"))
        self.assertEqual(self.asked("Miller", model_size=None), ("qwen", "0.6B"))
        self.assertEqual(self.asked("Miller", model_size="1.7B"), ("qwen", "1.7B"))
        self.assertEqual(self.asked("Guard"), ("chatterbox_turbo", None))
        self.assertEqual(self.asked("Guard", engine="qwen"), ("qwen", "1.7B"))

    def each_case(self):
        for number, case in enumerate(CASES):
            preset = case.get("preset")
            voice = database.VoiceProfile(
                id=f"c{number}", name=f"Voice {number}", recommended_model=case["advised"], default_engine=case["stored"],
                voice_type="preset" if preset else "cloned", preset_engine=preset, preset_voice_id=preset and "af_heart")
            self.db.add(voice)
            self.db.commit()
            with self.subTest(advised=case["advised"], stored=case["stored"], preset=preset):
                yield voice, case, (case["engine"], case["model_size"])

    def queued(self, make):
        """(engine, size) given to the engine by the sound that ``make`` asks for."""
        run = mock.Mock()
        with mock.patch.object(generations, "run_generation", run), mock.patch.object(generations, "enqueue_generation"):
            asyncio.run(make())
        get_task_manager().complete_generation(run.call_args.kwargs["generation_id"])
        return run.call_args.kwargs["engine"], run.call_args.kwargs["model_size"]

    def test_the_screen_is_told_the_model_of_the_voice(self):
        for voice, case, _ in self.each_case():
            shown = asyncio.run(profiles.get_profile(voice.id, self.db)).model_dump()
            self.assertEqual((shown["own_engine"], shown["own_model_size"]), (case["own_engine"], case["own_model_size"]))

    def test_generate_follows_the_table(self):
        for voice, _, expected in self.each_case():
            request = models.GenerationRequest(profile_id=voice.id, text="Hold.")
            self.assertEqual(self.queued(lambda: generations.generate_speech(request, self.db)), expected)

    def test_speak_follows_the_table(self):
        for voice, _, expected in self.each_case():
            request = models.SpeakRequest(text="Hold.", profile=voice.name)
            call = lambda: speak.speak(request, SimpleNamespace(headers={}), self.db)  # noqa: E731
            self.assertEqual(self.queued(call), expected)

    def test_mcp_follows_the_table(self):
        async def ask(name):
            await server.build_mcp_server().call_tool("voicebox_speak", {"text": "Hold.", "profile": name})

        for voice, _, expected in self.each_case():
            self.assertEqual(self.queued(lambda: ask(voice.name)), expected)

    def test_the_openai_route_follows_the_table(self):
        for voice, _, expected in self.each_case():
            self.assertEqual(openai_compat.resolve_model("tts-1", voice), expected)

    def test_a_game_line_follows_the_table(self):
        for voice, case, expected in self.each_case():
            if not case.get("preset"):  # a line is spoken by recorded voices only
                asked = game_lines._model_for(self.db, voice.id, "qwen", None, {})
                self.assertEqual((asked["engine"], (asked["model_size"] or "1.7B") if asked["engine"] == "qwen" else None), expected)

    def test_a_game_line_takes_what_the_screen_sends(self):
        self.db.add(database.VoiceProfile(id="big", name="Big", recommended_model="qwen-tts-1.7B"))
        self.db.commit()
        sent = {"big": {"engine": "qwen", "model_size": "0.6B"}}
        self.assertEqual(game_lines._model_for(self.db, "big", "qwen", None, sent), sent["big"])
        # asked for the whole project, without a word on this voice
        self.assertEqual(game_lines._model_for(self.db, "big", "qwen", "0.6B", {})["model_size"], "0.6B")
        self.assertEqual(game_lines._model_for(self.db, "big", "qwen", None, {})["model_size"], "1.7B")

    def test_a_refused_game_line_is_in_the_log_without_the_voice(self):
        refusal = generations.HTTPException(status_code=400, detail="Miller cannot speak")
        line = {"id": "l1", "character": "A", "text": "Hold.", "tone": "neutral"}
        with (
            mock.patch.object(game_lines, "view", return_value={"lines": [{"id": "l1", "state": "todo"}]}),
            mock.patch.object(game_lines, "load", return_value={"lines": [line], "cast": {"A": "V"}}),
            mock.patch.object(game_lines, "voices", return_value=[{"name": "V", "tones": {"neutral": "p"}}]),
            mock.patch.object(game_lines, "_update_line"),
            mock.patch("backend.routes.generations.generate_speech", side_effect=refusal),
            self.assertLogs(game_lines.logger, "ERROR") as log,
        ):
            sent = {"p": {"engine": "qwen", "model_size": "0.6B"}}
            asyncio.run(game_lines.generate(None, "x", "all", 1, None, "qwen", None, sent))
        self.assertIn("status 400 (engine qwen, size 0.6B)", log.output[0])
        self.assertNotIn("Miller", log.output[0])

    def test_a_choice_in_the_request_wins_over_the_voice(self):
        for voice, case, _ in self.each_case():
            if case.get("preset"):
                continue
            request = models.GenerationRequest(profile_id=voice.id, text="Hold.", engine="qwen", model_size="1.7B")
            self.assertEqual(self.queued(lambda: generations.generate_speech(request, self.db)), ("qwen", "1.7B"))
            request = models.GenerationRequest(profile_id=voice.id, text="Hold.", engine="chatterbox_turbo")
            self.assertEqual(self.queued(lambda: generations.generate_speech(request, self.db)), ("chatterbox_turbo", None))

    def test_an_imported_sound_is_not_given_to_another_voice(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("manifest.json", json.dumps({"version": "1.0", "generation": {"id": "g", "text": "Hold.", "language": "en", "duration": 1},
                                                    "profile": {"name": "Somebody else"}}))
            z.writestr("audio/g.wav", b"")
        with self.assertRaisesRegex(ValueError, "Somebody else"):
            asyncio.run(export_import.import_generation_from_zip(out.getvalue(), self.db))
        self.assertEqual(self.db.query(database.Generation).count(), 0)

    def test_an_engine_with_its_own_voices_does_not_replace_a_recorded_one(self):
        for backend in (KokoroTTSBackend(), QwenCustomVoiceBackend(), QwenVoiceDesignBackend()):
            loaded = mock.AsyncMock()
            backend.load_model = backend.load_model_async = loaded
            with self.subTest(type(backend).__name__):
                with self.assertRaises(ValueError):
                    asyncio.run(backend.create_voice_prompt("recording.wav", "Hold."))
                with self.assertRaises(ValueError):
                    asyncio.run(backend.generate("Hold.", {}))


if __name__ == "__main__":
    unittest.main()
