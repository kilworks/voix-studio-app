"""The download of the components, from a small server on this PC."""

import hashlib
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.clips import steps, weights
from backend.routes.voice_from_clips import router
from backend.utils import problems

BODY = bytes(range(256)) * 12000  # 3 MB


class Small(steps.VoicePrinter):
    name, licence = "Small", "MIT"
    repo, revision = "somebody/small", "a" * 40
    files = {"onnx/model.onnx": (len(BODY), hashlib.sha256(BODY).hexdigest())}


@pytest.fixture
def site(tmp_path, monkeypatch):
    class Site(BaseHTTPRequestHandler):
        asked, body, hold, goes_on, refuse = [], BODY, None, True, False

        def do_GET(self):
            begin = int((re.match(r"bytes=(\d+)-", self.headers.get("Range", "")) or [0, 0])[1]) if Site.goes_on else 0
            Site.asked.append((self.path, begin))
            if Site.refuse:
                return self.send_error(503)
            self.send_response(206 if begin else 200)
            self.send_header("Content-Length", str(len(Site.body) - begin))
            self.end_headers()
            half = begin + (len(Site.body) - begin) // 2
            try:
                self.wfile.write(Site.body[begin:half])
                if Site.hold:
                    self.wfile.flush()
                    Site.hold.wait(10)
                self.wfile.write(Site.body[half:])
            except OSError:
                pass  # cancelled

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(weights, "SITE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr("huggingface_hub.constants.HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(steps, "STEPS", {"who": Small})
    monkeypatch.setattr(weights.voice, "ready", lambda size: True)
    monkeypatch.setattr(weights, "_download", None)
    monkeypatch.setattr(weights, "CLIPS_FREE_MB", 0)
    yield Site
    if Site.hold:
        Site.hold.set()
    server.shutdown()
    server.server_close()


def finish():
    weights._download.join(20)
    assert not weights._download.is_alive()
    return weights.view()


def files(tmp_path):
    return sorted(p.name for p in tmp_path.rglob("*") if p.is_file())


def test_nothing_is_contacted_before_the_person_asks(site):
    application = FastAPI()
    application.include_router(router)
    app = TestClient(application)
    seen = app.get("/voice-from-clips/components").json()
    assert not seen["ready"] and seen["bytes_missing"] == len(BODY) and seen["download"] is None
    assert seen["components"][0] | {"page": ""} == {
        "kind": "who", "name": "Small", "licence": "MIT", "bytes": len(BODY), "ready": False, "page": ""}
    assert site.asked == []
    app.post("/voice-from-clips/components/download")
    seen = finish()
    assert site.asked == [(f"/somebody/small/resolve/{'a' * 40}/onnx/model.onnx", 0)]
    assert seen["ready"] and seen["bytes_missing"] == 0
    assert seen["download"] == {
        "state": "done", "error": None, "code": None, "done": len(BODY), "total": len(BODY), "kind": "who", "left": None}
    assert (weights.folder(Small) / "onnx/model.onnx").read_bytes() == BODY


def test_a_file_that_is_not_the_one_reviewed_is_never_used(site, tmp_path):
    site.body = BODY[:-1] + b"x"
    weights.start()
    seen = finish()
    assert not seen["ready"] and seen["download"]["state"] == "failed"
    assert seen["download"]["error"] == problems.NETWORK
    assert files(tmp_path) == []


def test_a_file_longer_than_announced_is_given_up(site, tmp_path):
    site.body = BODY * 4
    weights.start()
    seen = finish()
    assert seen["download"]["state"] == "failed" and not seen["ready"]
    assert seen["download"]["done"] <= len(BODY)  # stopped there: the disk is not filled


def left_from_before(content, name="model.onnx.part"):
    path = weights.folder(Small) / "onnx" / name
    path.parent.mkdir(parents=True)
    path.write_bytes(content)


def test_a_site_that_cannot_go_on_starts_again_at_the_next_try(site):
    left_from_before(BODY[:5000])
    site.goes_on = False
    weights.start()
    assert finish()["download"]["error"] == problems.NETWORK
    weights.start()
    assert finish()["ready"]


@pytest.mark.parametrize("name, content", [("model.onnx", BODY[:-9]), ("model.onnx.part", BODY + b"more")])
def test_a_file_cut_or_too_long_on_the_disk_is_downloaded_again(site, name, content):
    left_from_before(content, name)
    assert not weights.view()["ready"]
    weights.start()
    assert finish()["ready"]


def test_cancel_then_download_goes_on_from_there(site, tmp_path):
    site.hold = threading.Event()
    weights.start()
    for _ in range(500):
        if weights.view()["download"]["done"] >= 1 << 20:
            break
        weights._download.join(0.02)
    weights.cancel()
    site.hold.set()
    seen = finish()
    kept = seen["download"]["done"]
    assert seen["download"]["state"] == "stopped" and not seen["ready"] and 0 < kept < len(BODY)
    assert files(tmp_path) == ["model.onnx.part"]
    site.hold = None
    weights.start()
    seen = finish()
    assert site.asked[-1][1] == kept and seen["ready"] and seen["download"]["done"] == len(BODY)
    assert files(tmp_path) == ["model.onnx"]


def test_a_full_disk_is_said_before_the_download(site, monkeypatch):
    monkeypatch.setattr(weights, "CLIPS_FREE_MB", 10**9)
    weights.start()
    assert finish()["download"]["error"] == problems.DISK and site.asked == []


def test_a_second_press_does_not_start_a_second_download(site):
    site.hold = threading.Event()
    weights.start()
    first = weights._download
    weights.start()
    assert weights._download is first
    site.hold.set()
    finish()
    assert len(site.asked) == 1


def test_the_voice_model_comes_with_the_same_button(site, monkeypatch):
    here = []
    monkeypatch.setattr(weights.voice, "ready", lambda size: bool(here))
    monkeypatch.setattr("backend.backends.base.fetch_files", lambda name, repos, stopped: here.append((name, repos)))
    assert not weights.view()["ready"]
    weights.start()
    seen = finish()
    assert seen["ready"] and seen["download"]["state"] == "done" and here[0][0].startswith("qwen-tts-")


def test_a_full_disk_is_said_before_downloading_the_voice_model(site, monkeypatch):
    here = []
    monkeypatch.setattr(steps, "STEPS", {})
    monkeypatch.setattr(weights.voice, "ready", lambda size: False)
    monkeypatch.setattr("backend.backends.base.fetch_files", lambda name, repos, stopped: here.append((name, repos)))
    monkeypatch.setattr(weights, "CLIPS_FREE_MB", 1024)
    needed = (weights.voice.model(weights.voice.size()).size_mb or 0) * 1_000_000
    monkeypatch.setattr(weights, "_free", lambda: needed + 500_000_000)
    weights.start()
    seen = finish()
    assert seen["download"]["state"] == "failed"
    assert seen["download"]["error"] == problems.DISK and seen["download"]["code"] == "DISK (download)"
    assert here == []


def test_a_site_that_refuses_is_a_network_problem(site, monkeypatch):
    site.refuse = True
    weights.start()
    seen = finish()["download"]
    assert (seen["code"], seen["error"]) == ("NETWORK (download)", problems.NETWORK)
