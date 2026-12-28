"""A sound already made never changes: listening writes nothing, another timbre is another version beside it."""

import hashlib
import io
import json
import random
import tempfile
import unittest
import zipfile
from unittest import mock

import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import config
from backend.database import Base, Generation, VoiceProfile, get_db
from backend.routes import effects, game_lines as game_lines_routes, generations, history
from backend.services import game_lines, versions
from backend.tests.test_timbre import RATE, speech, timbre

VOICES = {  # name: the timbre kept with it
    "Keeper": [], "Keeper (calm)": timbre(pitch=-2), "Keeper (angry)": [], "Miller": timbre(speed=1.1),
}
CHAINS = [[], timbre(pitch=-3), timbre(speed=1.25), timbre(brightness=5)]


class Sounds(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(config.set_data_dir, config.get_data_dir())
        config.set_data_dir(folder.name)
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.addCleanup(engine.dispose)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        app = FastAPI()
        for routes in (effects, game_lines_routes, generations, history):
            app.include_router(routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

        lines = []
        for name, chain in VOICES.items():
            self.db.add(VoiceProfile(id=name, name=name, effects_chain=json.dumps(chain) if chain else None))
            self.sound(name, "Hold the gate.")
            voice, _, tone = name.rstrip(")").partition(" (")
            lines.append({"id": f"l{len(lines)}", "character": voice, "text": "Hold the gate.",
                          "tone": tone or "neutral", "version": 1, "chosen": "", "takes": [name]})
        self.db.commit()
        game_lines.save("quest", {"cast": {"Keeper": "Keeper", "Miller": "Miller"}, "lines": lines})

    def sound(self, name, text):
        file = config.get_generations_dir() / f"{name}.wav"
        sf.write(file, speech(1), RATE)
        self.db.add(Generation(id=name, profile_id=name, text=text, language="en", audio_path=str(file), duration=1,
                               status="completed"))
        self.db.commit()
        versions.create_version(name, "original", str(file), self.db, is_default=True)

    def files(self):
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in config.get_generations_dir().glob("*.wav")}

    def exported(self):
        answer = self.client.get("/game/projects/quest/zip")
        self.assertEqual(answer.status_code, 200)
        archive = zipfile.ZipFile(io.BytesIO(answer.content))
        return {n: hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist() if n.endswith(".wav")}

    def test_a_change_of_timbre_keeps_the_version_before(self):
        before = self.files()
        first = self.client.put("/generations/Keeper/timbre", json={"effects_chain": CHAINS[1]}).json()
        second = self.client.put("/generations/Keeper/timbre", json={"effects_chain": CHAINS[2]}).json()
        self.assertEqual(self.files().items() & before.items(), before.items())
        self.assertEqual(len(self.files()), len(before) + 2)
        self.assertNotEqual(first["id"], second["id"])
        # the same timbre again is the version already made, not a third file
        again = self.client.put("/generations/Keeper/timbre", json={"effects_chain": CHAINS[1]}).json()
        self.assertEqual((again["id"], len(self.files())), (first["id"], len(before) + 2))

    def test_sounds_made_in_a_tone_no_longer_offered_stay_in_the_project_and_the_export(self):
        line = next(x for x in self.client.get("/game/projects/quest").json()["lines"] if x["tone"] == "angry")
        self.assertEqual((line["state"], line["problem"], line["chosen"]), ("ok", "", "Keeper (angry)"))
        self.assertIn(f"{line['id']}.wav", self.exported())
        self.assertEqual([v["name"] for v in game_lines.voices(self.db)], ["Keeper", "Miller"])

    def test_no_new_sound_is_made_in_a_tone_no_longer_offered(self):
        with mock.patch.object(generations, "generate_speech") as speak:
            answer = self.client.post("/game/projects/quest/generate", json={
                "mode": "all", "takes": 1, "ids": ["l2"], "engine": "qwen", "model_size": "0.6B"})
        self.assertEqual(answer.json(), {"queued": 0, "skipped": 1})
        speak.assert_not_called()
        # its text changed: the old sound no longer fits, and the line says why it cannot be made again
        game_lines.edit_line("quest", "l2", 1, {"text": "Hold it."})
        line = self.client.get("/game/projects/quest").json()["lines"][2]
        self.assertEqual((line["state"], line["problem"]), ("blocked", "old_tone"))

    def test_a_failed_sound_is_tried_again_with_its_own_timbre(self):
        for own, expected in ((CHAINS[1], CHAINS[1]), ([], []), (None, VOICES["Miller"])):
            sound = self.db.get(Generation, "Miller")
            sound.status, sound.effects_chain = "failed", None if own is None else json.dumps(own)
            self.db.commit()
            with mock.patch.object(generations, "run_generation") as run, \
                    mock.patch.object(generations, "enqueue_generation"):
                self.assertEqual(self.client.post("/generate/Miller/retry").status_code, 200)
            self.assertEqual(run.call_args.kwargs["effects_chain"], expected)

    def test_listening_choosing_and_exporting_at_random_change_no_sound(self):
        seed = random.randrange(10**6)
        dice = random.Random(seed)
        names = list(VOICES)
        files, archive = self.files(), self.exported()
        for step in range(60):
            action, name, chain = dice.choice(["listen", "timbre", "look", "export", "keep"]), dice.choice(names), dice.choice(CHAINS)
            note = f"seed {seed}, step {step}: {action} {name}"
            if action == "listen":
                answer = self.client.post(f"/effects/preview/{name}", json={"effects_chain": chain})
                self.assertEqual(answer.status_code, 200, note)
            elif action == "timbre":
                answer = self.client.put(f"/generations/{name}/timbre", json={"effects_chain": chain})
                self.assertEqual(answer.status_code, 200, note)
                archive = self.exported()  # the person asked for it on this very sound
            elif action == "look":
                self.client.get("/history")
                self.client.get(f"/history/{name}")
            elif action == "keep":
                self.db.get(VoiceProfile, name).effects_chain = json.dumps(chain)
                self.db.commit()
            now = self.files()
            self.assertEqual(now.items() & files.items(), files.items(), note)
            self.assertTrue(action == "timbre" or len(now) == len(files), note)
            self.assertEqual(self.exported(), archive, note)
            files = now


if __name__ == "__main__":
    unittest.main()
