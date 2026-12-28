# /// script
# requires-python = "==3.12.*"
# dependencies = [
#   "fastapi", "uvicorn", "pydantic", "sqlalchemy", "alembic", "httpx", "python-multipart", "Pillow",
#   "fastmcp>=3.0,<4.0", "sse-starlette>=2.0", "opentelemetry-api<1.46",
#   "numpy<2.0", "librosa", "soundfile", "pedalboard<0.9.21", "resemble-perth",
#   "torch==2.11.0", "torchaudio==2.11.0", "transformers<=4.57.6", "huggingface_hub", "qwen-tts",
#   "pytest", "pytest-asyncio", "pyinstaller",
# ]
# [tool.uv]
# exclude-newer = "2026-12-27T00:00:00Z"
# ///
"""Work on Voix Studio without a graphics card and without a voice model.

    uv run scripts/dev.py          the app in your browser, with stand-in engines: a hum instead of a voice
    uv run scripts/dev.py check    every check a proposal must pass (scripts/check.py --full)

On Windows, `dev` at the root of the project does the same and installs uv and bun when they are missing.
The engines of backend/engines that need no download are the real ones, and so are the watermark, the files and the
screens. What you make here goes to tmp/dev, never to the voices of an installed Voix Studio. Ctrl+C stops everything.

The list above is the whole Python environment, uv installs it apart from your own Python. The date keeps everybody on
the same versions: move it forward to update them.
"""

import logging
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER, SCREEN = 17841, 5183  # not those of the installed app: both can run at once


def stand_in(backends):
    """Put an engine that needs nothing in the place of each one that needs a model."""
    from backend.backends import base
    from backend.engines import example
    from backend.services import speakers

    class StandIn:
        device = "cpu"
        model_size = _current_model_size = "default"
        loaded = False

        async def load_model(self, model_size="default"):
            self.model_size = self._current_model_size = model_size
            self.loaded = True

        load_model_async = load_model

        def is_loaded(self):
            return self.loaded

        def unload_model(self):
            self.loaded = False

        def _is_model_cached(self, model_size=None):
            return True

        def _get_model_path(self, model_size=None):
            return ""

    class Speech(StandIn):
        async def create_voice_prompt(self, audio_path, reference_text, use_cache=True):
            return {"recording": audio_path}, False

        combine_voice_prompts = staticmethod(base.combine_voice_prompts)

        async def generate(self, text, voice_prompt, language="en", seed=None, instruct=None):
            if text.lower().startswith("fail"):
                raise RuntimeError("the stand-in engine fails when a text starts with « fail »")
            pitch = 100 + sum(map(ord, str(sorted(voice_prompt.items())))) % 120  # each voice keeps its own
            return example.hum(text, pitch), example.RATE

    class Listening(StandIn):
        async def transcribe(self, audio_path, language=None, model_size=None):
            return "The stand-in engine wrote this, it does not listen."

    class Writing(StandIn):
        async def generate(self, prompt, *args, **kwargs):
            return prompt

    base.is_model_cached = lambda *args, **kwargs: True  # nothing to download, on any screen
    backends._tts_backends.update({engine: Speech() for engine in backends.TTS_ENGINES})
    backends._stt_backend = Listening()
    backends._llm_backends["qwen_llm"] = Writing()
    speakers._embed = lambda audio: example.np.ones(1)  # needs a model too: everybody sounds like one person


def free(port):
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(f"Port {port} is taken, perhaps by another `dev`. Close it first.")


def main():
    bun = shutil.which("bun")
    if not bun:
        raise SystemExit("bun is missing: https://bun.sh/docs/installation")
    subprocess.run([bun, "install", "--frozen-lockfile", "--ignore-scripts"], cwd=ROOT, check=True)
    if sys.argv[1:] == ["check"]:
        sys.exit(subprocess.run([sys.executable, "scripts/check.py", "--full"], cwd=ROOT).returncode)
    if sys.argv[1:]:
        raise SystemExit(__doc__)
    free(SERVER)
    free(SCREEN)
    address = f"http://localhost:{SCREEN}"
    os.environ.update(CUDA_VISIBLE_DEVICES="-1", HF_HUB_OFFLINE="1", VOICEBOX_CORS_ORIGINS=address)
    sys.path.insert(0, str(ROOT))
    print("Starting, about 20 seconds...", flush=True)

    logging.basicConfig()  # the errors stay visible here, besides tmp/dev/logs/server.log
    import uvicorn

    from backend import backends, config, database, engines

    stand_in(backends)  # reads engines.example too
    if engines.example.Engine not in engines.ENGINES:
        engines.ENGINES.append(engines.example.Engine)  # shown here only, never in the app people install
    config.set_data_dir(ROOT / "tmp/dev")
    database.init_db()
    from backend.app import app

    screen = subprocess.Popen([bun, "x", "vite", "--port", str(SCREEN), "--strictPort"], cwd=ROOT / "web",
                              env=dict(os.environ, VITE_SERVER_URL=f"http://127.0.0.1:{SERVER}"))
    print(f"\nOpen {address}\n", flush=True)
    try:
        uvicorn.run(app, host="127.0.0.1", port=SERVER, log_level="warning")
    finally:
        if sys.platform == "win32":  # bun starts vite as another process
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(screen.pid)], capture_output=True)
        else:
            screen.terminate()


if __name__ == "__main__":
    main()
