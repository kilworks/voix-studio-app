"""The voices delivered with the application: loaded once, never over the person's own, never back once deleted."""

import asyncio
import importlib.util
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import config, diagnose
from backend.database import Base, ProfileSample, VoiceProfile, get_db
from backend.database.migrations import run_migrations
from backend.routes import profiles as profiles_routes, starter_voices as routes
from backend.services import export_import, profiles, setup, starter_voices
from backend.tests.test_timbre import speech

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("starter_voices_tool", ROOT / "scripts/starter_voices.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

PARAMS = (1, 2, 24000, 0, "NONE", "not compressed")
NAMES = ("Guard", "Guard (calm)", "Miller")


def run(coroutine):
    return asyncio.run(coroutine)


class StarterVoices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(config.set_data_dir, config.get_data_dir())
        config.set_data_dir(Path(folder.name) / "data")
        self.voices = Path(folder.name) / "voices"
        self.voices.mkdir()
        self.sound = (np.clip(speech(4), -1, 1) * 32000).astype("<i2").tobytes()
        for name in NAMES:
            self.deliver(name)
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.addCleanup(engine.dispose)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        app = FastAPI()
        app.include_router(profiles_routes.router)
        app.include_router(routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def deliver(self, name):
        data = tool.voice_bytes(name, "en", "qwen-tts-0.6B", f"I am {name} and this is my text.", PARAMS, self.sound)
        (self.voices / f"{name}.voicebox.zip").write_bytes(data)

    def start(self):
        """What a start of the application does. Gives the state shown on screen."""
        run(starter_voices.load(self.voices, self.db))
        return self.client.get("/starter-voices").json()["state"]

    def names(self, included=None):
        return sorted(p["name"] for p in self.client.get("/profiles").json() if included in (None, p["included"]))

    def delete(self, name):
        run(profiles.delete_profile(self.db.query(VoiceProfile).filter_by(name=name).one().id, self.db))

    def by_hand(self, file, name=None):
        """The voice as 0.7.3 imported it: nothing says that it came from us."""
        voice = run(export_import.import_profile_from_zip((self.voices / f"{file}.voicebox.zip").read_bytes(), self.db))
        if name:
            self.db.query(VoiceProfile).filter_by(id=voice.id).one().name = name
            self.db.commit()

    def test_first_opening(self):
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.names(included=True), sorted(NAMES))
        self.assertEqual({p["sample_count"] for p in self.client.get("/profiles").json()}, {1})

    def test_a_restart_adds_nothing(self):
        self.start()
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.names(), sorted(NAMES))

    def test_a_deleted_voice_or_tone_never_comes_back(self):
        self.start()
        self.delete("Guard (calm)")
        self.delete("Miller")
        self.start()
        self.assertEqual(self.names(), ["Guard"])
        self.delete("Guard")
        self.start()
        self.assertEqual(self.names(), [])

    def test_an_update_brings_only_the_new_voices(self):
        self.start()
        self.delete("Miller")
        self.deliver("Zed")
        self.start()
        self.assertEqual(self.names(), ["Guard", "Guard (calm)", "Zed"])

    def test_update_from_073_with_the_same_voices(self):
        self.by_hand("Guard")
        self.by_hand("Guard (calm)")
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.names(), sorted(NAMES))
        self.assertEqual(self.names(included=True), ["Miller"])

    def test_the_same_voice_under_an_older_name_is_not_doubled(self):
        self.by_hand("Guard", name="Guard A")
        self.start()
        self.assertEqual(self.names(), ["Guard A", "Miller"])

    def test_a_voice_of_the_person_with_the_same_name_is_left_alone(self):
        self.db.add(VoiceProfile(id="mine", name="guard", description="my own voice"))
        self.db.commit()
        self.start()
        self.assertEqual(self.names(), ["Miller", "guard"])
        self.assertEqual(self.db.get(VoiceProfile, "mine").description, "my own voice")
        self.delete("guard")
        self.start()
        self.assertEqual(self.names(), ["Miller"])

    def test_the_screen_waits_from_the_very_first_answer(self):
        with mock.patch.object(starter_voices, "state", "none"), \
                mock.patch.dict("os.environ", VOIX_STUDIO_STARTER_VOICES=str(self.voices)), \
                mock.patch.object(starter_voices, "create_background_task", lambda task: task.close()):
            starter_voices.start()
            self.assertEqual(self.client.get("/starter-voices").json(), {"state": "loading"})

    def test_the_task_of_a_start_ends_whatever_happens(self):
        for database, expected in ((lambda: iter([self.db]), "ready"), (lambda: 1 / 0, "failed")):
            with mock.patch.object(starter_voices, "get_db", database):
                run(starter_voices._load_with_own_session(self.voices))
            self.assertEqual(starter_voices.state, expected)

    def test_no_folder(self):
        for absent in (None, self.voices / "absent"):
            run(starter_voices.load(absent, self.db))
            self.assertEqual(self.client.get("/starter-voices").json(), {"state": "none"})
        self.assertEqual(self.names(), [])

    def test_a_damaged_file_is_said_and_tried_again(self):
        file = self.voices / "Guard (calm).voicebox.zip"
        good = file.read_bytes()
        file.write_bytes(good[: len(good) // 2])
        self.assertEqual(self.start(), "failed")
        self.assertEqual(self.names(), ["Miller"])
        file.write_bytes(good)
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.names(), sorted(NAMES))

    def test_a_voice_made_by_the_person_during_the_loading_stays(self):
        real = export_import.import_profile_from_zip

        async def meanwhile(data, db, **kwargs):
            made = await real(data, db, **kwargs)
            if made.name == "Guard":
                db.add(VoiceProfile(id="mine", name="Guard (calm)"))  # no recording yet
                db.commit()
            return made

        with mock.patch.object(export_import, "import_profile_from_zip", meanwhile):
            self.assertEqual(self.start(), "ready")
        self.assertIsNotNone(self.db.get(VoiceProfile, "mine"))
        self.assertEqual(self.names(), sorted(NAMES))
        self.assertEqual(self.names(included=True), ["Guard", "Miller"])

    def damage_the_sound(self, name):
        """The archive opens and its texts are read: only the recording is broken."""
        file = self.voices / f"{name}.voicebox.zip"
        with zipfile.ZipFile(file) as archive:
            parts = {n: archive.read(n) for n in archive.namelist()}
        with zipfile.ZipFile(file, "w") as archive:
            for part, data in parts.items():
                archive.writestr(part, b"broken" if part.endswith(".wav") else data)

    def test_a_deleted_voice_stays_deleted_when_one_of_its_tones_is_damaged(self):
        good = (self.voices / "Guard (calm).voicebox.zip").read_bytes()
        self.damage_the_sound("Guard (calm)")
        self.assertEqual(self.start(), "failed")
        self.assertEqual(self.names(), ["Guard", "Miller"])
        self.delete("Guard")
        self.start()
        self.assertEqual(self.names(), ["Miller"])
        (self.voices / "Guard (calm).voicebox.zip").write_bytes(good)
        self.start()
        self.assertEqual(self.names(), ["Miller"])

    def test_a_failure_says_what_and_where_and_the_report_names_no_voice(self):
        self.damage_the_sound("Guard (calm)")
        self.addCleanup(setattr, diagnose._file, "path", diagnose._file.path)
        diagnose.open_log(config.get_data_dir())
        with self.assertLogs(starter_voices.logger, "ERROR") as journal:
            starter_voices.logger.addHandler(diagnose._file)  # assertLogs stops what goes to the root
            self.addCleanup(starter_voices.logger.removeHandler, diagnose._file)
            self.start()
        self.assertIn("included-voice-not-loaded: step add, file 2 Guard (calm).voicebox.zip", journal.output[0])
        self.assertIn("Traceback", journal.output[0])
        with mock.patch.object(diagnose, "models_on_disk", lambda _folder: []):
            said = diagnose.build(config.get_data_dir(), port=9)
        self.assertIn("code: included-voice-not-loaded\n", said)
        self.assertIn("included-voice-not-loaded: step add, file 2", said)
        self.assertIn("starter_voices.py", said)
        self.assertNotIn("Guard", said)

    def test_a_full_disk_leaves_no_half_voice(self):
        real, calls = profiles.save_audio, []

        def full(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise OSError(28, "No space left on device")
            return real(*args, **kwargs)

        with mock.patch.object(profiles, "save_audio", full):
            self.assertEqual(self.start(), "failed")
        self.assertEqual(self.names(), ["Guard", "Miller"])
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.names(included=True), sorted(NAMES))
        self.assertEqual(self.db.query(ProfileSample).count(), 3)

    def test_stopped_in_the_middle_of_a_voice(self):
        self.db.add(VoiceProfile(id="half", name="Guard", included=True))  # no recording: the program was closed
        self.db.commit()
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.names(included=True), sorted(NAMES))
        self.assertEqual(self.db.query(ProfileSample).count(), 3)

    def test_the_first_run_screen_still_opens(self):
        self.start()
        self.assertIsNone(setup.get_state(self.db).completed_at)

    def test_a_person_who_already_had_voices_does_not_see_the_first_run_screen(self):
        self.by_hand("Miller")
        self.start()
        self.assertEqual(setup.get_state(self.db).outcome, "existing_install")

    def test_the_database_of_073(self):
        self.by_hand("Guard")
        engine = self.db.get_bind()
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE profiles DROP COLUMN included"))
            connection.execute(text("DROP TABLE starter_voices"))
        self.db.expire_all()
        run_migrations(engine)
        Base.metadata.create_all(engine)
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.names(), ["Guard", "Miller"])
        self.assertEqual(self.names(included=True), ["Miller"])

    def test_an_exported_voice_comes_back_as_an_ordinary_one(self):
        self.start()
        voice = self.db.query(VoiceProfile).filter_by(name="Miller").one()
        data = export_import.export_profile_to_zip(voice.id, self.db)
        self.assertFalse(run(export_import.import_profile_from_zip(data, self.db)).included)


