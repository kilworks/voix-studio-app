"""The processor server as delivered, alone, really loads a model and says a sentence with it.

    python scripts/try_server.py <server exe> <models folder>            # the small voice model, already there: part of the build
    python scripts/try_server.py <server exe> <empty folder> --fresh     # every family, as on a new PC
    python scripts/try_server.py <server exe> <empty folder> --fresh kokoro    # the same, for one family

``--fresh``: one family at a time, the server downloads it itself into the empty folder, is started again with
the network cut for it alone, makes its sentence, and the download is deleted. No graphics card is used.
A server that imports but cannot load a model, or cannot work offline, must not ship.
"""

import contextlib
import io
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import wave
import zipfile

# download name, engine asked, model size
FAMILIES = [("kokoro", "kokoro", None), ("qwen-tts-1.7B", "qwen", "1.7B"), ("qwen-tts-0.6B", "qwen", "0.6B"),
            ("chatterbox-turbo", "chatterbox_turbo", None), ("whisper-base", "whisper", "base"),
            ("qwen3-0.6b", "llm", "0.6B")]


def sound() -> bytes:
    """Six seconds of a voiced-like tone: enough for a voice to be built from it."""
    rate, out = 24000, io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, rate, 0, "NONE", ""))
        file.writeframes(b"".join(
            struct.pack("<h", int(6000 * sum(math.sin(2 * math.pi * f * n / rate) / f * 120 for f in (120, 240, 360, 720))
                                  * (0.6 + 0.4 * math.sin(2 * math.pi * 3 * n / rate))))
            for n in range(rate * 6)))
    return out.getvalue()


def form(fields: dict, name: str, filename: str, data: bytes):
    mark = uuid.uuid4().hex
    body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
    body += f'--{mark}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n\r\n'.encode()
    return body + data + f"\r\n--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}"


@contextlib.contextmanager
def serve(exe: str, models: str, data: str, offline: bool):
    """The server running on its own port; yields a function that calls it."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    def call(path, body=None, kind="application/json", timeout=900):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", body, {"Content-Type": kind} if body else {})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            raise SystemExit(f"SERVER REFUSED: {path}: {error.code} {error.read().decode(errors='replace')[:400]}")

    env = dict(os.environ, VOICEBOX_MODELS_DIR=models, HF_HOME=os.path.join(models, "hf"),
               HF_HUB_DISABLE_TELEMETRY="1", CUDA_VISIBLE_DEVICES="-1")
    env.pop("HF_HUB_OFFLINE", None)
    if offline:  # nothing answers there: the network is cut for this process only
        env.update(HF_HUB_OFFLINE="1", HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
                   NO_PROXY="127.0.0.1,localhost")
    log = open(os.path.join(data, "server.log"), "ab")
    server = subprocess.Popen([exe, "--port", str(port), "--data-dir", data], env=env, stdout=log, stderr=log)
    try:
        deadline = time.time() + 300
        while True:
            try:
                health = call("/health", timeout=5)
                break
            except OSError:
                if server.poll() is not None or time.time() > deadline:
                    raise SystemExit("SERVER REFUSED: it does not start")
                time.sleep(2)
        if health.get("gpu_available"):
            raise SystemExit("SERVER REFUSED: the trial must run on the processor")
        yield call
    finally:
        with contextlib.suppress(SystemExit, OSError):
            call("/shutdown", b"{}", timeout=10)  # a clean end leaves nothing in the temporary folder
        try:
            server.wait(30)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(server.pid)], capture_output=True)
            server.wait(30)
        log.close()


def voices(call) -> dict:
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w") as z:
        z.writestr("manifest.json", json.dumps({"version": "1.0", "profile": {"name": "Trial", "language": "en"}}))
        z.writestr("samples.json", json.dumps({"a.wav": "This is a short trial recording."}))
        z.writestr("samples/a.wav", sound())
    cloned = call("/profiles/import?consent=true", *form({"consent": "true"}, "file", "v.voicebox.zip", pack.getvalue()))
    preset = call("/profiles", {"name": "Preset trial", "language": "en", "voice_type": "preset",
                                "preset_engine": "kokoro", "preset_voice_id": "af_heart", "consent": True})
    return {"cloned": cloned["id"], "preset": preset["id"]}


def use(call, ids: dict, engine: str, size) -> None:
    started = time.time()
    label = f"{engine} {size or ''}".strip()
    if engine == "whisper":
        heard = call("/transcribe", *form({"model": size, "language": "en"}, "file", "a.wav", sound()))
        print(f"{label}: answered in {time.time() - started:.0f} s, {len(heard['text'])} characters", flush=True)
        return
    if engine == "llm":
        said = call("/llm/generate", {"prompt": "Say hello.", "model_size": size, "max_tokens": 8})
        print(f"{label}: answered in {time.time() - started:.0f} s, {len(said['text'])} characters", flush=True)
        return
    body = {"profile_id": ids["preset" if engine == "kokoro" else "cloned"], "text": "A short line.",
            "language": "en", "engine": engine}
    if size:
        body["model_size"] = size
    made = call("/generate", body)
    while True:
        item = next(x for x in call("/history?limit=10")["items"] if x["id"] == made["id"])
        if item["status"] in ("completed", "failed"):
            break
        if time.time() - started > 900:
            raise SystemExit(f"SERVER REFUSED: {label} takes more than 15 minutes")
        time.sleep(3)
    if item["status"] != "completed" or not item.get("duration"):
        raise SystemExit(f"SERVER REFUSED: {label}: {item.get('error')}")
    print(f"{label}: a sentence of {item['duration']:.1f} s in {time.time() - started:.0f} s", flush=True)


def download(call, name: str) -> None:
    started = time.time()
    call("/models/download", {"model_name": name})
    while True:
        state = next(m for m in call("/models/status")["models"] if m["model_name"] == name)
        if state["downloaded"] and not state["downloading"]:
            break
        failed = [t for t in call("/tasks/active")["downloads"] if t["model_name"] == name and t.get("error")]
        if failed:
            raise SystemExit(f"SERVER REFUSED: downloading {name}: {failed[0]['error']}")
        if time.time() - started > 3600:
            raise SystemExit(f"SERVER REFUSED: downloading {name} takes more than an hour")
        time.sleep(5)
    print(f"{name}: downloaded in {time.time() - started:.0f} s", flush=True)


def main(exe: str, models: str, fresh: bool = False, only: str = "") -> None:
    families = [f for f in FAMILIES if only in ("", f[0])]
    if not families:
        raise SystemExit(f"unknown family: {only}")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
        if not fresh:
            with serve(exe, models, data, offline=True) as call:
                ids = voices(call)
                use(call, ids, "qwen", "0.6B")
        else:
            if os.path.isdir(models) and os.listdir(models):
                raise SystemExit("--fresh needs an empty folder")
            ids = None
            for name, engine, size in families:
                folder = os.path.join(models, name)
                os.makedirs(folder)
                with serve(exe, folder, data, offline=False) as call:
                    download(call, name)
                    ids = ids or voices(call)
                with serve(exe, folder, data, offline=True) as call:
                    use(call, ids, engine, size)
                shutil.rmtree(folder, ignore_errors=True)
    print("server trial passed:", "every model family offered" if fresh else "the small voice model", "works")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--fresh" in sys.argv, "".join(sys.argv[4:5]))
