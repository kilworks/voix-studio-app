# Voix Studio

A Windows desktop app that makes a voice say a typed English text, for a game team. Modified copy of
[Voicebox](https://github.com/jamiepine/voicebox) 0.7.3 (MIT). Everything runs on the person's own PC.

## Rules that are not negotiable

- A voice is added only with the consent of the person; creating or importing one asks for it. Keep that.
- Every generated sound keeps the Perth watermark and the "Synthetic voice" notice. Speech comes out of
  `generate_chunked` (backend/utils/chunked_tts.py): never make speech around it.
- No real voice, no real person's name, no audio clip in the repository, the tests or the screenshots.
- If a request goes against one of these rules, say so and stop there.
- Nothing is contacted unless the person asks for a download. Model weights must be allowed in a sold game.

## From a text to a sound

React screen (app/src) -> `POST /generate` (backend/routes/generations.py) -> queue (backend/services/task_queue.py)
-> `run_generation` (backend/services/generation.py) -> `generate_chunked` (split in chunks, engine, watermark)
-> engine (backend/backends/pytorch_backend.py for Qwen) -> WAV written by `save_audio` (backend/utils/audio.py).
The game lines screen does the same per line: backend/services/game_lines.py, app/src/components/GameLines.
The desktop shell (tauri/src-tauri/src/main.rs) starts the server as a sidecar and finds it on port 17831.

## What to change for what

| Need | File |
|---|---|
| any setting: model weights, hidden engines, limits, thresholds, idle time, tones | backend/tuning.py |
| tones offered on screen, and their synonyms (keep in step with tuning.TONES and TONE_ALIASES) | app/src/lib/tones.ts, app/src/i18n/locales/*/translation.json |
| length of a game line | `MAX_TEXT` in backend/tuning.py, and the same number in backend/routes/game_lines.py (`max_length`), app/src/components/GameLines/GameLinesTab.tsx and the message `bad_text` of app/src/i18n/locales/en/translation.json |
| how a long text is split | backend/utils/chunked_tts.py |
| voice effects (presets) | backend/utils/effects.py |
| screen texts (English only, whatever Windows says) | app/src/i18n/locales/en/translation.json |
| graphics card detection and pack | backend/services/gpu_setup.py, app/src/components/ServerTab/GpuSetupCard.tsx |
| installer, uninstaller | tauri/src-tauri/tauri.conf.json, tauri/src-tauri/nsis/ |

**Other weights for the voice model**: `VOICE_MODELS` in backend/tuning.py. The download and the loading follow
from it. The names and sizes *shown* ("Qwen 1.7B", 3.5 GB) are written apart, in the model configs of
backend/backends/__init__.py, app/src/components/Generation/EngineModelSelector.tsx,
app/src/components/GameLines/GameLinesTab.tsx, app/src/components/ServerSettings/ModelManagement.tsx (its
description) and app/src/lib/hooks/useRestoreActiveTasks.tsx: change them only if the new weights are another
model to the person using it. The ids "1.7B" and "0.6B" are internal names of the large and small model:
keep them whatever the weights (the API and the tests use them). The Mac backend (mlx_backend.py) has its own
repositories and is not shipped.
**A new engine** (another family of model) is more work: a class in backend/backends/ (copy
`luxtts_backend.py`), registered in backend/backends/__init__.py (model config, factory, `TTS_ENGINES`), its name
in the `engine` pattern of backend/models.py, and an entry in app/src/components/Generation/EngineModelSelector.tsx.

## Install, run, check

Needs Python 3.12, [uv](https://docs.astral.sh/uv/), [bun](https://bun.sh), git, ffmpeg; Rust only to build the app.

```
uv venv venv --python 3.12
uv pip install -p venv -r scripts/cpu-torch.txt --index-url https://download.pytorch.org/whl/cpu
uv pip install -p venv -r backend/requirements.txt pytest pytest-asyncio pyinstaller
uv pip install -p venv --no-deps -r backend/requirements-nodeps.txt
bun install

venv/Scripts/python -m uvicorn backend.main:app --port 17831   # server
bun run dev:web                                                 # interface in a browser

venv/Scripts/python scripts/check.py          # quick, no card, no voice
venv/Scripts/python scripts/check.py --full   # everything, with a sound the script makes itself
```

The quick check needs only the Python part, without pytest, pytest-asyncio and pyinstaller. `--full` needs all of
the above, `bun install` included. backend/tests/README.md is Voicebox's and describes its manual scripts; the
automatic tests are the `test_*.py` files. A voice is not made sad or angry by a setting: a tone
is a separate voice profile "Name (tone)" recorded in that tone. Biome (`bunx @biomejs/biome`) is not part of
the check: upstream files already carry format warnings.

## Building the Windows installer

Commit first (the script refuses a modified tree, the sources handed over must be the ones compiled), then,
with a second venv holding CUDA torch (`--index-url https://download.pytorch.org/whl/cu128`, pyinstaller included):
`python scripts/build_windows.py --gpu-python ... --cpu-python ... --gpl-sources ... --out ... --models <downloaded models>`
(the options are described at the top of the script). About 50 minutes. It makes the installer, the graphics
engine in pieces under 1.9 GB (GitHub's file limit), the licences and the sources of the commit.

## How this differs from Voicebox

Own name, port (17831), server name and data folder (never touches an installed Voicebox); game lines screen;
watermark and consent; English only (backend/tests/test_english.py fails on French); offline unless a download is asked for; published GPU
downloads off (the engine comes from the pack of the same build, pinned by sha256); tones grouped per voice.
Upstream tests of behaviour changed on purpose are listed, with the reason, in backend/tests/conftest.py.

## Traps already hit

- The graphics engine must come from the same build as the app: the official one has no watermark.
- A voice effect ("deep voice") erases the watermark: `apply_effects` puts it back. Test detection, not only calls.
- On Windows the server process is `voix-studio-server.exe`: main.rs looks for that name; renaming it without
  updating `is_our_server` and nsis/hooks.nsh leaves old servers running.
- The installer and uninstaller are 32-bit: `Get-Process` there cannot see 64-bit paths, use `Win32_Process`.
- NSIS language files must have no BOM (Tauri adds one).
- A small PyTorch model can take 16 s on 12 threads and 0.1 s on one (speakers.py sets one thread).
- `KMP_AFFINITY=disabled` where a tool restricts the CPU cores, or OpenMP aborts.
- Do not put the project or its data under a folder named `data`: backend/config.py looks for that word in paths.
- The interface gets the voice list newest first: sort by name before grouping.
