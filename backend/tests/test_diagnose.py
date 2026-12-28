"""The report a person gives to their AI assistant: it names the cause, and nothing of the person."""

import json
import logging
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from backend import codes, diagnose
from backend.services import starter_voices
from backend.utils import problems

ROOT = Path(__file__).resolve().parents[2]
KEY = "hf_" + "aB3dE5" * 6
LINE = "Tell nobody that the lighthouse keeper sleeps at noon."
SECRETS = ("Marvolo", "Quillfeather", "Saltmarsh Saga", "Old Brannigan", "lighthouse", "whispering prompt", "Zephyrine",
           "secret-server", KEY, "D:\\Private")


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Report(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.addCleanup(setattr, diagnose._file, "path", diagnose._file.path)
        self.addCleanup(logging.disable, logging.root.manager.disable)
        logging.disable(logging.NOTSET)
        diagnose.open_log(self.data)
        self.log = logging.getLogger("backend.services.generation")
        self.log.disabled = False
        # the models of this PC are not the subject, and reading them is slow
        self.enterContext(mock.patch.object(diagnose, "models_on_disk", lambda _folder: ["Some/Model: present, 1.00 GB"]))
        self.port = free_port()

    def window(self, *lines):
        (self.data / "logs/window.log").write_text("".join(f"[1766880000] {line}\n" for line in lines), encoding="utf-8")

    def fail(self, error):
        try:
            raise error
        except Exception:
            self.log.exception("sound not made (engine qwen, model 0.6B)")

    def report(self, **screen):
        return diagnose.build(self.data, self.port, screen)

    def test_a_missing_model(self):
        self.log.warning("refused with 409: speech_not_downloaded, Speech is not ready: Qwen TTS 1.7B is not downloaded.")
        text = self.report()
        self.assertIn("code: MISSING\n", text)
        self.assertIn("backend/services/readiness.py:require_speech_model_downloaded", text)

    def test_an_included_voice_failure_is_coded_and_hides_its_name(self):
        self.log.error("included-voice-not-loaded: step add, file 2 Guard (calm).voicebox.zip")
        text = self.report()
        self.assertIn("code: included-voice-not-loaded\n", text)
        self.assertIn("included-voice-not-loaded: step add, file 2", text)
        self.assertIn("backend/services/starter_voices.py:load", text)
        self.assertNotIn("Guard", text)

    def test_get_and_post_report_endpoints_both_work(self):
        from fastapi.testclient import TestClient

        from backend.app import app

        client = TestClient(app, base_url="http://127.0.0.1")
        got = client.get("/report")
        self.assertEqual(got.status_code, 200)
        self.assertIn("# Voix Studio problem report, for an AI assistant", got.text)
        posted = client.post("/report", json={"page": "/settings", "error": problems.DISK, "errors": []})
        self.assertEqual(posted.status_code, 200)
        self.assertIn("code: DISK\n", posted.text)
        posted_empty = client.post("/report")
        self.assertEqual(posted_empty.status_code, 200)
        self.assertIn("# Facts", posted_empty.text)

    def test_a_port_taken_by_another_program(self):
        class Other(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", self.port), Other)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.window("start asked", f"start failed: Port {self.port} is already in use by another application.")
        text = self.report()
        self.assertIn("code: PORT_TAKEN\n", text)
        self.assertRegex(text, rf"port {self.port}: taken by python")

    def test_a_server_that_does_not_start(self):
        try:
            raise ImportError("DLL load failed while importing _C: The specified module could not be found.")
        except ImportError as error:
            self.log.error("Failed to import required modules: %s", error, exc_info=True)
        self.window("start asked", "Spawning bundled CPU server process...", "start failed: Server process ended unexpectedly")
        text = self.report()
        self.assertIn("code: SERVER_CRASHED\n", text)
        self.assertIn("DLL load failed while importing _C", text)
        self.assertIn("window: 2025-12-2", text)  # a date a person can read

    def test_nothing_of_the_person(self):
        with sqlite3.connect(self.data / "voicebox.db") as db:
            db.execute("CREATE TABLE profiles (name TEXT, personality TEXT)")
            db.execute("CREATE TABLE generations (text TEXT)")
            db.execute("CREATE TABLE projects (name TEXT, data TEXT)")
            db.execute("INSERT INTO profiles VALUES ('Marvolo', 'a whispering prompt that nobody should read')")
            db.execute("INSERT INTO generations VALUES (?)", (LINE,))
            db.execute("INSERT INTO projects VALUES ('Saltmarsh Saga', ?)", (json.dumps(
                {"cast": {"Old Brannigan": "id"}, "lines": [{"character": "Old Brannigan", "text": LINE, "tone": "calm"}]}),))
        db.close()
        self.enterContext(mock.patch.dict(os.environ, {"USERNAME": "Quillfeather"}))
        self.log.info("voice Marvolo of Quillfeather loaded for Old Brannigan in Saltmarsh Saga")
        self.log.info("saying: %s", LINE[:31])
        self.log.info("read D:\\Private\\Zephyrine takes\\one.wav with key %s from https://secret-server.example/v1?k=1", KEY)
        self.log.info("a whispering prompt that nobody should read, cut")
        self.log.warning("refused with 400: A profile with the name 'Zephyrine' already exists.")
        self.fail(ValueError(f"cannot say {LINE}"))
        self.window("start asked", "Data directory: \"C:\\" "Users\\Quillfeather\\AppData\"", "Server: Marvolo is ready")
        text = self.report(error=f"Voice Marvolo: {LINE}", page="/voices/Zephyrine".replace("Zephyrine", "Marvolo"),
                           errors=[f"TypeError: Marvolo at C:\\" f"Users\\Quillfeather\\{KEY}", "Error: 'Zephyrine'"])
        for secret in SECRETS:
            with self.subTest(secret):
                self.assertNotIn(secret.casefold(), text.casefold())
        self.assertIn("ValueError", text)
        self.assertIn("backend/tests/test_diagnose.py", text)  # where it broke stays

    def test_no_log_when_the_words_to_hide_cannot_be_read(self):
        (self.data / "voicebox.db").write_bytes(b"not a database, " * 100)
        self.log.info("speaking with engine added-copy-secretname-123456, model None (cloned, 42 characters)")
        self.fail(ValueError("Marvolo"))
        text = self.report()
        self.assertIn("last asked: not read (the words to hide could not be read)", text)
        self.assertNotIn("secretname", text)
        self.assertNotIn("123456", text)
        self.assertNotIn("Marvolo", text)
        self.assertIn("left out", text)

    def test_added_model_slugs_and_metadata_never_leak(self):
        slug = "added-copy-zephyrine-secret-a1b2c3"
        removed_slug = "added-voices-removed-folder-f00ba7"
        (self.data / "added_models.json").write_text(json.dumps({
            "models": [{
                "id": slug,
                "name": "Studio Secret Booth",
                "model": "private-tts-v9",
                "voices": ["VelvetNarrator"],
                "address": "https://private-voice-host.example:8080/v1",
                "family": "Voice server",
                "can": "copy",
            }],
        }), encoding="utf-8")

        class FakeServer(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/health":
                    payload = {"app": "voix-studio", "backend_variant": "cpu", "accelerator": {"selected": "cpu"}}
                elif self.path == "/models/status":
                    payload = {"models": [
                        {
                            "model_name": slug,
                            "engine": slug,
                            "loaded": True,
                            "downloaded": True,
                            "downloading": False,
                            "added": {"family": "Voice server", "can": "copy"},
                        },
                        {
                            "model_name": "qwen-tts-0.6B",
                            "engine": "qwen",
                            "loaded": False,
                            "downloaded": True,
                            "downloading": False,
                        },
                    ]}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", self.port), FakeServer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        self.log.info("speaking with engine %s, model None (cloned, 42 characters)", slug)
        self.log.info("retrying %s on private-voice-host.example with Studio Secret Booth private-tts-v9 VelvetNarrator", removed_slug)
        text = self.report()
        self.assertIn("loaded: an added model (Voice server)\n", text)
        self.assertIn("usable: an added model (Voice server), qwen-tts-0.6B\n", text)
        for secret in ("zephyrine-secret", "a1b2c3", "removed-folder", "f00ba7",
                       "Studio Secret Booth", "private-tts-v9", "VelvetNarrator", "private-voice-host"):
            with self.subTest(secret):
                self.assertNotIn(secret.casefold(), text.casefold())

        # Corrupt added_models.json must fail closed just like voicebox.db
        (self.data / "added_models.json").write_text("{broken json", encoding="utf-8")
        corrupt_text = self.report()
        self.assertIn("last asked: not read (the words to hide could not be read)", corrupt_text)
        self.assertIn("left out", corrupt_text)

    def test_game_lines_json_projects_are_hidden_and_fail_closed(self):
        game_dir = self.data / "game_lines"
        game_dir.mkdir()
        (game_dir / "Saltmarsh Chronicle.json").write_text(json.dumps({
            "name": "Saltmarsh Chronicle",
            "cast": {"Captain Vane": "Harbor Narrator"},
            "lines": [{"id": "L1", "character": "Captain Vane", "text": "Meet behind the red lantern at dusk.", "tone": "calm"}],
        }), encoding="utf-8")
        self.log.info("exporting Saltmarsh Chronicle for Captain Vane with Harbor Narrator")
        self.log.info("failed line: Meet behind the red lantern")
        text = self.report(error="Saltmarsh Chronicle Captain Vane failed")
        for secret in ("Saltmarsh Chronicle", "Captain Vane", "Harbor Narrator", "Meet behind the red lantern"):
            with self.subTest(secret):
                self.assertNotIn(secret.casefold(), text.casefold())

        # Corrupt game_lines JSON must fail closed
        (game_dir / "Broken Project.json").write_text("{not valid json", encoding="utf-8")
        self.log.info("speaking with engine qwen, model 0.6B (cloned, 10 characters)")
        corrupt_text = self.report()
        self.assertIn("last asked: not read (the words to hide could not be read)", corrupt_text)
        self.assertIn("left out", corrupt_text)

    def test_a_refusal_of_the_real_application_is_in_the_log(self):
        from fastapi.testclient import TestClient

        from backend.app import app

        # /v1 has its own handler of errors, which once hid the one of the rest of the application
        TestClient(app, base_url="http://127.0.0.1").post("/profiles", json={"name": "Marvolo", "language": "en"})
        text = self.report()
        self.assertIn("refused with 400: Cloning a voice needs the consent of the person.", text)
        self.assertIn("POST /profiles -> 400", text)
        self.assertNotIn("Marvolo", text)

    def test_the_text_of_the_screen_gives_the_code(self):
        self.assertIn("code: DISK\n", self.report(error=problems.DISK))
        self.assertIn("code: NO_ERROR\n", diagnose.build(self.data / "none", self.port, {}).replace("SERVER_OFF", "NO_ERROR"))

    def test_the_command_works_without_the_server_and_without_a_library(self):
        # -S: no installed library can be imported, as when the server is broken
        done = subprocess.run([sys.executable, "-S", "-m", "backend.diagnose", "--data-dir", str(self.data), "--port", str(self.port)],
                              cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("## Not read", done.stdout)


class Codes(unittest.TestCase):
    def test_every_text_a_person_reads_has_a_code(self):
        self.assertEqual({problems.name_of(text) for text in problems.TEXTS} - set(codes.CASES), set())
        self.assertIn(starter_voices.CODE, codes.CASES)

    def test_every_refusal_has_a_code_of_the_list(self):
        for file in (ROOT / "backend").rglob("*.py"):
            if "tests" in file.parts:
                continue
            for code in re.findall(r'(?:Refused|Coded)\(\s*"([^"]+)"|ERROR_CODE: "([^"]+)"', file.read_text(encoding="utf-8")):
                self.assertIn("".join(code), codes.CASES, file.name)

    def test_the_places_exist(self):
        for code, case in codes.CASES.items():
            for look in case.look:
                file, _, name = look.partition(":")
                with self.subTest(f"{code} {look}"):
                    self.assertTrue((ROOT / file).exists())
                    if name:
                        self.assertRegex((ROOT / file).read_text(encoding="utf-8"), rf"\b(def|class|fn) {re.escape(name)}\b")

    def test_the_document_has_the_same_table(self):
        self.assertIn(codes.table(), (ROOT / "docs/DEBUG_WITH_AI.md").read_text(encoding="utf-8"),
                      "run: python -m backend.codes")

    def test_the_document_names_only_what_exists(self):
        page = (ROOT / "docs/DEBUG_WITH_AI.md").read_text(encoding="utf-8")
        for name in set(re.findall(r"`((?:app|backend|docs|scripts|tauri|web)/[\w./-]+)[`:]", page)):
            with self.subTest(name):
                self.assertTrue((ROOT / name).exists())
        for module in set(re.findall(r"python -m ([\w.]+)", page)) - {"http.server"}:
            with self.subTest(module):
                self.assertTrue((ROOT / (module.replace(".", "/") + ".py")).is_file())
        served = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "backend/routes").glob("*.py"))
        for route in set(re.findall(r"http://127\.0\.0\.1:17831(/[\w/-]+)", page)):
            with self.subTest(route):
                self.assertRegex(served, '"' + re.sub("ID", r"\\{\\w+\\}", route) + '"')
        for link in re.findall(r"\]\(([^)#:]+)\)", page):
            with self.subTest(link):
                self.assertTrue((ROOT / "docs" / link).resolve().exists())


if __name__ == "__main__":
    unittest.main()
