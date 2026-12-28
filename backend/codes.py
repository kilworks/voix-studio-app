"""Every problem the application can name: its code, what causes it, where to look, how to check, how to repair.

The report for an AI assistant (diagnose.py) and the table of docs/DEBUG_WITH_AI.md come from this list.

To add a code: one entry in CASES. `seen` is a pattern that recognises your message in a log or on the screen; it is not
needed when the key is the name of a text of utils/problems.py, or the code of a `Coded` refusal: the log writes [code]. `look` names "file:function", a test checks that they
exist. Then `python -m backend.codes` writes the table of the document again. A code is never renamed: people paste it.

Only the standard library here: this must still load when the server does not.
"""

import re
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
RUST = "tauri/src-tauri/src/main.rs"
SOUND = "`.\\dev`, then make a sound; a text that starts with \"fail\" makes the engine fail"
LISTEN = "`Get-NetTCPConnection -LocalPort 17831 -State Listen | % { Get-Process -Id $_.OwningProcess }` names nothing but voix-studio-server"
MODELS = "`curl.exe -s http://127.0.0.1:17831/models/status`"
SAY = "make one short sound again"


class Case(NamedTuple):
    cause: str
    look: tuple  # "file" or "file:function", the most likely first
    reproduce: str
    check: str
    repair: str
    seen: str = ""
    tried: bool = False  # True only when somebody did this repair and saw it work



def _refused(cause: str, function: str, repair: str) -> Case:
    """A model or a voice server that was not added: the sentence on the screen already says why."""
    return Case(cause, (f"backend/services/added_models.py:{function}",), "Add the same model again, in Models",
                "The line \"refused with\" of the log", repair)


