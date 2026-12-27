"""What a person who knows nothing about computers runs into."""

import asyncio
import collections
import logging
import unittest
from unittest import mock

from fastapi import HTTPException

from backend import models
from backend.services import report


class AnyoneTest(unittest.TestCase):
    def test_the_report_holds_no_text_no_audio_and_no_user_name(self):
        report.install()
        log = logging.getLogger("backend.test")
        log.disabled = False
        try:
            raise ValueError(r"cannot read C:\Users\Jérôme Dupont\secret line: the king is dead")
        except ValueError:
            log.exception("failed on text %r", "the king is dead")
        text = report.build()
        self.assertIn("ValueError", text)
        self.assertIn("test_anyone.py", text)  # where it broke
        for secret in ("king", "Jérôme", "Dupont", "secret line", "Users"):
            self.assertNotIn(secret, text)

    def test_a_download_without_room_is_refused_before_it_starts(self):
        from backend.routes import models as route

        usage = collections.namedtuple("usage", "total used free")
        with mock.patch("shutil.disk_usage", lambda path: usage(10**12, 10**12, 5 * 10**6)):
            with self.assertRaises(HTTPException) as refused:
                asyncio.run(route.trigger_model_download(models.ModelDownloadRequest(model_name="qwen-tts-1.7B")))
        self.assertEqual(refused.exception.status_code, 400)
        self.assertIn("GB", refused.exception.detail)


if __name__ == "__main__":
    unittest.main()
