# Voix Studio

A Windows desktop app that makes a voice say a typed English text, for a game team. Modified copy of
[Voicebox](https://github.com/jamiepine/voicebox) 0.7.3 (MIT). Everything runs on the person's own PC.

## Rules that are not negotiable

- A voice is added only with the consent of the person; creating or importing one asks for it. Keep that.
  The included voices are the only ones that come without asking: VOICES.md says who agreed, and to what.
- Every generated sound keeps the Perth watermark and the "Synthetic voice" notice. Speech comes out of
  `generate_chunked` (backend/utils/chunked_tts.py): never make speech around it.
- No real voice, no real person's name, no audio clip in the repository, the tests or the screenshots.
  One exception: the names in VOICES.md. The voice files themselves stay out of git, `*.voicebox.zip` is ignored.
- Nothing is contacted unless the person asks for a download. Model weights must be allowed in a sold game.
- No model that runs code: safetensors or onnx weights, no `pickle`, no `trust_remote_code`.
- If a request goes against one of these rules, say so and stop there.

Adding voices for a person, by the screen or the API, and the rules for assistants: docs/FOR_AI_ASSISTANTS.md.

The project is public and open to contributions: CONTRIBUTING.md says how a change is proposed, ARCHITECTURE.md shows
the whole on one page. Texts, comments and commit messages are in English.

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
| how a long text is split | backend/utils/chunked_tts.py |
| voice effects (presets) | backend/utils/effects.py |
| main screen: voice, line, tone, timbre, sound | app/src/components/MainEditor/MainEditor.tsx, app/src/components/Studio/, app/src/stores/studioStore.ts |
| first start: the three steps, and their only download: the voices, then the graphics engine when the card can use it (what is advised for the PC: `recommend_tier` in backend/services/setup.py; the restart on the card: `useCardRestart` in app/src/lib/hooks/useGpuSetup.ts) | app/src/components/SetupWizard/ |
| timbre: range of each slider, presets (rerun backend.tests.test_timbre: the watermark must stay detected) | backend/utils/effects.py, app/src/lib/timbre.ts |
| what a person reads when something fails, error report and codes (raw messages go to the log and report only) | backend/utils/problems.py, backend/diagnose.py, backend/codes.py, docs/DEBUG_WITH_AI.md |
| "Debug with AI": the panel; the report without the server and the folder for Claude Code | app/src/components/DebugWithAi/DebugWithAi.tsx, app/src/lib/debugWithAi.ts; tauri/src-tauri/src/debug_with_ai.rs |
| listening to a sound with an effect, without writing anything | app/src/lib/listen.ts |
| example lines (none is recorded: Play makes the sound with the chosen voice, once) | app/src/lib/exampleLines.json |
| colours and fonts, the look of the public page (green is what is chosen, acts or plays; Archivo Black for titles and names; `on-accent` on a green surface, or the focus ring vanishes) | app/src/index.css |
| screen texts (English only, whatever Windows says) | app/src/i18n/locales/en/translation.json |
| which card gets the graphics engine, and the advised model | backend/hardware_rules.json (one table; an installer that needs it takes a copy, checked with `check_gpu_pack.py --table`) |
| download of PyTorch for NVIDIA cards (address, size, sha256) | backend/hardware_rules.json (`packs`), backend/services/engine_download.py, backend/nvidia_torch.py |
| graphics card detection and pack | backend/services/gpu_setup.py, app/src/components/ServerTab/GpuSetupCard.tsx |
| a voice from several clips: a step that needs a model (its shape, which one is used) | backend/clips/steps.py |
| a voice from several clips: a component, its weights (fixed version, size, sha256, licence), their download | backend/clips/components.py, networks.py, weights.py, legal/VOICE_FROM_CLIPS.md |
| a voice from several clips: thresholds, choice of the parts, verdict (measured in another project of ours, for ECAPA prints) | backend/clips/rules.py |
| a voice from several clips: the work, its folder, going on after a stop, time left | backend/clips/work.py, backend/routes/voice_from_clips.py |
| a voice from several clips: the recordings tried, the voice model that says the test lines | backend/clips/voice.py |
| a voice from several clips: the screen (no technical word there), its texts | app/src/components/ClipsVoice/ClipsVoiceTab.tsx, app/src/lib/api/clips.ts, `clipsVoice` in the locale |
| voices delivered with the application: loaded once, never twice, never back once deleted | backend/services/starter_voices.py, scripts/starter_voices.py, VOICES.md |
| installer, uninstaller | tauri/src-tauri/tauri.conf.json, tauri/src-tauri/nsis/ |

**Other weights for the voice model**: `VOICE_MODELS` in backend/tuning.py. The download and the loading follow
from it. The names *shown* (« Qwen 1.7B ») are written apart, in the model configs of
backend/backends/__init__.py, app/src/lib/constants/engines.ts,
app/src/components/GameLines/GameLinesTab.tsx, app/src/components/ServerSettings/ModelManagement.tsx (its
description) and app/src/lib/hooks/useRestoreActiveTasks.tsx: change them only if the new weights are another
model to the person using it. The ids « 1.7B » and « 0.6B » are internal names of the large and small model:
keep them whatever the weights (the API and the tests use them). The size is `size_mb` in backend/backends/__init__.py and
nowhere else in the code: the bytes `fetch_files` downloads, read on Hugging Face, in MB of 1,000,000 bytes. The Mac backend (mlx_backend.py) has its own
repositories and is not shipped.
**A new engine** (another family of model) is one file, `backend/engines/<name>.py`, with `class Engine(VoiceEngine)`: its
name, what it can do (`copy`, `voices` or `design`), its licence, `load` and `speak`. Add its class to `ENGINES` in
backend/engines/__init__.py and nothing else: the screens, the voices, the game lines and the API read that list. Its id,
`added-<can>-<file name>`, is computed. The app puts the watermark, the engine never does. backend/engines/base.py says the
rest. The older engines (backend/backends/) keep their own form.

**Models added by the person** (Models, « Add a model »): backend/services/added_models.py reads and keeps them,
backend/backends/added_backend.py makes them speak, app/src/components/ModelsTab/ shows them. Another accepted family is
recognised in `recognise`, from its file names and configuration. What cannot come in is named in `_refuse_unknown`, with what
to do; docs/content/docs/overview/adding-models.mdx is the page for people. Change both together.

## Install, run, check

To change the screens, the server or an engine without a voice model: `.\dev` (elsewhere `uv run scripts/dev.py`)
opens the app with stand-in engines, `.\dev check` runs everything a proposal must pass. scripts/dev.py says what is
replaced. The browser address is http://localhost:5183, the server is on 17841, the data in tmp/dev.

To make it speak for real:

Needs Python 3.12, [uv](https://docs.astral.sh/uv/), [bun](https://bun.sh), git, ffmpeg; Rust only to build the app.

```
uv venv venv --python 3.12
uv pip install -p venv torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cpu
uv pip install -p venv -r backend/requirements.txt pytest pytest-asyncio pyinstaller
uv pip install -p venv --no-deps -r backend/requirements-nodeps.txt
bun install

venv/Scripts/python -m uvicorn backend.main:app --port 17831   # server
bun run dev:web                                                 # interface in a browser

venv/Scripts/python scripts/check.py          # quick, no card, no voice
venv/Scripts/python scripts/check.py --full   # everything, with a sound the script makes itself
```

`--full` runs `bun install`'s result: run that once before. A voice is not made sad or angry by a setting: a tone
is a separate voice profile « Name (tone) » recorded in that tone. Biome (`bunx @biomejs/biome`) is not part of
the check: upstream files already carry format warnings.

## Building the Windows installer

Commit first (the script refuses a modified tree, the sources handed over must be the ones compiled), then,
with a second venv holding `torch==2.11.0+cu128 torchaudio==2.11.0+cu128` (`--index-url
https://download.pytorch.org/whl/cu128`; the build refuses another version, see Traps) and pyinstaller
in both: `python scripts/build_windows.py --gpu-python ... --cpu-python ... --gpl-sources ... --out ... --models <downloaded models>`
(the options are described at the top of the script). It makes the installer, the graphics
engine in pieces under 1.9 GB (GitHub's file limit), the licences and the sources of the commit.

`--starter-voices <folder>` puts the included voices in the installer, and beside it `Voix.Studio_starter-voices.zip`
and `starter-voices.sha256.txt`. Without it the build works and the application starts without a voice. Check a
finished installer (7-Zip needed): `python scripts/starter_voices.py installer <setup.exe> starter-voices.sha256.txt`.

The engines and the application are built side by side (`--jobs`: 1, 2 or 4 by default, according to the memory), each
with its log in `<work>/logs`. scripts/parallel_build.py does it, scripts/test_parallel_build.py tries it with
stand-ins in seconds. Under 2 GB of free memory the build stops, final model check included, and never starts again
by itself. A build that fails, its final check included, leaves --out as it was: it is replaced only at the end, and
only the files listed in its `voix-studio-delivery.json`. Nothing compiled may depend on the graphics pack: its
sha256 is in `gpu_pack.json`, which the
installer puts next to the programs and which backend/pack_pin.py and main.rs read. The installer uses zlib: what it
holds is already compressed, lzma took ten times longer for the same size.

## How this differs from Voicebox

Own name, port (17831), server name and data folder (never touches an installed Voicebox); game lines screen;
watermark and consent; English only (backend/tests/test_english.py fails on French); offline unless a download is asked for; published GPU
downloads off; on a click, the application fetches the official PyTorch from pytorch.org, pinned by sha256, and the packaged
server uses it instead of its own (a team build may still bring its pack); tones grouped per voice;
one dark look (no theme choice).
Upstream tests of behaviour changed on purpose are listed, with the reason, in backend/tests/conftest.py.

## Traps already hit

- Voicebox's published graphics engine has no watermark: never use it. The downloaded PyTorch is only the computing
  library, the watermark stays in our code.
- The packaged torch (scripts/cpu-torch.txt) and the downloaded ones (`packs`) must be the same release, or the server
  mixes two versions. Changing one means changing address, size and sha256 of the others (a test checks the release).
- Nothing may import torch before `nvidia_torch.start` in backend/server.py: a process cannot swap it afterwards.
- NVIDIA's files must not be published by us (their terms and the GPL parts of the server exclude each other).
- The table and the delivered engine must agree, or an RTX 50 downloads 3 GB for nothing: the build stops on
  `scripts/check_gpu_pack.py`. Run it too on any copy of the table (`--table`) before an installer goes out.
- No torch wheel covers every NVIDIA card: cu126 goes from GTX 900 to RTX 40, 2.11.0+cu128 from GTX 16 to RTX 50, and
  2.7.1+cu128, which would cover both, is under the security floor (2.10). Check with `torch.cuda.get_arch_list()`.
- torch 2.16 has no `torch.jit.script`: Kokoro does not load with it. Both engines stay on 2.11.0 for that reason.
- When the card fails in the middle of a sentence, `on_card_or_processor` (backend/services/generation.py) does it
  again on the processor. New code that makes speech must load the model and the voice prompt inside it.
- Several NVIDIA cards: `use_best_card` (backend/services/gpu_setup.py) sets `CUDA_VISIBLE_DEVICES` at startup, before
  anything touches CUDA. A `torch.cuda` call at import time would undo it.
- A voice effect (« deep voice ») erases the watermark: `apply_effects` puts it back. Test detection, not only calls.
- On Windows the server process is `voix-studio-server.exe`: main.rs looks for that name; renaming it without
  updating `is_our_server` and nsis/hooks.nsh leaves old servers running.
- The installer and uninstaller are 32-bit: `Get-Process` there cannot see 64-bit paths, use `Win32_Process`.
- NSIS language files must have no BOM (Tauri adds one).
- Tauri loses the drive of an absolute path in `bundle.resources`: only paths relative to src-tauri work.
- A small PyTorch model can take 16 s on 12 threads and 0.1 s on one (speakers.py sets one thread).
- `KMP_AFFINITY=disabled` where a tool restricts the CPU cores, or OpenMP aborts.
- The interface gets the voice list newest first: sort by name before grouping.
- A timbre (« voice effect » on screen) is a new version of the finished sound (`PUT /generations/{id}/timbre`): nothing
  is spoken again, and the versions before stay. Only a choice made by hand on that sound may do it: listening goes
  through `listen`, which plays an existing version or an unsaved preview.
- A sound shows its own voice and effect, never those of the selection: other screens change the selected voice too
  (`studioStore.asked` says what was chosen by hand, and for which voice).
- No voice is ever chosen for the person: none chosen, or the one chosen deleted, and Generate says so. An engine with its
  own voices refuses a recorded one. The model of a sound: what the request asks, else the one advised by the
  voice file, else the engine of the voice, else the one for the card. `own_model` (backend/services/profiles.py) is the only
  place for it: the screen reads `own_engine` and `own_model_size` in the profile, and sends no engine it did not choose.
  Both sides are tested on app/src/lib/voiceModelCases.json.
- Which model speaks is decided by `chooseModel` (app/src/lib/voiceModel.ts) only, from what is known at that moment: picked
  by hand, else advised by the voice, else advised for the card, and an advised size that is not on the PC gives way to
  the other size of the same engine. On a card too small for 1.7B, only the hand picks it. Never copy the result in a store or a form: the voices, the card and the list of models
  arrive in any order, and a copy greyed Generate for good. A game line follows it with its own
  voice (`chooseLineModel`), and the server takes the model sent for each voice as it is. Only the choice made by hand is kept (`uiStore.pickedModel`).
- A sound cancelled while it is saved leaves no file and no version: `_saved` lets the thread end, then `versions.undo`.
  A new take cancelled gives the sound back as « completed » with the takes before (`history.update_generation_status`).
- « angry » and « laugh » are no longer offered (`OLD_TONES`) but are still read: their takes stay in the projects and the ZIP.
- `transformers` changes torch for the whole process while it loads a model: a second loading, or a model speaking
  beside it, broke every later sound until a restart (« unsupported scalarType »). Whatever loads, unloads or computes goes
  through backend/utils/model_lock.py (`load_alone`, `run_alone`, `alone`), in a thread, never on the event loop.
- A download never holds that lock: `track_model_download` fetches the files first (`fetch_files`, one model at a time, its
  own lock), then loads from the disk. An effect and the watermark wait for the lock: call them in a thread, never on
  the event loop. A new engine that reads a second repository names it in `aux_hf_repo_ids`, or its loading fails offline.
- Cancelling a task does not stop its thread: Qwen goes through `run_stoppable` (backend/backends/base.py). The other
  engines, and a loading already started, finish behind, and the next sound waits for them.
- The key of a voice server is in the Windows vault (backend/utils/vault.py) and nowhere else, with the
  address it was typed for: it is never sent to another one. It comes in a header
  (`X-Server-Key`), because FastAPI repeats a refused body in its answer.
- The id of an added model comes from where it is (repository, folder, address and model name), never from chance: removed
  then added again, its voices speak again.
- Every refusal has a stable code, and one list explains them all, backend/codes.py: the name of the text in
  backend/utils/problems.py for a failure, `Refused("code", "text")` for a model that cannot be added. It goes in the
  `X-Error-Code` header and in the error report. A text may change, a code never.
  `Failure(TEXT, "detail")` adds what the report needs (expected, found, file, size, port), never a key, a text or a name.
- An added model is never trusted: safetensors only, known file names only, fixed version, no code from the repository, no
  token. Turbo opens a `conds.pt` by itself: `_turbo` prevents it. Removing one deletes only what the app downloaded.
- A voice server may ignore the recording it is sent and speak with a voice of its own: each recording is tried on one
  sentence and compared (`speakers.same_voice`) before its first sound.
- Included voices are noted tone by tone, as soon as each is loaded. « included-voice-not-loaded » in the error report
  gives the step and the number of the file in alphabetical order; its name is only in the journal, never in the report.
- A browser opens 6 connections per server at most: progress is followed for 2 sounds at a time, the rest is asked.