CASES = {
    # --- the start ---
    "PORT_TAKEN": Case(
        "Another program, or an older Voix Studio server, holds port 17831.",
        (f"{RUST}:start_server", f"{RUST}:find_voicebox_pid_on_port", "backend/server.py"),
        "`python -m http.server 17831 --bind 127.0.0.1`, then open the app", LISTEN,
        "Close the program found by the check, with the person's agreement, then Retry. Changing the port means SERVER_PORT "
        "in main.rs and a new build.",
        r"already in use|10048|only one usage of each socket|could not be stopped"),
    "SERVER_BLOCKED": Case(
        "Windows could not run the server program: file missing, damaged, or removed by an antivirus.",
        (f"{RUST}:start_server", "tauri/src-tauri/tauri.conf.json"),
        "Rename `voix-studio-server.exe` in the installation folder, then open the app",
        "Run `voix-studio-server.exe --version` in the installation folder",
        "Look at the quarantine of the antivirus, then install the same version again: voices and sounds are kept.",
        r"Failed to spawn|Failed to start server|os error (2|5|193|225)\b"),
    "SERVER_CRASHED": Case(
        "The server program ran and did not get ready: it stopped, or it is still starting. The last trace of its log says why.",
        ("backend/server.py", "backend/app.py:_run_startup", "backend/database/session.py:init_db", f"{RUST}:start_server"),
        "`python -m backend.server --port 17831 --data-dir <a copy of the data folder>`",
        "The same command: it must stay open, and `/health` must answer",
        "Repair what the trace names. For a database error, work on a copy of `voicebox.db`.",
        r"Server process ended|Failed to import required modules|Server startup failed|Failed to execute script"),
    "SERVER_SLOW": Case(
        "The server was not ready after 2 minutes: slow disk, antivirus reading every file, or a PC short of memory.",
        (f"{RUST}:start_server", "backend/app.py:_run_startup"),
        "Not reproducible at will", "The dates of the steps in the section Start: which one takes long",
        "Retry once: the second start is faster. Then look at the memory and at the antivirus.",
        r"startup timeout"),
    "SERVER_OFF": Case(
        "The server does not answer and its log ends without an error: the app is closed, or the server was stopped.",
        (f"{RUST}:start_server", "backend/server.py:_start_parent_watchdog"),
        "Close the app", "`curl.exe -s http://127.0.0.1:17831/health`",
        "Open the app again and wait for the end of the start. Then make a new report if it still fails."),
    # --- the models ---
    "MISSING": Case(
        "The model asked for is not on this PC, or its folder of models was moved.",
        ("backend/services/readiness.py:require_speech_model_downloaded", "backend/backends/base.py:is_model_cached"),
        "Ask for a sound with a model that is not downloaded", MODELS,
        "Models, Download, with the person's agreement: it is big. If it was there before, check the folder of the models.",
        r"speech_(not_downloaded|downloading|unavailable)|is not downloaded"),
    "DAMAGED": Case(
        "A file of the model is cut or changed, often after a download that stopped.",
        ("backend/backends/base.py:is_model_cached", "backend/backends/base.py:fetch_files",
         "backend/backends/__init__.py:track_model_download"),
        "Cut a file of a copy of the models folder", "The section Engine and models: \"incomplete\" or an odd size",
        "Models, delete this model, download it again. The voices are not in it."),
    "NETWORK": Case(
        "The download could not reach huggingface.co, or was cut.",
        ("backend/backends/__init__.py:track_model_download", "backend/backends/base.py:hub_error_message"),
        "Cut the network, then download a model", "`curl.exe -sI https://huggingface.co`",
        "Repair the connection, proxy or firewall, then Download again: it goes on where it stopped."),
    "MODEL_REMOVED": Case(
        "The voice or the sound asks for an added model that was removed.",
        ("backend/services/added_models.py:get", "backend/services/profiles.py:own_model"),
        "Remove an added model that a voice uses", MODELS, "Add the model again, or choose another one for this voice."),
    "FOLDER_CHANGED": Case(
        "The folder of an added model moved, or one of its files changed since it was added.",
        ("backend/services/added_models.py:ready", "backend/services/added_models.py:checked_folder"),
        "Rename the folder of an added model", MODELS, "Put the folder back, or remove the model and add it again."),
    "WRONG_MODEL": Case(
        "This model cannot make this kind of voice (copied, ready-made or described).",
        ("backend/services/profiles.py:validate_profile_engine", "backend/services/profiles.py:own_model"),
        "Send `engine` to `/generate` for a voice of another kind", MODELS,
        "Choose another model. In a request, leave `engine` out: the app chooses."),
    # --- the voice servers a person adds ---
    "SERVER_SILENT": Case(
        "The voice server the person added does not answer at its address.",
        ("backend/backends/added_backend.py:SpeechServerBackend", "backend/services/added_models.py:server_address"),
        "Stop that server, then make a sound", "Open the address of that server from this PC",
        "Start that server, or correct its address in Models."),
    "SERVER_REFUSED": Case(
        "The voice server answered with an error: wrong model name, wrong voice, or key refused.",
        ("backend/backends/added_backend.py:SpeechServerBackend",), "Give a wrong model name to that server",
        "The log of that server", "Correct the model name and the voice in Models."),
    "SERVER_SOUND": Case(
        "What the voice server sent is not a sound, or is empty.",
        ("backend/backends/added_backend.py:_read_sound",), "Not reproducible at will",
        "Ask that server for a wav and open it", "Shorter line, wav format on that server, or another model."),
    "SERVER_OTHER_VOICE": Case(
        "The voice server ignored the recording and spoke with a voice of its own.",
        ("backend/backends/added_backend.py:SpeechServerBackend", "backend/services/speakers.py:same_voice"),
        "Use a server that has no voice copy", "Listen to what that server makes",
        "Use a model that copies voices. Do not lower the threshold to hide it."),
    "SERVER_KEY": Case(
        "The voice server asks for a key, or refused the one it was given.",
        ("backend/backends/added_backend.py:SpeechServerBackend", "backend/utils/vault.py"),
        "Add a server that wants a key, without its key", "The log of that server",
        "Remove the server in Models, add it again with the right key. Never ask the person to paste the key in a chat."),
    "SERVER_MOVED": Case(
        "The address of the voice server is not the one its key was typed for, so the key was not sent.",
        ("backend/backends/added_backend.py:SpeechServerBackend", "backend/utils/vault.py"),
        "Change the address of a server that has a key", MODELS,
        "Remove the server in Models, add it again with its key. Do not send the key to the new address by yourself."),
    "KEY_UNREADABLE": Case(
        "Windows did not give back the key kept in its vault.", ("backend/utils/vault.py",),
        "Not reproducible at will", "Windows Credential Manager opens, and still lists the credentials",
        "Remove the server in Models, add it again with its key."),
    "WRONG_LANGUAGE": Case(
        "The added model does not speak the language that was asked.", ("backend/backends/added_backend.py",),
        "Ask for a language that is not in its list", MODELS, "Choose another language, or another model."),
    "VOICE_GONE": Case(
        "The added model does not have the voice that this sound asks for.",
        ("backend/backends/added_backend.py", "backend/services/added_models.py:voices"),
        "Remove a voice of an added model, then make it speak", MODELS, "Choose another voice of this model."),
    "NO_DESCRIPTION": Case(
        "This added model makes a voice from its description, and none was sent.", ("backend/backends/added_backend.py",),
        "Use such a model with a voice that has no description", MODELS, "Choose a described voice."),
    "NOT_COPYING": Case(
        "A recording was sent to an added model that only has its own voices.", ("backend/backends/added_backend.py",),
        "Use such a model with a recorded voice", MODELS, "Choose a model that copies a voice."),
    "SOUND_UNUSABLE": Case(
        "An added model gave an empty sound, or values that are not numbers.", ("backend/backends/added_backend.py:_shape",),
        "Not reproducible at will", SAY, "Shorter line, or another model."),
    # --- adding a model ---
    "model-converted": _refused(
        "The copy was compressed or converted for another program.", "recognise", "Add the original version of the model."),
    "model-unreadable": _refused(
        "A configuration file or the list of weights is damaged, too large or not JSON.", "recognise",
        "Download the files again, or choose another copy of the model."),
    "model-incomplete": _refused(
        "Files that this family of model needs are missing: the message names them.", "recognise",
        "Put the missing files in the folder, or choose a complete copy."),
    "model-runs-code": _refused(
        "The configuration asks to run code that comes with the model.", "recognise",
        "Choose another model. Never allow its code: it is a rule of the application."),
    "model-unsafe-format": _refused(
        "The weights only exist in a format that can run code when it is opened.", "_refuse_format",
        "Look for a safetensors version. Do not add a reader for these files."),
    "model-family-unknown": _refused(
        "No engine of the application reads this family of model.", "_refuse_unknown",
        "Run it in its own voice server and add that server, or write an engine (backend/engines/base.py)."),
    "model-no-voice": _refused(
        "The model says that it has its own voices and names none.", "_qwen", "Choose a copy whose config.json names the voices."),
    "model-lora": _refused(
        "A LoRA only changes another model and cannot speak alone.", "_refuse_unknown",
        "Look for a version merged with its base model, in safetensors."),
    "model-luxtts": _refused(
        "Part of a LuxTTS model only exists in formats that can run code.", "_refuse_unknown", "Run it in its own voice server."),
    "model-tada": _refused(
        "A TADA model needs a file with restricted access, and the application uses no account.", "_refuse_unknown",
        "Run it in its own voice server."),
    "model-gguf": _refused("No engine here reads the GGUF format.", "_refuse_unknown", "Run it in its own voice server."),
    "model-mlx": _refused("MLX is a format for Apple computers.", "_refuse_unknown", "Add the original version of the model."),
    "model-onnx": _refused("No engine here reads a voice model in ONNX.", "_refuse_unknown", "Run it in its own voice server."),
    "model-already-added": _refused("The model is already in the list.", "add", "Use the one in the list."),
    "model-still-stopping": _refused("Its download is still stopping.", "remove", "Wait a moment, then remove it again."),
    "model-in-use": _refused("A sound is being made with it.", "remove", "Wait for the end of the sound, then remove it again."),
    "folder-not-here": _refused("The folder does not exist on this PC.", "inspect_folder", "Choose the folder that holds the files."),
    "hub-address": _refused("This is not the address of a Hugging Face model.", "repo_and_revision", "Type it like author/model."),
    "hub-not-found": _refused("Wrong name, or a private model.", "_hub_json", "Open its page in a browser and copy the address."),
    "hub-silent": _refused(
        "Hugging Face could not be reached, or answered with an error.", "_hub_json",
        "Check the connection, proxy or firewall, then try again."),
    "hub-redirected": _refused(
        "The download was sent to a site that is not Hugging Face, and stopped.", "_only_hub",
        "Look at the proxy or the network filter. Do not add the other site without knowing what it is."),
    "hub-no-version": _refused(
        "Hugging Face gave no fixed version, so the files could change later.", "inspect_hub", "Try again, or choose another copy."),
    "hub-restricted": _refused(
        "The author asks for an account and an agreement, and the application uses no account.", "inspect_hub",
        "The person downloads it with their own account, then adds the folder."),
    "hub-withdrawn": _refused("The model is private or was withdrawn.", "inspect_hub", "Choose another copy."),
    "download-mismatch": _refused(
        "A file arrived with another size or another sha256 than announced.", "_fetch",
        "Download again. If it comes back, look at the antivirus and the proxy."),
    "server-address": _refused("The address of the voice server is not usable.", "server_address", "Type it like http://127.0.0.1:8000"),
    "server-model-name": _refused("No model name was given for the voice server.", "inspect_server", "Type the name that the server uses."),
    "server-no-voice": _refused(
        "The voice server has no voice name and does not copy one.", "inspect_server", "Type a voice of this server, or say that it copies."),
    "key-needs-windows": _refused(
        "A key is only kept in the Windows vault, and this is not Windows.", "checked_key", "Use a server without a key."),
    "key-invalid": _refused("A key has no space and no accent, and is not that long.", "checked_key", "Copy it again from the server."),
    "key-not-kept": _refused("Windows refused to keep the key, so the server was not added.", "add", "Try again, then look at Credential Manager."),
    "key-not-deleted": _refused("Windows refused to delete the key.", "remove", "Try again, then delete it in Credential Manager."),
    "server-not-accepted": Case(
        "The voice server is not on this PC, and the person did not accept that texts and recordings leave it.",
        ("backend/routes/added_models.py:add",), "Add a server of another machine without the box", "The box under the address",
        "The person decides and ticks the box. Never accept for them."),
    # --- the PC ---
    "GPU_MEMORY": Case(
        "The memory of the graphics card is full: a game, another AI program, or a model too big for it.",
        ("backend/backends/__init__.py:_make_room_for", "backend/backends/base.py:empty_device_cache"),
        "Not reproducible at will", "`nvidia-smi`", "Close what uses the card, or choose Qwen3-TTS 0.6B."),
    "MEMORY": Case(
        "Windows has no memory left, or its paging file is too small.",
        ("backend/backends/__init__.py:_make_room_for", "backend/backends/__init__.py:load_engine_model"),
        "Not reproducible at will", "The memory in the section PC",
        "Close other programs, choose Qwen3-TTS 0.6B, let Windows manage the paging file."),
    "DISK": Case(
        "The disk that holds the voices or the models is full.",
        ("backend/config.py:get_data_dir", "backend/utils/audio.py:save_audio"), "Not reproducible at will",
        "The free space in the section PC", "Free some space. Delete no voice and no sound without asking."),
    "FILE": Case(
        "A file is locked by another program, or its folder cannot be written.",
        ("backend/utils/audio.py:save_audio", "backend/config.py:get_data_dir"), "Make the data folder read-only",
        "Write a file by hand in the data folder", "Close the program that holds it, or give back the right to write."),
    "GPU": Case(
        "The graphics card, its driver, or the graphics engine failed.",
        ("backend/backends/base.py:check_cuda_compatibility", "backend/services/accelerator.py:run_self_test",
         "backend/services/gpu_setup.py:nvidia"),
        "Not reproducible at will", "`nvidia-smi`, and `curl.exe -s http://127.0.0.1:17831/health`",
        "Restart the app, then update the driver. Settings, GPU can go back to the processor meanwhile."),
    "GPU_DRIVER_OLD": Case(
        "The NVIDIA driver is older than the one PyTorch needs, so the processor is used.",
        ("backend/hardware_rules.json", "backend/services/gpu_setup.py:rule"),
        "Not reproducible at will", "`nvidia-smi`: its driver, against `driver_below` in hardware_rules.json",
        "Update the driver from nvidia.com, then open the app again.", r"GPU_DRIVER_OLD|NVIDIA driver is too old"),
    "ENGINE_DOWNLOAD_CUT": Case(
        "The download of PyTorch from pytorch.org was cut, or the site refused it.",
        ("backend/services/engine_download.py:fetch", "backend/hardware_rules.json"),
        "Cut the network during the download", "`curl.exe -I` on the `url` of hardware_rules.json",
        "Click the button again when the internet is back: what was received is kept. A proxy or an antivirus can also cut it.",
        r"ENGINE_DOWNLOAD_CUT|connection to pytorch\.org was lost"),
    "ENGINE_FILE_DAMAGED": Case(
        "The PyTorch received is not the expected file: its sha256 differs. It was deleted.",
        ("backend/services/engine_download.py:_install", "backend/hardware_rules.json"),
        "Change `sha256` in hardware_rules.json, then click the button", "The size and `sha256` in hardware_rules.json",
        "Click the button again. If it comes back, a proxy or an antivirus changes the file: use another network.",
        r"ENGINE_FILE_DAMAGED|file received was not the right one"),
    "ENGINE_LIBRARY_MISSING": Case(
        "PyTorch for the card cannot load one of its Windows files (DLL). The line names it.",
        ("backend/services/engine_download.py:_try", "backend/nvidia_torch.py:start"),
        "Rename a DLL in `backends/torch-*/torch/lib` of a copy of the data folder", "Is the file named still in that folder?",
        "File absent: look at the quarantine of the antivirus, then click the button. The first click tries again and deletes the "
        "damaged engine, the next one downloads it. File there: "
        "install the Microsoft Visual C++ Redistributable.", r"ENGINE_LIBRARY_MISSING|files the graphics engine needs are missing"),
    "ENGINE_SEES_NO_CARD": Case(
        "PyTorch loads but finds no card: driver too old, missing, or waiting for a restart of Windows.",
        ("backend/nvidia_torch.py:try_card", "backend/services/gpu_setup.py:use_best_card"),
        "Set `CUDA_VISIBLE_DEVICES=-1`, then click the button", "`nvidia-smi`",
        "Update the driver, restart Windows, then click the button again: nothing is downloaded twice.",
        r"ENGINE_SEES_NO_CARD|engine does not see your card"),
    "ENGINE_START_CRASHED": Case(
        "The server died while it was loading PyTorch for the card, so it is not used any more.",
        ("backend/nvidia_torch.py:start",), "Kill the server while it starts on the card",
        "The Windows event log, Application, at the time of the last start",
        "Click « Try the graphics engine again » once. If it comes back, stay on the processor and update the driver.",
        r"ENGINE_START_CRASHED|graphics engine did not start last time"),
    "ENGINE_FAILED": Case(
        "The trial of PyTorch on the card failed for a cause the app does not know. The line gives the step and the exit code.",
        ("backend/services/engine_download.py:_try", "backend/nvidia_torch.py:try_card"),
        "Not reproducible at will", "`python backend/server.py --try-torch <folder backends/torch-*>`: 0 is a success",
        "Repair what the trace names. The processor makes the voices meanwhile.", r"ENGINE_FAILED|graphics engine did not work here"),
    # --- the sound ---
    "RECORDING": Case(
        "The recording of this voice is missing or cannot be read.",
        ("backend/services/profiles.py:create_voice_prompt_for_profile", "backend/utils/audio.py:validate_reference_audio"),
        "Create a voice without a recording, then make it speak", "`curl.exe -s http://127.0.0.1:17831/profiles/ID/samples`",
        "Add a recording to this voice (docs/FOR_AI_ASSISTANTS.md, part 2)."),
    "UNSTABLE": Case(
        "The model gave noise or endless speech several times in a row.",
        ("backend/utils/audio.py:has_tts_runaway", "backend/utils/chunked_tts.py:generate_chunked"),
        "Not reproducible at will", SAY, "Shorten the line, or try a cleaner recording of the voice."),
    "EMPTY": Case(
        "Nothing is left to say once signs and tags are removed.", ("backend/utils/chunked_tts.py:generate_chunked",),
        "Send a text made of signs only", SAY, "Write words."),
    "TOO_SHORT": Case(
        "This model cannot say such a short text.", ("backend/utils/chunked_tts.py:generate_chunked",),
        "Send one letter", SAY, "Longer line, or another model."),
    "included-voice-not-loaded": Case(
        "An included voice delivered with the installer failed to load (step and alphabetical file number are in the log; its file name is only in server.log, never in the report).",
        ("backend/services/starter_voices.py:load", "backend/services/starter_voices.py:_add"),
        "Damage a .voicebox.zip file in the starter-voices folder, then start the app",
        "`curl.exe -s http://127.0.0.1:17831/starter-voices`",
        "Check disk space and folder permissions, then restart the app: missing included voices are retried automatically. If the file is damaged, install the same version again.",
        r"included-voice-not-loaded"),
    # --- a voice from clips: a known cause keeps its own code, « MEMORY (trials) » on the screen
    "voice-from-clips-failed": Case(
        "A step of « Make a voice from clips » failed for a cause no other entry matches. The line of the log names the step, the component and the free memory.",
        ("backend/clips/work.py:_last", "backend/clips/work.py:_stage", "backend/clips/components.py"),
        "Voices, From clips, with the same kind of files", "Press Try again: it goes on from the step that failed",
        "Repair what the trace names. The components are in backend/clips/components.py, one class per step.",
        r"voice-from-clips-failed"),
    "voice-from-clips-download": Case(
        "What « Make a voice from clips » needs could not be downloaded, for a cause no other entry matches.",
        ("backend/clips/weights.py:_file", "backend/clips/weights.py:_voice"),
        "Voices, From clips, Get what is needed", "The line `voice-from-clips-download` of the log: the file, what was received, the free space",
        "Repair what the trace names, then Try again: what was received is kept, every file is checked.",
        r"voice-from-clips-download"),
    # --- the rest ---
    "REFUSED": Case(
        "The server refused a request. Its reason is in \"What happened\".",
        ("backend/routes", "backend/models.py"), "Send the same request again", "The page `/docs` of the server",
        "Correct the request, or the screen that sends it."),
    "UNKNOWN": Case(
        "Cause unknown: no entry of this table matches. Start from the trace, its last line first.",
        ("backend/utils/problems.py:explain", "backend/services/generation.py:run_generation"), SOUND,
        "Do again what the person was doing",
        "Repair the cause. If others can meet it, add its code to backend/codes.py in the same proposal."),
    "NO_ERROR": Case(
        "Nothing failed since the last start, as far as the logs say.", ("docs/DEBUG_WITH_AI.md",),
        "Ask the person what they did and what they expected", "Do it with them, then make a new report",
        "If the result is only not good (voice, tone, noise), read docs/FOR_AI_ASSISTANTS.md, part 2."),
}

