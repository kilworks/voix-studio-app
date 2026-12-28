# Repair Voix Studio, for an AI assistant

A person says "it does not work" and gives you a report. You find the cause and repair it on their PC, with them. Nobody
else will: this project has no personal support. The rules of [FOR_AI_ASSISTANTS.md](FOR_AI_ASSISTANTS.md), part 8, hold here too.

## 1. Get the report

- **From the app:** "Debug with AI", next to an error or in Settings, General. It shows the report, then copies or saves it.
- **By yourself, on the PC**, server running or not:

| Copy | Command |
|---|---|
| Installed | `voix-studio-server.exe --diagnose`, in the installation folder (often `%LOCALAPPDATA%\Voix Studio`) |
| Sources, anything that ran last | `python -m backend.diagnose` (any Python 3.9 or newer, no library needed) |
| Sources, the app started by `.\dev` | `python -m backend.diagnose --port 17841` |

It gives a code, the likely cause, the files to open, a way to see the problem again and a way to check. The names of voices,
the lines, the user name, the paths and the keys are taken out. Do not ask for them unless you need them, and never send them.

## 2. Find the cause

1. Take the line of the code in the table below. The code is a first guess made from a message: the trace is worth more.
2. Read the section Start: the first step "not seen" is where it stopped.
3. Read the code **at the commit of the report**, not the newest one:
   `git clone https://github.com/kilworks/voix-studio-app`, then `git checkout COMMIT`. An installer is built before its code
   is made public, so Git may not know that commit: take the tag of the version instead, `git checkout v0.8.0` for 0.8.0.
4. See the problem again before you change anything. After the repair, do the same thing again. If you could not do one of the
   two, say so.

