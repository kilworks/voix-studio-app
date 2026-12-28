"""One test per defect of the PR review (2026-12-27) that code can show."""

import asyncio
import io
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from fastapi import HTTPException, UploadFile

from backend import config, database
from backend.services import export_import, game_lines

PROJECT_LINE = {"character": "c", "text": "x", "tone": "neutral", "version": 1, "chosen": "", "takes": []}


class ReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        config.set_data_dir(self.root)
        database.init_db()
        self.db = next(database.get_db())
        self.addCleanup(self.db.close)

    def voice_zip(self, samples: dict, extra: dict | None = None) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({"version": "1.0", "profile": {"name": "V", "language": "en"}}))
            z.writestr("samples.json", json.dumps({name: "hello" for name in samples}))
            for name, data in {**samples, **(extra or {})}.items():
                z.writestr(f"samples/{name}", data)
        return out.getvalue()

    def wav(self, seconds=3.0):
        import numpy as np
        import soundfile as sf

        out = io.BytesIO()
        t = np.arange(int(24000 * seconds)) / 24000
        sf.write(out, 0.3 * np.sin(2 * np.pi * 220 * t), 24000, format="WAV")
        return out.getvalue()

    def profiles(self):
        return [p.name for p in self.db.query(database.VoiceProfile)]

    # 6
    def test_importing_a_voice_needs_the_consent_box(self):
        from backend.routes.profiles import import_profile

        data = self.voice_zip({"a.wav": self.wav()})
        with self.assertRaises(HTTPException) as refused:
            asyncio.run(import_profile(UploadFile(io.BytesIO(data), filename="v.voicebox.zip"), consent=False, db=self.db))
        self.assertEqual(refused.exception.status_code, 400)
        self.assertEqual(self.profiles(), [])

    def test_an_exported_voice_comes_back_with_its_model(self):
        made = asyncio.run(export_import.import_profile_from_zip(self.voice_zip({"a.wav": self.wav()}), self.db))
        row = self.db.query(database.VoiceProfile).one()
        row.default_engine, row.recommended_model = "chatterbox_turbo", "chatterbox-turbo"
        self.db.commit()
        data = export_import.export_profile_to_zip(made.id, self.db)
        back = asyncio.run(export_import.import_profile_from_zip(data, self.db))
        self.assertEqual(back.default_engine, "chatterbox_turbo")
        self.assertEqual(back.recommended_model, "chatterbox-turbo")

    # 7
    def test_a_damaged_voice_file_leaves_no_half_voice(self):
        data = self.voice_zip({"a.wav": self.wav(), "b.wav": b"not audio"})
        with self.assertRaises(ValueError):
            asyncio.run(export_import.import_profile_from_zip(data, self.db))
        self.assertEqual(self.profiles(), [])

    # 16
    def test_a_voice_file_that_unpacks_too_big_is_refused(self):
        data = self.voice_zip({"a.wav": b"\0" * (80 * 1024 * 1024)})
        with self.assertRaisesRegex(ValueError, "too big"):
            asyncio.run(export_import.import_profile_from_zip(data, self.db))
        self.assertEqual(self.profiles(), [])

    # 8
    def test_an_impossible_line_fails_alone(self):
        game_lines.save("p", {"cast": {"c": "V"}, "lines": [{**PROJECT_LINE, "id": i} for i in ("a", "b", "c")]})
        made = []

        async def speak(request, db):
            if len(made) == 1:
                made.append(None)
                raise HTTPException(status_code=400, detail="this voice cannot be cloned")
            made.append(request)
            return mock.Mock(id=f"g{len(made)}")

        with mock.patch.object(game_lines, "voices", lambda db: [{"name": "V", "tones": {"neutral": "p1"}}]), mock.patch(
            "backend.routes.generations.generate_speech", speak
        ):
            result = asyncio.run(game_lines.generate(self.db, "p", "all", 1, None, "qwen", "1.7B"))
            states = {line["id"]: (line["state"], line["error"]) for line in game_lines.view(self.db, "p")["lines"]}
        self.assertEqual((result["queued"], result["skipped"]), (2, 1))
        self.assertEqual(states["b"], ("failed", "this voice cannot be cloned"))
        self.assertEqual(len(game_lines.load("p")["lines"][2]["takes"]), 1)

    # 11
    def test_ids_that_differ_only_by_case_are_one_line(self):
        game_lines.create("p")
        game_lines.import_table(self.db, "p", "a.csv", b"id;character;text;tone\nHello;c;one;\n")
        game_lines.import_table(self.db, "p", "b.csv", b"id;character;text;tone\nhello;c;two;\n")
        self.assertEqual([(x["id"], x["text"]) for x in game_lines.load("p")["lines"]], [("Hello", "two")])

    # 12
    def test_two_profiles_never_take_the_same_tone_slot(self):
        for name in ("Garde", "Garde (neutral)"):
            self.db.add(database.VoiceProfile(name=name, language="en"))
        self.db.commit()
        ids = [i for voice in game_lines.voices(self.db) for i in voice["tones"].values()]
        self.assertEqual(len(ids), 2)

    # 13
    def test_edits_made_at_the_same_moment_are_both_kept(self):
        game_lines.save("p", {"cast": {}, "lines": [{**PROJECT_LINE, "id": str(i)} for i in range(40)]})
        errors = []

        def edit(i):
            try:
                game_lines.edit_line("p", str(i), 1, {"text": f"new {i}"})
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=edit, args=(i,)) for i in range(40)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual([x["text"] for x in game_lines.load("p")["lines"]], [f"new {i}" for i in range(40)])

    # 14
    def test_a_project_file_cut_by_a_power_failure_comes_back(self):
        game_lines.save("p", {"cast": {}, "lines": [{**PROJECT_LINE, "id": "a"}]})
        game_lines.edit_line("p", "a", 1, {"text": "second"})
        (self.root / "game_lines" / "p.json").write_bytes(b"\0\0\0")
        self.assertEqual(game_lines.load("p")["lines"][0]["id"], "a")

    # 3
    def test_an_engine_from_another_build_is_not_the_installed_one(self):
        from backend.routes import cuda as route

        target = self.root / "backends" / "cuda"
        target.mkdir(parents=True)
        with mock.patch.object(route, "_accepted_sha256", lambda: "new"):
            (target / "pack.sha256").write_text("old")
            self.assertFalse(route._engine_is_ours(target))
            (target / "pack.sha256").write_text("new")
            self.assertTrue(route._engine_is_ours(target))

    def test_models_are_dropped_only_when_idle(self):
        import time

        from backend.services import idle
        from backend.utils.tasks import get_task_manager

        now = time.monotonic()
        idle.touch()
        self.assertFalse(idle.due(now + 1))
        self.assertTrue(idle.due(now + idle.IDLE_UNLOAD_S + 1))
        get_task_manager().start_generation(task_id="busy", profile_id="p", text="x")
        self.addCleanup(get_task_manager().complete_generation, "busy")
        self.assertFalse(idle.due(now + idle.IDLE_UNLOAD_S + 1))

    # second review, 5
    def test_a_hidden_engine_is_refused_whatever_asks_for_it(self):
        from backend.services import profiles

        voice = mock.Mock(id="v", voice_type="cloned", default_engine="chatterbox", preset_engine=None)
        for engine in ("chatterbox", "luxtts", "tada", "omnivoice"):
            with self.assertRaises(ValueError, msg=engine):
                profiles.validate_profile_engine(voice, engine)
        self.assertEqual(profiles.default_engine_for_profile(voice), "qwen")
        from backend.services import readiness

        with self.assertRaises(HTTPException):
            readiness.require_speech_model_downloaded("chatterbox", None)

    # second review, 15
    def test_long_speech_is_marked_piece_by_piece(self):
        import numpy as np

        from backend.utils import synthetic

        seen = []
        marker = mock.Mock(apply_watermark=lambda audio, sample_rate: seen.append(len(audio)) or audio)
        with mock.patch.object(synthetic, "_watermarker", lambda: marker):
            out = synthetic.watermark(np.arange(150 * 100 + 7, dtype=np.float32), 100)
        self.assertEqual(len(out), 15007)
        self.assertTrue(np.array_equal(out, np.arange(15007, dtype=np.float32)))
        self.assertLessEqual(max(seen), 90 * 100)  # memory follows the piece, not the whole
        self.assertGreaterEqual(min(seen), 30 * 100)  # no crumb too short to carry the mark

    # second review, 16
    def test_an_imported_line_that_unpacks_too_big_is_refused(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({"version": "1.0", "generation": {"id": "g"}, "profile": {"name": "V"}}))
            z.writestr("audio/g.wav", b"\0" * (200 * 1024 * 1024))
        with self.assertRaisesRegex(ValueError, "too big"):
            asyncio.run(export_import.import_generation_from_zip(out.getvalue(), self.db))

    # second review, N2
    def test_any_model_call_counts_as_activity(self):
        from backend import backends
        from backend.services import idle

        async def dictate():
            return "text"

        class Ears:  # a backend that only listens
            transcribe = staticmethod(dictate)

        idle._last = -1e9
        asyncio.run(backends._track_activity(Ears()).transcribe())
        self.assertGreater(idle._last, 0)

    # second review, N5
    def test_a_swap_that_fails_keeps_the_old_engine(self):
        import tarfile

        from backend.routes import cuda as route

        root = self.root / "backends"
        target = root / "cuda"
        target.mkdir(parents=True)
        (target / "old.exe").write_bytes(b"old")
        archive = root / "pack.tar.gz"
        with tarfile.open(archive, "w:gz"):
            pass
        real = Path.rename

        def refuses_the_new_one(path, to):
            if path.name == "cuda.new":
                raise PermissionError("a file is open")
            return real(path, to)

        with mock.patch.object(Path, "rename", refuses_the_new_one), self.assertRaises(PermissionError):
            route._extract(archive, target)
        self.assertEqual((target / "old.exe").read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