START = ("PORT_TAKEN", "SERVER_SLOW", "SERVER_BLOCKED", "SERVER_CRASHED")
_SEEN = {code: re.compile(case.seen, re.IGNORECASE) for code, case in CASES.items() if case.seen}


def recognise(text: str) -> str:
    """The code of an error, from its message or its whole trace."""
    named = [code for code in re.findall(r"\[([\w-]+)\]", text) if code in CASES]
    if named:
        return named[-1]  # written by utils/problems.py, the last one is what the person saw
    for code, pattern in _SEEN.items():
        if pattern.search(text):
            return code
    try:
        from .utils import problems
    except Exception:  # the report must come out even when a library is missing
        return "UNKNOWN"
    shown = next((line.strip() for line in text.splitlines() if line.strip() in problems.TEXTS), None)
    return problems.name_of(shown or problems.explain(text))


def repair(case: Case) -> str:
    return case.repair if case.tried else f"{case.repair} (not tried)"


def table() -> str:
    rows = ["| Code | Cause | File and function | Check | Repair |", "|---|---|---|---|---|"]
    for code, case in CASES.items():
        cells = (f"`{code}`", case.cause, "<br>".join(f"`{place}`" for place in case.look), case.check, repair(case))
        rows.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    return "\n".join(rows)


def main():
    page = ROOT / "docs/DEBUG_WITH_AI.md"
    text = page.read_text(encoding="utf-8")
    start, end = "<!-- codes -->\n", "<!-- end of codes -->"
    before, rest = text.split(start)
    page.write_text(before + start + table() + "\n" + end + rest.split(end)[1], encoding="utf-8", newline="\n")
    print(f"{len(CASES)} codes written in {page.name}")


if __name__ == "__main__":
    sys.exit(main())
