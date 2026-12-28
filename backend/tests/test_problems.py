"""An error always reads as a clear English sentence that says what to do. The raw message goes to the report."""

import errno
import tempfile
import unittest
from pathlib import Path

import torch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.models import GenerationResponse
from backend.utils import problems
from backend.utils.problems import explain


class CudaOutOfMemoryError(RuntimeError):
    pass


CudaOutOfMemoryError.__name__ = "OutOfMemoryError"


def caught(fn, *args, **kwargs) -> Exception:
    try:
        fn(*args, **kwargs)
    except Exception as exc:
        return exc
    raise AssertionError("it worked")


def damaged_model() -> Exception:
    from safetensors.torch import load_file

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "model.safetensors"
        path.write_bytes(b"\xff" * 64)
        return caught(load_file, str(path))


def cut_checkpoint() -> Exception:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "model.pt"
        torch.save({"weight": torch.zeros(1000)}, path)
        path.write_bytes(path.read_bytes()[:900])
        return caught(torch.load, str(path))


def wrapped() -> Exception:
    try:
        try:
            raise OSError(errno.ENOSPC, "No space left on device", "C:\\Users\\somebody\\x.bin")
        except OSError as cause:
            raise RuntimeError("Can't load the model for 'x'") from cause
    except RuntimeError as exc:
        return exc


CASES = [
    # made for real by the library or the system
    (caught(torch.empty, 2**50), problems.MEMORY),
    (damaged_model(), problems.DAMAGED),
    (cut_checkpoint(), problems.DAMAGED),
    (caught(torch.nn.Linear(2, 2, device="meta"), torch.zeros(1, 2)), None),
    (wrapped(), problems.DISK),
    # as read in reports
    (MemoryError(), problems.MEMORY),
    (OSError(22, "The paging file is too small for this operation to complete", None, 1455), problems.MEMORY),
    (RuntimeError("[enforce fail at alloc_cpu.cpp:121] data. DefaultCPUAllocator: not enough memory: you tried to "
                  "allocate 3145728 bytes."), problems.MEMORY),
    (OSError(22, "There is not enough space on the disk", None, 112), problems.DISK),
    (CudaOutOfMemoryError("CUDA out of memory. Tried to allocate 594.00 MiB. GPU 0 has a total capacity of 3.73 GiB"),
     problems.GPU_MEMORY),
    (RuntimeError("CUDA error: device-side assert triggered"), problems.GPU),
    (OSError("We couldn't connect to 'https://huggingface.co' to load the files, and couldn't find them in the "
             "cached files."), problems.MISSING),
    (ConnectionError("HTTPSConnectionPool: Max retries exceeded"), problems.NETWORK),
    (RuntimeError("TTS output remained unstable after retrying smaller text chunks"), problems.UNSTABLE),
    (ValueError("Audio file not found: C:\\x\\y.wav"), problems.RECORDING),
    (ValueError("Engine 'kokoro' does not support cloned voice profiles"), problems.WRONG_MODEL),
    (TypeError("unsupported scalarType"), problems.UNKNOWN),
    (RuntimeError(""), problems.UNKNOWN),
    (KeyError(3), problems.UNKNOWN),
    ("", problems.UNKNOWN),
    (None, problems.UNKNOWN),
]


class Texts(unittest.TestCase):
    def test_every_error_gets_the_text_of_its_cause(self):
        for problem, text in CASES:
            with self.subTest(repr(problem)[:90]):
                self.assertIn(explain(problem), problems.TEXTS)
                if text:
                    self.assertEqual(explain(problem), text)

    def test_a_text_says_what_to_do_and_stays_the_same_when_read_again(self):
        action = r"(?i)try again|download it again|add a new recording"
        for text in problems.TEXTS:
            with self.subTest(text):
                self.assertRegex(text, action if text != problems.TOO_SHORT else "Write a longer line")
                self.assertLess(len(text), 200)
                self.assertTrue(text.isascii())
                self.assertEqual(explain(text), text)
        self.assertEqual(explain(problems.CANCELLED), problems.CANCELLED)

    def test_the_texts_name_things_that_are_on_the_screen(self):
        import json

        shown = json.loads(
            (Path(__file__).parents[2] / "app/src/i18n/locales/en/translation.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            [shown["nav"][name] for name in ("models", "voices", "settings")], ["Models", "Voices", "Settings"]
        )
        self.assertEqual(shown["debug"]["button"], "Debug with AI")

    def test_a_raw_message_of_an_older_version_is_shown_in_clear(self):
        old = GenerationResponse.model_validate({
            "id": "x", "profile_id": "p", "text": "t", "language": "en", "created_at": "2026-01-01T00:00:00",
            "status": "failed", "error": "Error while deserializing header: header too large",
        })
        self.assertEqual(old.error, problems.DAMAGED)


class Answers(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        problems.install(app)

        @app.get("/raw")
        def raw():
            try:
                raise MemoryError("bad allocation")
            except MemoryError as exc:
                raise HTTPException(500, str(exc)) from exc

        @app.get("/unexpected")
        def unexpected():
            raise RuntimeError("The size of tensor a (3) must match the size of tensor b")

        @app.get("/empty")
        def empty():
            raise HTTPException(500, "")

        @app.get("/library")
        def library():
            try:
                torch.nn.functional.softmax("x")
            except Exception as exc:
                raise HTTPException(400, str(exc)) from exc

        @app.get("/ours")
        def ours():
            try:
                raise ValueError("Choose a different name.")
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

        @app.get("/written")
        def written():
            raise HTTPException(503, "Close Voicebox first.")

        self.client = TestClient(app, raise_server_exceptions=False)

    def test_no_answer_is_raw_or_empty(self):
        for path, status, text in (
            ("/raw", 500, problems.MEMORY),
            ("/unexpected", 500, problems.UNKNOWN),
            ("/empty", 500, problems.UNKNOWN),
            ("/library", 400, problems.UNKNOWN),
            ("/ours", 400, "Choose a different name."),
            ("/written", 503, "Close Voicebox first."),
        ):
            with self.subTest(path):
                answer = self.client.get(path)
                self.assertEqual((answer.status_code, answer.json()["detail"]), (status, text))


class Report(unittest.TestCase):
    def test_an_apostrophe_does_not_hide_where_the_private_text_starts(self):
        for message in (
            "can't open 'my secret line'",
            "couldn't read 'it's a secret line' here",
            "the player's file 'my secret line",
            "can\u2019t open \u2018my secret line\u2019",
            'don\'t say "my secret line',
            "'my secret line' isn't a number",
            "the players' names: 'my secret line'",
            "bad bytes b'my secret line'",
            "'the dogs' secret line' is too long",
        ):
            with self.subTest(message):
                shown = problems.technical(ValueError(message))
                self.assertNotIn("secret", shown)
                self.assertNotIn("line", shown)
        self.assertEqual(problems.technical(ValueError("can't open 'my secret line' twice")), "can't open ... twice")


if __name__ == "__main__":
    unittest.main()
