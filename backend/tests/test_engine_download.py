"""One click fetches the official PyTorch for the card: resumed, checked, tried, or nothing is left and nothing changes."""

import hashlib
import http.server
import io
import re
import sys
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import codes, config, nvidia_torch
from backend.services import engine_download, gpu_setup

ROOT = Path(__file__).resolve().parents[2]


def package():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("torch/__init__.py", "__version__ = 'downloaded'\n")
        archive.writestr("torch/sub/__init__.py", "from torch import __version__\n")
        archive.writestr("torch/include/big.h", "not needed")
        archive.writestr("torch/lib/data.dll", bytes(range(256)) * 9000)
    return raw.getvalue()


class Site(http.server.BaseHTTPRequestHandler):
    """Cuts the line after ``cuts`` bytes, as long as there are some."""

    data, cuts, ranges, asked = b"", [], True, []

    def do_GET(self):
        first = int(re.match(r"bytes=(\d+)-", self.headers["Range"])[1]) if self.ranges else 0
        type(self).asked.append(self.headers["Range"])
        self.send_response(206 if self.ranges else 200)
        self.send_header("Content-Length", str(len(self.data) - first))
        self.end_headers()
        body = self.data[first:]
        self.wfile.write(body[: self.cuts.pop(0)] if self.cuts else body)

    def log_message(self, *_):
        pass