<!-- codes -->
| Code | Cause | File and function | Check | Repair |
|---|---|---|---|---|
| `PORT_TAKEN` | Another program, or an older Voix Studio server, holds port 17831. | `tauri/src-tauri/src/main.rs:start_server`<br>`tauri/src-tauri/src/main.rs:find_voicebox_pid_on_port`<br>`backend/server.py` | `Get-NetTCPConnection -LocalPort 17831 -State Listen \| % { Get-Process -Id $_.OwningProcess }` names nothing but voix-studio-server | Close the program found by the check, with the person's agreement, then Retry. Changing the port means SERVER_PORT in main.rs and a new build. (not tried) |
| `SERVER_BLOCKED` | Windows could not run the server program: file missing, damaged, or removed by an antivirus. | `tauri/src-tauri/src/main.rs:start_server`<br>`tauri/src-tauri/tauri.conf.json` | Run `voix-studio-server.exe --version` in the installation folder | Look at the quarantine of the antivirus, then install the same version again: voices and sounds are kept. (not tried) |
| `SERVER_CRASHED` | The server program ran and did not get ready: it stopped, or it is still starting. The last trace of its log says why. | `backend/server.py`<br>`backend/app.py:_run_startup`<br>`backend/database/session.py:init_db`<br>`tauri/src-tauri/src/main.rs:start_server` | The same command: it must stay open, and `/health` must answer | Repair what the trace names. For a database error, work on a copy of `voicebox.db`. (not tried) |
| `SERVER_SLOW` | The server was not ready after 2 minutes: slow disk, antivirus reading every file, or a PC short of memory. | `tauri/src-tauri/src/main.rs:start_server`<br>`backend/app.py:_run_startup` | The dates of the steps in the section Start: which one takes long | Retry once: the second start is faster. Then look at the memory and at the antivirus. (not tried) |
| `SERVER_OFF` | The server does not answer and its log ends without an error: the app is closed, or the server was stopped. | `tauri/src-tauri/src/main.rs:start_server`<br>`backend/server.py:_start_parent_watchdog` | `curl.exe -s http://127.0.0.1:17831/health` | Open the app again and wait for the end of the start. Then make a new report if it still fails. (not tried) |
| `MISSING` | The model asked for is not on this PC, or its folder of models was moved. | `backend/services/readiness.py:require_speech_model_downloaded`<br>`backend/backends/base.py:is_model_cached` | `curl.exe -s http://127.0.0.1:17831/models/status` | Models, Download, with the person's agreement: it is big. If it was there before, check the folder of the models. (not tried) |
| `DAMAGED` | A file of the model is cut or changed, often after a download that stopped. | `backend/backends/base.py:is_model_cached`<br>`backend/backends/base.py:fetch_files`<br>`backend/backends/__init__.py:track_model_download` | The section Engine and models: "incomplete" or an odd size | Models, delete this model, download it again. The voices are not in it. (not tried) |
| `NETWORK` | The download could not reach huggingface.co, or was cut. | `backend/backends/__init__.py:track_model_download`<br>`backend/backends/base.py:hub_error_message` | `curl.exe -sI https://huggingface.co` | Repair the connection, proxy or firewall, then Download again: it goes on where it stopped. (not tried) |
| `MODEL_REMOVED` | The voice or the sound asks for an added model that was removed. | `backend/services/added_models.py:get`<br>`backend/services/profiles.py:own_model` | `curl.exe -s http://127.0.0.1:17831/models/status` | Add the model again, or choose another one for this voice. (not tried) |
| `FOLDER_CHANGED` | The folder of an added model moved, or one of its files changed since it was added. | `backend/services/added_models.py:ready`<br>`backend/services/added_models.py:checked_folder` | `curl.exe -s http://127.0.0.1:17831/models/status` | Put the folder back, or remove the model and add it again. (not tried) |
| `WRONG_MODEL` | This model cannot make this kind of voice (copied, ready-made or described). | `backend/services/profiles.py:validate_profile_engine`<br>`backend/services/profiles.py:own_model` | `curl.exe -s http://127.0.0.1:17831/models/status` | Choose another model. In a request, leave `engine` out: the app chooses. (not tried) |
| `SERVER_SILENT` | The voice server the person added does not answer at its address. | `backend/backends/added_backend.py:SpeechServerBackend`<br>`backend/services/added_models.py:server_address` | Open the address of that server from this PC | Start that server, or correct its address in Models. (not tried) |
| `SERVER_REFUSED` | The voice server answered with an error: wrong model name, wrong voice, or key refused. | `backend/backends/added_backend.py:SpeechServerBackend` | The log of that server | Correct the model name and the voice in Models. (not tried) |
| `SERVER_SOUND` | What the voice server sent is not a sound, or is empty. | `backend/backends/added_backend.py:_read_sound` | Ask that server for a wav and open it | Shorter line, wav format on that server, or another model. (not tried) |
| `SERVER_OTHER_VOICE` | The voice server ignored the recording and spoke with a voice of its own. | `backend/backends/added_backend.py:SpeechServerBackend`<br>`backend/services/speakers.py:same_voice` | Listen to what that server makes | Use a model that copies voices. Do not lower the threshold to hide it. (not tried) |
| `SERVER_KEY` | The voice server asks for a key, or refused the one it was given. | `backend/backends/added_backend.py:SpeechServerBackend`<br>`backend/utils/vault.py` | The log of that server | Remove the server in Models, add it again with the right key. Never ask the person to paste the key in a chat. (not tried) |
| `SERVER_MOVED` | The address of the voice server is not the one its key was typed for, so the key was not sent. | `backend/backends/added_backend.py:SpeechServerBackend`<br>`backend/utils/vault.py` | `curl.exe -s http://127.0.0.1:17831/models/status` | Remove the server in Models, add it again with its key. Do not send the key to the new address by yourself. (not tried) |
| `KEY_UNREADABLE` | Windows did not give back the key kept in its vault. | `backend/utils/vault.py` | Windows Credential Manager opens, and still lists the credentials | Remove the server in Models, add it again with its key. (not tried) |
| `WRONG_LANGUAGE` | The added model does not speak the language that was asked. | `backend/backends/added_backend.py` | `curl.exe -s http://127.0.0.1:17831/models/status` | Choose another language, or another model. (not tried) |
| `VOICE_GONE` | The added model does not have the voice that this sound asks for. | `backend/backends/added_backend.py`<br>`backend/services/added_models.py:voices` | `curl.exe -s http://127.0.0.1:17831/models/status` | Choose another voice of this model. (not tried) |
| `NO_DESCRIPTION` | This added model makes a voice from its description, and none was sent. | `backend/backends/added_backend.py` | `curl.exe -s http://127.0.0.1:17831/models/status` | Choose a described voice. (not tried) |
| `NOT_COPYING` | A recording was sent to an added model that only has its own voices. | `backend/backends/added_backend.py` | `curl.exe -s http://127.0.0.1:17831/models/status` | Choose a model that copies a voice. (not tried) |
| `SOUND_UNUSABLE` | An added model gave an empty sound, or values that are not numbers. | `backend/backends/added_backend.py:_shape` | make one short sound again | Shorter line, or another model. (not tried) |
| `model-converted` | The copy was compressed or converted for another program. | `backend/services/added_models.py:recognise` | The line "refused with" of the log | Add the original version of the model. (not tried) |
| `model-unreadable` | A configuration file or the list of weights is damaged, too large or not JSON. | `backend/services/added_models.py:recognise` | The line "refused with" of the log | Download the files again, or choose another copy of the model. (not tried) |
| `model-incomplete` | Files that this family of model needs are missing: the message names them. | `backend/services/added_models.py:recognise` | The line "refused with" of the log | Put the missing files in the folder, or choose a complete copy. (not tried) |
| `model-runs-code` | The configuration asks to run code that comes with the model. | `backend/services/added_models.py:recognise` | The line "refused with" of the log | Choose another model. Never allow its code: it is a rule of the application. (not tried) |
| `model-unsafe-format` | The weights only exist in a format that can run code when it is opened. | `backend/services/added_models.py:_refuse_format` | The line "refused with" of the log | Look for a safetensors version. Do not add a reader for these files. (not tried) |
| `model-family-unknown` | No engine of the application reads this family of model. | `backend/services/added_models.py:_refuse_unknown` | The line "refused with" of the log | Run it in its own voice server and add that server, or write an engine (backend/engines/base.py). (not tried) |
| `model-no-voice` | The model says that it has its own voices and names none. | `backend/services/added_models.py:_qwen` | The line "refused with" of the log | Choose a copy whose config.json names the voices. (not tried) |
| `model-lora` | A LoRA only changes another model and cannot speak alone. | `backend/services/added_models.py:_refuse_unknown` | The line "refused with" of the log | Look for a version merged with its base model, in safetensors. (not tried) |
| `model-luxtts` | Part of a LuxTTS model only exists in formats that can run code. | `backend/services/added_models.py:_refuse_unknown` | The line "refused with" of the log | Run it in its own voice server. (not tried) |
| `model-tada` | A TADA model needs a file with restricted access, and the application uses no account. | `backend/services/added_models.py:_refuse_unknown` | The line "refused with" of the log | Run it in its own voice server. (not tried) |
| `model-gguf` | No engine here reads the GGUF format. | `backend/services/added_models.py:_refuse_unknown` | The line "refused with" of the log | Run it in its own voice server. (not tried) |
| `model-mlx` | MLX is a format for Apple computers. | `backend/services/added_models.py:_refuse_unknown` | The line "refused with" of the log | Add the original version of the model. (not tried) |
| `model-onnx` | No engine here reads a voice model in ONNX. | `backend/services/added_models.py:_refuse_unknown` | The line "refused with" of the log | Run it in its own voice server. (not tried) |
| `model-already-added` | The model is already in the list. | `backend/services/added_models.py:add` | The line "refused with" of the log | Use the one in the list. (not tried) |
| `model-still-stopping` | Its download is still stopping. | `backend/services/added_models.py:remove` | The line "refused with" of the log | Wait a moment, then remove it again. (not tried) |
| `model-in-use` | A sound is being made with it. | `backend/services/added_models.py:remove` | The line "refused with" of the log | Wait for the end of the sound, then remove it again. (not tried) |
| `folder-not-here` | The folder does not exist on this PC. | `backend/services/added_models.py:inspect_folder` | The line "refused with" of the log | Choose the folder that holds the files. (not tried) |
| `hub-address` | This is not the address of a Hugging Face model. | `backend/services/added_models.py:repo_and_revision` | The line "refused with" of the log | Type it like author/model. (not tried) |
| `hub-not-found` | Wrong name, or a private model. | `backend/services/added_models.py:_hub_json` | The line "refused with" of the log | Open its page in a browser and copy the address. (not tried) |
| `hub-silent` | Hugging Face could not be reached, or answered with an error. | `backend/services/added_models.py:_hub_json` | The line "refused with" of the log | Check the connection, proxy or firewall, then try again. (not tried) |
| `hub-redirected` | The download was sent to a site that is not Hugging Face, and stopped. | `backend/services/added_models.py:_only_hub` | The line "refused with" of the log | Look at the proxy or the network filter. Do not add the other site without knowing what it is. (not tried) |
| `hub-no-version` | Hugging Face gave no fixed version, so the files could change later. | `backend/services/added_models.py:inspect_hub` | The line "refused with" of the log | Try again, or choose another copy. (not tried) |
| `hub-restricted` | The author asks for an account and an agreement, and the application uses no account. | `backend/services/added_models.py:inspect_hub` | The line "refused with" of the log | The person downloads it with their own account, then adds the folder. (not tried) |
| `hub-withdrawn` | The model is private or was withdrawn. | `backend/services/added_models.py:inspect_hub` | The line "refused with" of the log | Choose another copy. (not tried) |
| `download-mismatch` | A file arrived with another size or another sha256 than announced. | `backend/services/added_models.py:_fetch` | The line "refused with" of the log | Download again. If it comes back, look at the antivirus and the proxy. (not tried) |
| `server-address` | The address of the voice server is not usable. | `backend/services/added_models.py:server_address` | The line "refused with" of the log | Type it like http://127.0.0.1:8000 (not tried) |
| `server-model-name` | No model name was given for the voice server. | `backend/services/added_models.py:inspect_server` | The line "refused with" of the log | Type the name that the server uses. (not tried) |
| `server-no-voice` | The voice server has no voice name and does not copy one. | `backend/services/added_models.py:inspect_server` | The line "refused with" of the log | Type a voice of this server, or say that it copies. (not tried) |
| `key-needs-windows` | A key is only kept in the Windows vault, and this is not Windows. | `backend/services/added_models.py:checked_key` | The line "refused with" of the log | Use a server without a key. (not tried) |
| `key-invalid` | A key has no space and no accent, and is not that long. | `backend/services/added_models.py:checked_key` | The line "refused with" of the log | Copy it again from the server. (not tried) |
| `key-not-kept` | Windows refused to keep the key, so the server was not added. | `backend/services/added_models.py:add` | The line "refused with" of the log | Try again, then look at Credential Manager. (not tried) |
| `key-not-deleted` | Windows refused to delete the key. | `backend/services/added_models.py:remove` | The line "refused with" of the log | Try again, then delete it in Credential Manager. (not tried) |
| `server-not-accepted` | The voice server is not on this PC, and the person did not accept that texts and recordings leave it. | `backend/routes/added_models.py:add` | The box under the address | The person decides and ticks the box. Never accept for them. (not tried) |
| `GPU_MEMORY` | The memory of the graphics card is full: a game, another AI program, or a model too big for it. | `backend/backends/__init__.py:_make_room_for`<br>`backend/backends/base.py:empty_device_cache` | `nvidia-smi` | Close what uses the card, or choose Qwen3-TTS 0.6B. (not tried) |
| `MEMORY` | Windows has no memory left, or its paging file is too small. | `backend/backends/__init__.py:_make_room_for`<br>`backend/backends/__init__.py:load_engine_model` | The memory in the section PC | Close other programs, choose Qwen3-TTS 0.6B, let Windows manage the paging file. (not tried) |
| `DISK` | The disk that holds the voices or the models is full. | `backend/config.py:get_data_dir`<br>`backend/utils/audio.py:save_audio` | The free space in the section PC | Free some space. Delete no voice and no sound without asking. (not tried) |
| `FILE` | A file is locked by another program, or its folder cannot be written. | `backend/utils/audio.py:save_audio`<br>`backend/config.py:get_data_dir` | Write a file by hand in the data folder | Close the program that holds it, or give back the right to write. (not tried) |
| `GPU` | The graphics card, its driver, or the graphics engine failed. | `backend/backends/base.py:check_cuda_compatibility`<br>`backend/services/accelerator.py:run_self_test`<br>`backend/services/gpu_setup.py:nvidia` | `nvidia-smi`, and `curl.exe -s http://127.0.0.1:17831/health` | Restart the app, then update the driver. Settings, GPU can go back to the processor meanwhile. (not tried) |
| `GPU_DRIVER_OLD` | The NVIDIA driver is older than the one PyTorch needs, so the processor is used. | `backend/hardware_rules.json`<br>`backend/services/gpu_setup.py:rule` | `nvidia-smi`: its driver, against `driver_below` in hardware_rules.json | Update the driver from nvidia.com, then open the app again. (not tried) |
| `ENGINE_DOWNLOAD_CUT` | The download of PyTorch from pytorch.org was cut, or the site refused it. | `backend/services/engine_download.py:fetch`<br>`backend/hardware_rules.json` | `curl.exe -I` on the `url` of hardware_rules.json | Click the button again when the internet is back: what was received is kept. A proxy or an antivirus can also cut it. (not tried) |
| `ENGINE_FILE_DAMAGED` | The PyTorch received is not the expected file: its sha256 differs. It was deleted. | `backend/services/engine_download.py:_install`<br>`backend/hardware_rules.json` | The size and `sha256` in hardware_rules.json | Click the button again. If it comes back, a proxy or an antivirus changes the file: use another network. (not tried) |
| `ENGINE_LIBRARY_MISSING` | PyTorch for the card cannot load one of its Windows files (DLL). The line names it. | `backend/services/engine_download.py:_try`<br>`backend/nvidia_torch.py:start` | Is the file named still in that folder? | File absent: look at the quarantine of the antivirus, then click the button. The first click tries again and deletes the damaged engine, the next one downloads it. File there: install the Microsoft Visual C++ Redistributable. (not tried) |
| `ENGINE_SEES_NO_CARD` | PyTorch loads but finds no card: driver too old, missing, or waiting for a restart of Windows. | `backend/nvidia_torch.py:try_card`<br>`backend/services/gpu_setup.py:use_best_card` | `nvidia-smi` | Update the driver, restart Windows, then click the button again: nothing is downloaded twice. (not tried) |
| `ENGINE_START_CRASHED` | The server died while it was loading PyTorch for the card, so it is not used any more. | `backend/nvidia_torch.py:start` | The Windows event log, Application, at the time of the last start | Click « Try the graphics engine again » once. If it comes back, stay on the processor and update the driver. (not tried) |
| `ENGINE_FAILED` | The trial of PyTorch on the card failed for a cause the app does not know. The line gives the step and the exit code. | `backend/services/engine_download.py:_try`<br>`backend/nvidia_torch.py:try_card` | `python backend/server.py --try-torch <folder backends/torch-*>`: 0 is a success | Repair what the trace names. The processor makes the voices meanwhile. (not tried) |
| `RECORDING` | The recording of this voice is missing or cannot be read. | `backend/services/profiles.py:create_voice_prompt_for_profile`<br>`backend/utils/audio.py:validate_reference_audio` | `curl.exe -s http://127.0.0.1:17831/profiles/ID/samples` | Add a recording to this voice (docs/FOR_AI_ASSISTANTS.md, part 2). (not tried) |
| `UNSTABLE` | The model gave noise or endless speech several times in a row. | `backend/utils/audio.py:has_tts_runaway`<br>`backend/utils/chunked_tts.py:generate_chunked` | make one short sound again | Shorten the line, or try a cleaner recording of the voice. (not tried) |
| `EMPTY` | Nothing is left to say once signs and tags are removed. | `backend/utils/chunked_tts.py:generate_chunked` | make one short sound again | Write words. (not tried) |
| `TOO_SHORT` | This model cannot say such a short text. | `backend/utils/chunked_tts.py:generate_chunked` | make one short sound again | Longer line, or another model. (not tried) |
| `included-voice-not-loaded` | An included voice delivered with the installer failed to load (step and alphabetical file number are in the log; its file name is only in server.log, never in the report). | `backend/services/starter_voices.py:load`<br>`backend/services/starter_voices.py:_add` | `curl.exe -s http://127.0.0.1:17831/starter-voices` | Check disk space and folder permissions, then restart the app: missing included voices are retried automatically. If the file is damaged, install the same version again. (not tried) |
| `voice-from-clips-failed` | A step of « Make a voice from clips » failed for a cause no other entry matches. The line of the log names the step, the component and the free memory. | `backend/clips/work.py:_last`<br>`backend/clips/work.py:_stage`<br>`backend/clips/components.py` | Press Try again: it goes on from the step that failed | Repair what the trace names. The components are in backend/clips/components.py, one class per step. (not tried) |
| `voice-from-clips-download` | What « Make a voice from clips » needs could not be downloaded, for a cause no other entry matches. | `backend/clips/weights.py:_file`<br>`backend/clips/weights.py:_voice` | The line `voice-from-clips-download` of the log: the file, what was received, the free space | Repair what the trace names, then Try again: what was received is kept, every file is checked. (not tried) |
| `REFUSED` | The server refused a request. Its reason is in "What happened". | `backend/routes`<br>`backend/models.py` | The page `/docs` of the server | Correct the request, or the screen that sends it. (not tried) |
| `UNKNOWN` | Cause unknown: no entry of this table matches. Start from the trace, its last line first. | `backend/utils/problems.py:explain`<br>`backend/services/generation.py:run_generation` | Do again what the person was doing | Repair the cause. If others can meet it, add its code to backend/codes.py in the same proposal. (not tried) |
| `NO_ERROR` | Nothing failed since the last start, as far as the logs say. | `docs/DEBUG_WITH_AI.md` | Do it with them, then make a new report | If the result is only not good (voice, tone, noise), read docs/FOR_AI_ASSISTANTS.md, part 2. (not tried) |
<!-- end of codes -->