class Tool(unittest.TestCase):
    """scripts/starter_voices.py, on invented voices."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dirty, self.clean = self.root / "dirty", self.root / "clean"
        self.dirty.mkdir()
        voice = tool.voice_bytes("Guard A (calm)", "en", "qwen-tts-0.6B", "Hold the gate.", PARAMS, b"\1\0" * 2400)
        with tool.zipfile.ZipFile(tool.io.BytesIO(voice)) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(parts["manifest.json"])
        manifest["profile"]["description"] = manifest["note"] = "SECRET"
        parts["manifest.json"] = json.dumps(manifest)
        note = b"LIST" + (10).to_bytes(4, "little") + b"INFOSECRET"
        sound = parts["samples/reference.wav"]
        parts["samples/reference.wav"] = sound[:36] + note + sound[36:]
        parts["SECRET.txt"] = "SECRET"
        with tool.zipfile.ZipFile(self.dirty / "x.voicebox.zip", "w") as archive:
            for name, data in parts.items():
                archive.writestr(name, data)

    def test_only_the_voice_remains(self):
        tool.clean(self.dirty, self.clean, [("Guard A", "Guard")])
        [file] = self.clean.iterdir()
        self.assertEqual(file.name, "Guard (calm).voicebox.zip")
        with tool.zipfile.ZipFile(file) as archive:
            self.assertEqual(archive.namelist(), tool.MEMBERS)
            self.assertNotIn(b"SECRET", b"".join(map(archive.read, archive.namelist())))
            self.assertEqual(tool.chunks(archive.read(tool.MEMBERS[2])), [b"fmt ", b"data"])
        self.assertEqual(list(tool.check(self.clean)), [file.name])

    def test_a_folder_not_cleaned_is_refused(self):
        with self.assertRaises(SystemExit):
            tool.check(self.dirty)
        tool.clean(self.dirty, self.clean, [])
        (self.clean / "notes.txt").touch()
        with self.assertRaises(SystemExit):
            tool.check(self.clean)

    def test_a_finished_installer_holds_these_voices_and_no_other(self):
        tool.clean(self.dirty, self.clean, [])
        wanted = tool.check(self.clean)
        prints = tool.fingerprints(wanted)
        unpacked = self.root / "unpacked"
        shutil.copytree(self.clean, unpacked / tool.FOLDER)
        self.assertEqual(tool.compare(unpacked, prints), [])
        extra = unpacked / "elsewhere" / "Other.voicebox.zip"
        extra.parent.mkdir()
        extra.touch()
        self.assertEqual(len(tool.compare(unpacked, prints)), 1)
        extra.unlink()
        [file] = (unpacked / tool.FOLDER).iterdir()
        file.write_bytes(b"other")
        self.assertEqual(len(tool.compare(unpacked, prints)), 1)
        file.unlink()
        self.assertEqual(len(tool.compare(unpacked, prints)), 1)


if __name__ == "__main__":
    unittest.main()
