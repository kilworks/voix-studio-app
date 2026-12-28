# Architecture

Three parts. The desktop shell (Rust, Tauri) opens a window and starts the server. The server (Python, FastAPI) holds
the voices, the queue and the engines, and answers on this PC only, port 17831. The screens (React) call the server.
`dev` leaves the shell out: the screens run in your browser, the server has stand-in engines.

## From a text to a sound

```
screen (app/src)
  -> POST /generate            backend/routes/generations.py
  -> queue, one at a time      backend/services/task_queue.py, generation.py
  -> generate_chunked          backend/utils/chunked_tts.py    cuts long texts, calls the engine, adds the watermark
       -> engine               backend/engines/<name>.py       text and voice in, raw sound out
  -> save_audio                backend/utils/audio.py          writes the WAV with the "Synthetic voice" notice
```

An engine never writes a file and never puts the watermark. There is one way out for speech, `generate_chunked`: keep it
the only one.

## Where to change what

| To change | Look in |
|---|---|
| a voice engine | `backend/engines/`, one file each. The older engines are in `backend/backends/` |
| a setting: limits, thresholds, model weights, tones | `backend/tuning.py` |
| a text on the screen | `app/src/i18n/locales/en/translation.json` |
| what a person reads when something fails, error report and codes | `backend/utils/problems.py`, `backend/diagnose.py`, `backend/codes.py`, `docs/DEBUG_WITH_AI.md` |
| a screen | `app/src/components/`: `MainEditor`, `GameLines`, `VoicesTab`, `ModelsTab`, `StoriesTab` |
| colours and fonts | `app/src/index.css` |
| the table of game lines, its import and export | `backend/services/game_lines.py` |
| what is stored, voices and sounds | `backend/database/`, `backend/services/profiles.py`, `versions.py` |
| the watermark and the notice (never weaker) | `backend/utils/synthetic.py` |
| the window, starting and stopping the server | `tauri/src-tauri/src/main.rs` |
| the installer | `tauri/src-tauri/tauri.conf.json`, `tauri/src-tauri/nsis/`, `scripts/build_windows.py` |
| the checks | `scripts/check.py`, `scripts/check_leaks.py`, `backend/tests/`, `.github/workflows/` |

[CLAUDE.md](CLAUDE.md) goes further, for a person as well as for an assistant: finer rows, and the traps already hit.

## What surprises people

- One model computes at a time, behind a lock (`backend/utils/model_lock.py`): two at once broke every later sound.
- Downloads happen before that lock, never while a model loads.
- Tests that fail in the original Voicebox, or that this copy changed on purpose, are listed in
  `backend/tests/conftest.py` with the reason. Any other red test is a real one.
- "Voicebox" is still in many internal names. That is on purpose: it keeps its updates easy to bring in.