A code that is missing here is in `backend/codes.py` of a newer version.

## 3. How it holds together

```
window (Tauri, Rust)        tauri/src-tauri/src/main.rs    starts the server, waits for it, shows the screens
  screens (React)           app/src                        talk to the server on http://127.0.0.1:17831
server (Python, FastAPI)    backend/routes, services       one queue: one sound at a time
  engines                   backend/backends, engines      load a model, speak
  watermark                 backend/utils/chunked_tts.py   put on every sound, never removed
```

| What | Where, for an installed copy |
|---|---|
| Voices, sounds, projects | `%APPDATA%\studio.voix.desktop`: `voicebox.db`, `profiles`, `generations` |
| Log of the server | `logs\server.log` in that folder (the one before: `server.old.log`) |
| Log of the window, the start above all | `logs\window.log` in that folder (when written by the desktop window) |
| Models | the folder named in the report, by default `%USERPROFILE%\.cache\huggingface\hub` |
| Graphics engine | `backends` in the data folder |

From the sources started by `.\dev`, the data and the logs are in `tmp\dev`. The logs hold private things: read them on the
PC, do not paste them anywhere.

## 4. Run it from the sources

[CONTRIBUTING.md](../CONTRIBUTING.md), "Set up": `.\dev` for the app with engines that hum, no model needed. To make it speak
for real, or start the server on a copy of the person's data: [CLAUDE.md](../CLAUDE.md), "Install, run, check".

## 5. Repair without losing a voice

1. Close the app, then copy the whole data folder somewhere else. Nothing else before that.
2. Try the light things first: restart the app, free memory or disk, download a damaged model again. Models are not voices:
   deleting one loses nothing but the time of the download.
3. Installing the same version again keeps the data folder. The uninstaller asks before it deletes it: answer no.
4. Never edit `voicebox.db` in place. Work on the copy, start a server on it, check, then put it back with the app closed.
5. A repair in the code works only from the sources, or in a new build. An installed copy cannot be edited: until then, look
   for a way around for the person, and say that it is one.

## 6. When the repair can help everybody

Offer the person to propose it on https://github.com/kilworks/voix-studio-app. They decide; you send nothing by yourself.

- **You repaired it:** a pull request, as [CONTRIBUTING.md](../CONTRIBUTING.md) says. Small, with a test that fails without it,
  what you tried and what you did not. If the cause had no code, add it to `backend/codes.py`. Put the report in it: it is
  already cleaned, but let the person read it first, because everybody will.
- **You did not:** an issue, only then, with the report, what you tried and what each try gave.
- **A security problem, or a voice used without agreement:** never in public, see [SECURITY.md](../SECURITY.md).