@pytest.fixture
def engine(tmp_path, monkeypatch):
    data = package()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Site.data, Site.cuts, Site.ranges, Site.asked = data, [], True, []
    wheel = {"torch": "2.11.0+test", "url": f"http://127.0.0.1:{server.server_port}/torch.whl", "size": len(data),
             "sha256": hashlib.sha256(data).hexdigest(), "unpacked": 3_000_000}
    monkeypatch.setattr(nvidia_torch, "PACKS", {"cu128": wheel})
    monkeypatch.setattr(config, "_data_dir", tmp_path)
    monkeypatch.setattr(engine_download, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(engine_download, "_check_address", lambda address: None)  # the test site is not pytorch.org
    monkeypatch.setattr(engine_download, "_try", lambda place: None)
    monkeypatch.setattr(engine_download._stop, "wait", lambda seconds: engine_download._stop.is_set())
    engine_download._stop.clear()
    engine_download._state.update(stage=None, done=0, error=None, gigabytes=None, detail="")
    yield wheel
    server.shutdown()


def run():
    engine_download._run("cu128")
    return engine_download.status("cu128")


def left(tmp_path):
    return sorted(path.name for path in (tmp_path / "backends").iterdir())


def test_a_cut_download_goes_on_where_it_stopped(engine, tmp_path):
    Site.cuts = [100_000, 50_000]
    assert run()["stage"] == "ready"
    assert Site.asked == ["bytes=0-", "bytes=100000-", "bytes=150000-"]
    place = nvidia_torch.installed(tmp_path)
    assert left(tmp_path) == [place.name] == ["torch-2.11.0-test"]
    assert not (place / "torch/include").exists()


def test_it_goes_on_after_the_application_was_closed(engine, tmp_path):
    (tmp_path / "backends").mkdir()
    (tmp_path / "backends/torch-2.11.0-test.part").write_bytes(Site.data[:70_000])
    assert run()["stage"] == "ready"
    assert Site.asked == ["bytes=70000-"]


def test_a_site_without_resume_starts_again(engine, tmp_path):
    Site.ranges, Site.cuts = False, [100_000]
    assert run()["stage"] == "ready"


def test_a_line_that_stays_dead_keeps_what_was_received(engine, tmp_path):
    Site.cuts = [80_000] + [0] * 20
    state = run()
    assert (state["stage"], state["error"], state["partial"]) == ("failed", "network", 80_000)
    assert nvidia_torch.installed(tmp_path) is None


def test_a_changed_file_is_never_used(engine, tmp_path):
    Site.data = Site.data[:-9] + b"tampered!"
    assert run()["error"] == "damaged"
    assert left(tmp_path) == []


def test_no_room_is_said_before_downloading(engine, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(engine_download.shutil, "disk_usage", lambda path: SimpleNamespace(free=1000))
    state = run()
    assert (state["error"], Site.asked) == ("disk", [])
    assert state["gigabytes"] > 0
    assert codes.recognise(caplog.text) == "DISK"


@pytest.mark.parametrize("during", ["download", "check", "unpack"])
def test_cancel_leaves_nothing(engine, tmp_path, monkeypatch, during):
    name = {"download": "_open", "check": "_sha256", "unpack": "_unpack"}[during]
    real = getattr(engine_download, name)
    monkeypatch.setattr(engine_download, name, lambda *a, **k: (engine_download.cancel(), real(*a, **k))[1])
    assert run()["stage"] is None
    assert left(tmp_path) == []


def test_an_engine_that_fails_on_the_card_is_not_installed(engine, tmp_path, monkeypatch):
    def refuse(place):
        raise engine_download.Failure("no_card")

    monkeypatch.setattr(engine_download, "_try", refuse)
    assert run()["error"] == "no_card"
    assert nvidia_torch.installed(tmp_path) is None
    assert left(tmp_path) == ["torch-2.11.0-test.part"]  # a new driver, and it goes on without a new download


@pytest.mark.parametrize("address", [
    "http://download.pytorch.org/a.whl", "https://example.com/a.whl", "https://download.pytorch.org.example.com/a.whl"])
def test_only_pytorch_over_https(address):
    with pytest.raises(engine_download.Failure):
        engine_download._check_address(address)
    with pytest.raises(engine_download.Failure):
        engine_download._OnlyPyTorch().redirect_request(None, None, 302, "", {}, address)


def test_the_trial_runs_apart_and_its_answer_is_read(tmp_path):
    """The real child process: an engine that is not one must be refused, not crash the caller."""
    (tmp_path / "torch").mkdir()
    (tmp_path / "torch/__init__.py").write_text("raise OSError('a library is missing')")
    with pytest.raises(engine_download.Failure) as failure:
        engine_download._try(tmp_path)
    assert failure.value.code == "refused"
    assert "exit code 1: OSError: a library is missing" in failure.value.detail


# --- the start of the server


@pytest.fixture
def ready(engine, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "meta_path", list(sys.meta_path))
    for name in [name for name in sys.modules if name.partition(".")[0] in nvidia_torch.PARTS]:
        monkeypatch.delitem(sys.modules, name)
    run()
    return nvidia_torch.installed(tmp_path)


def test_the_downloaded_one_takes_the_place_of_the_packaged_one(ready, tmp_path):
    assert nvidia_torch.start(tmp_path)
    import torch.sub

    assert (torch.__version__, torch.sub.__version__) == ("downloaded", "downloaded")
    assert sorted(path.name for path in ready.glob("*.txt")) == ["ready.txt"]


def test_a_start_that_died_is_not_tried_again(ready, tmp_path):
    (ready / nvidia_torch.STARTING).touch()
    assert not nvidia_torch.start(tmp_path)
    assert engine_download.status("cu128")["stopped"]
    assert nvidia_torch.installed(tmp_path) is None
    asked = len(Site.asked)
    assert run()["stage"] == "ready"  # one click tries it again, without a new download
    assert len(Site.asked) == asked
    assert nvidia_torch.installed(tmp_path)


@pytest.mark.parametrize("code, downloaded_again", [("library", True), ("refused", True), ("no_card", False), ("no_memory", False)])
def test_a_damaged_engine_is_deleted_so_that_the_next_click_downloads_it(engine, ready, tmp_path, monkeypatch, code, downloaded_again):
    def fail(place):
        raise engine_download.Failure(code)

    other = ready.with_name("cuda")
    other.mkdir()
    (ready / nvidia_torch.STOPPED).touch()
    works, asked = engine_download._try, len(Site.asked)
    monkeypatch.setattr(engine_download, "_try", fail)
    assert run()["error"] == code
    assert left(tmp_path) == (["cuda"] if downloaded_again else ["cuda", ready.name])
    assert engine_download.status("cu128")["stopped"] is not downloaded_again  # the button says what the click will do
    monkeypatch.setattr(engine_download, "_try", works)
    assert run()["stage"] == "ready"
    assert (len(Site.asked) > asked) is downloaded_again
    assert nvidia_torch.installed(tmp_path)


def test_an_engine_that_cannot_be_deleted_keeps_its_reason(engine, ready, monkeypatch, caplog):
    def fail(place):
        raise engine_download.Failure("library")

    def held(*_):
        raise PermissionError("in use")

    (ready / nvidia_torch.STOPPED).touch()
    monkeypatch.setattr(engine_download, "_try", fail)
    monkeypatch.setattr(Path, "rename", held)
    assert run()["error"] == "library"
    assert engine_download.status("cu128")["stopped"] and "could not be deleted" in caplog.text


def test_the_restart_waits_for_everything_under_way(monkeypatch):
    from backend.services import task_queue
    from backend.utils.tasks import get_task_manager

    assert task_queue.is_idle()
    get_task_manager().start_download("a voice model")
    assert not task_queue.is_idle()
    get_task_manager().complete_download("a voice model")
    assert task_queue.is_idle()
    monkeypatch.setitem(sys.modules, "backend.clips.work", SimpleNamespace(_running={"a voice made from clips": object()}))
    assert not task_queue.is_idle()
    monkeypatch.delitem(sys.modules, "backend.clips.work")
    monkeypatch.setitem(sys.modules, "backend.clips.weights", SimpleNamespace(_download=SimpleNamespace(is_alive=lambda: True)))
    assert not task_queue.is_idle()


def test_an_engine_that_does_not_load_gives_the_processor_back(ready, tmp_path, monkeypatch):
    (ready / "torch/__init__.py").write_text("raise OSError('a library is missing')")
    again = []
    monkeypatch.setattr(nvidia_torch.subprocess, "call", lambda command, **_: again.append(command) or 0)
    with pytest.raises(SystemExit):
        nvidia_torch.start(tmp_path)
    assert len(again) == 1
    assert not nvidia_torch.start(tmp_path)  # what that new process does


def test_another_version_of_the_application_does_not_use_it(ready, tmp_path):
    nvidia_torch.PACKS["cu128"]["sha256"] = "0" * 64
    assert not nvidia_torch.start(tmp_path)


# --- the table


def test_every_package_is_the_release_the_packaged_server_holds():
    pin = re.search(r"torch==([\d.]+)\+cpu", (ROOT / "scripts/cpu-torch.txt").read_text(encoding="utf-8"))[1]
    for name, wheel in nvidia_torch.PACKS.items():
        assert wheel["torch"] == f"{pin}+{name}"
        assert wheel["url"].startswith(f"https://download.pytorch.org/whl/{name}/torch-{pin}%2B{name}-cp312-")
        assert re.fullmatch(r"[0-9a-f]{64}", wheel["sha256"])


@pytest.mark.parametrize("capability, pack", [
    (5.2, "cu126"), (6.1, "cu126"), (7.5, "cu128"), (8.6, "cu128"), (8.9, "cu128"), (12.0, "cu128"), (13.0, None)])
def test_the_package_runs_on_the_card(capability, pack):
    from backend.backends.base import kernels_for

    assert gpu_setup.rule(("NVIDIA", 12000, capability, "610.0"))["pack"] == pack
    if pack:
        major, minor = divmod(round(capability * 10), 10)
        assert kernels_for(nvidia_torch.PACKS[pack]["architectures"], major, minor)


# --- the codes of the error report


def test_a_missing_library_is_named_without_its_folder():
    code, detail = engine_download.last_error(
        'Traceback\nOSError: [WinError 126] Not found. Error loading "D:\\apps\\someone\\lib\\c10_cuda.dll" or one of its '
        "dependencies.\n[PYI-1:ERROR] Failed to execute script")
    assert (code, "c10_cuda.dll" in detail, "someone" in detail) == ("library", True, False)


def test_a_failed_download_gives_its_code_in_the_log(engine, tmp_path, monkeypatch, caplog):
    def cut(*_):
        raise engine_download.Failure("network", detail="HTTP 404")

    monkeypatch.setattr(engine_download, "fetch", cut)
    run()
    assert codes.recognise(caplog.text) == "ENGINE_DOWNLOAD_CUT"
    assert "HTTP 404" in caplog.text and "received 0 of" in caplog.text


@pytest.mark.parametrize("said, code", [("", "ENGINE_START_CRASHED"), ("ImportError: DLL load failed", "ENGINE_LIBRARY_MISSING"),
                                        ("ValueError: odd", "ENGINE_FAILED")])
def test_the_log_says_why_the_engine_was_set_aside(ready, caplog, said, code):
    engine_download.log_set_aside()
    assert caplog.text == ""
    (ready / nvidia_torch.STOPPED).write_text(said)
    engine_download.log_set_aside()
    assert codes.recognise(caplog.text) == code


def test_an_old_driver_gives_its_code_in_the_log(monkeypatch, caplog):
    monkeypatch.setattr(gpu_setup, "_cards", lambda: [(0, ("RTX 3060", 12288, 8.6, "460.10"))])
    gpu_setup.nvidia.__wrapped__()
    assert "GPU_DRIVER_OLD: driver 460.10, 528.33 or later" in caplog.text


def test_every_failure_of_the_engine_is_in_the_list_of_codes():
    assert set(engine_download.CODES.values()) <= set(codes.CASES)
    assert codes.recognise("Graphics engine not installed. GPU_MEMORY: exit code 4: CUDA out of memory") == "GPU_MEMORY"
