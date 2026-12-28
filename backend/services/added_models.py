"""Voice models added by the person: a Hugging Face model, a folder of this PC, or a voice server they already run.

Each one is one more entry of the model registry (``backends.get_tts_model_configs``), with an engine of its own named
``added-<copy|voices|design>-...``. The middle word says how the model gets its voice; the screen reads it too
(app/src/lib/addedModels.ts).

Nothing here runs code from a model: only the file names listed below are taken, weights in safetensors only, and a
configuration that asks for its own code is refused.
"""

import hashlib
import ipaddress
import json
import logging
import os
import re
import shutil
import threading
import uuid
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit

import httpx

from .. import config
from ..utils import vault
from ..utils.problems import FOLDER_CHANGED, MODEL_REMOVED, Coded, Failure

logger = logging.getLogger(__name__)

PREFIX = "added-"
KEY_LIMIT = 1000  # with the address, less than what Windows keeps
HUB = "https://huggingface.co"
DOWNLOADS = "voix-studio-added"  # folder beside the other models: what the app may delete is in it, nothing else
JSON_LIMIT = 20_000_000
CHUNK = 1 << 20

QWEN, TURBO, KOKORO = "Qwen3-TTS", "Chatterbox Turbo", "Kokoro"
CHATTERBOX, MULTILINGUAL = "Chatterbox", "Chatterbox Multilingual"
ACCEPTED = "Qwen3-TTS, Chatterbox, Chatterbox Multilingual, Chatterbox Turbo and Kokoro, fine-tuned versions included"
# What to do with a model that cannot come in: docs/content/docs/overview/adding-models.mdx, and the dialog says it too
ELSEWHERE = "Run it in its own voice server, then add it under « Voice server »."
OTHERWISE = "If there is none, run it in its own voice server, then add it under « Voice server »."
# Formats that can run code when they are opened
CODE_FORMATS = (".bin", ".pt", ".pth", ".pkl", ".pickle", ".ckpt", ".joblib", ".npy", ".npz", ".h5", ".keras")

# The only names ever read or downloaded, so no path of a repository is trusted
TEXT_FILES = {
    "config.json", "configuration.json", "generation_config.json", "preprocessor_config.json", "processor_config.json",
    "tokenizer_config.json", "tokenizer.json", "vocab.json", "merges.txt", "special_tokens_map.json",
    "added_tokens.json", "chat_template.json", "chat_template.jinja",
}
INDEX = "model.safetensors.index.json"
SHARD = re.compile(r"model-\d{5}-of-\d{5}\.safetensors")
QWEN_NEEDS = {
    "config.json", "generation_config.json", "tokenizer_config.json",
    "speech_tokenizer/config.json", "speech_tokenizer/preprocessor_config.json", "speech_tokenizer/model.safetensors",
}
TURBO_NEEDS = {
    "t3_turbo_v1.safetensors", "s3gen_meanflow.safetensors", "ve.safetensors",
    "tokenizer_config.json", "vocab.json", "merges.txt",
}
CHATTERBOX_NEEDS = {"t3_cfg.safetensors", "s3gen.safetensors", "ve.safetensors", "tokenizer.json"}
MULTILINGUAL_NEEDS = {
    "t3_mtl23ls_v2.safetensors", "s3gen.safetensors", "ve.safetensors", "grapheme_mtl_merged_expanded_v1.json",
}
KOKORO_WEIGHTS = re.compile(r"(kokoro[\w.-]{0,60}|model)\.safetensors", re.ASCII)
KOKORO_VOICE = re.compile(r"voices/([A-Za-z0-9_-]{1,60})\.safetensors")
KOKORO_LANGUAGES = {"a": "en", "b": "en", "e": "es", "f": "fr", "h": "hi", "i": "it", "j": "ja", "p": "pt", "z": "zh"}
QWEN_KINDS = {  # tts_model_type in config.json -> (how it gets its voice, engine)
    "base": ("copy", "qwen"),
    "custom_voice": ("voices", "qwen_custom_voice"),
    "voice_design": ("design", "qwen_voice_design"),
}


class Refused(Coded):
    """Why a model is not added, in a sentence for the person."""


# --- the list ---------------------------------------------------------------------------------------------------

_lock = threading.Lock()


def _file() -> Path:
    return config.get_data_dir() / "added_models.json"


def entries() -> list[dict]:
    """The engines written in backend/engines, then the models added by the person."""
    from ..engines import entries as written

    return written() + _listed()


def _listed() -> list[dict]:
    try:
        listed = json.loads(_file().read_text(encoding="utf-8"))["models"]
        # what the app downloaded follows the models folder when the person moves it
        return [{**e, "folder": download_folder(e["id"])} if e["source"] == "hub" else e for e in listed]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError):
        logger.exception("the list of added models cannot be read")
        return []


def download_folder(engine: str) -> str:
    from huggingface_hub import constants

    return str(Path(constants.HF_HUB_CACHE).resolve() / DOWNLOADS / engine)


def _change(work: Callable[[list[dict]], list[dict]]) -> None:
    with _lock:
        target = _file()
        known = _listed()
        if not known and target.exists():
            shutil.copy2(target, target.with_suffix(".old.json"))  # unreadable or empty: never lost in silence
        target.parent.mkdir(parents=True, exist_ok=True)
        draft = target.with_suffix(".tmp")
        draft.write_text(json.dumps({"models": work(known)}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(draft, target)


def is_added(engine: Optional[str]) -> bool:
    return bool(engine) and engine.startswith(PREFIX)


def get(engine: Optional[str]) -> Optional[dict]:
    return next((e for e in entries() if e["id"] == engine), None) if is_added(engine) else None


def can(engine: Optional[str], what: str) -> bool:
    """« copy », « voices » or « design »."""
    return is_added(engine) and engine.startswith(f"{PREFIX}{what}-")


def missing_reason(engine: Optional[str]) -> Optional[str]:
    return MODEL_REMOVED if is_added(engine) and get(engine) is None else None


def voices(engine: str) -> list[str]:
    return (get(engine) or {}).get("voices", [])


def voice_language(entry: dict, voice: str) -> str:
    """Kokoro writes it in the first letter of the name of a voice."""
    return KOKORO_LANGUAGES.get(voice[:1], "en") if entry["engine"] == "kokoro" else "en"


def commercial_use(licence: Optional[str]) -> Optional[bool]:
    name = (licence or "").lower()
    if re.search(r"(^|-)nc(-|$)|non-?commercial", name):
        return False
    return True if name in ("apache-2.0", "mit", "bsd-2-clause", "bsd-3-clause", "cc-by-4.0", "cc0-1.0") else None


def reads_tone(entry: dict) -> bool:
    return entry.get("instruct") or entry["engine"] in ("qwen_custom_voice", "qwen_voice_design", "server")


def configs() -> list:
    """The added models as entries of the registry."""
    from ..backends import LANGUAGE_CODE_TO_NAME, ModelConfig

    return [
        ModelConfig(
            model_name=e["id"],
            display_name=e["name"],
            engine=e["id"],
            hf_repo_id=e.get("repo", ""),
            licence=e.get("licence") or "",
            size_mb=e.get("size_mb", 0),
            needs_trim=e.get("family") in (TURBO, CHATTERBOX, MULTILINGUAL),
            supports_instruct=reads_tone(e),
            languages=[c for c in e.get("languages", []) if c in LANGUAGE_CODE_TO_NAME] or ["en"],
            added=e,
        )
        for e in entries()
    ]


# --- recognising a model ----------------------------------------------------------------------------------------


def recognise(files: dict[str, int], read: Callable[[str], dict], tags=()) -> dict:
    """The family of a model from its file names and configuration, or ``Refused``. Opens no weights."""
    if "t3_turbo_v1.safetensors" in files:
        _refuse_converted(read("config.json") if "config.json" in files else {}, tags)
        needs, wanted = TURBO_NEEDS, TURBO_NEEDS | (TEXT_FILES & files.keys())
        found = {"family": TURBO, "can": "copy", "engine": "chatterbox_turbo", "voices": [], "languages": ["en"]}
    elif "t3_mtl23ls_v2.safetensors" in files or "t3_cfg.safetensors" in files:
        _refuse_converted(read("config.json") if "config.json" in files else {}, tags)
        several = "t3_mtl23ls_v2.safetensors" in files
        needs = wanted = MULTILINGUAL_NEEDS if several else CHATTERBOX_NEEDS
        found = {"family": MULTILINGUAL if several else CHATTERBOX, "can": "copy", "voices": [],
                 "engine": "chatterbox" if several else "chatterbox_english",
                 "languages": _multilingual_languages() if several else ["en"]}
    elif "config.json" in files and {"istftnet", "plbert", "vocab"} <= (settings := read("config.json")).keys():
        _refuse_converted(settings, tags)
        weights = [name for name in files if KOKORO_WEIGHTS.fullmatch(name)]
        names = sorted(match[1] for name in files if (match := KOKORO_VOICE.fullmatch(name)))[:500]
        if len(weights) != 1 or not names:
            if any(name.endswith((".pth", ".pt")) for name in files):
                _refuse_format()
            raise Refused("model-incomplete", "This Kokoro model is not complete: it needs one safetensors file of weights, and its voices in safetensors.")
        needs = wanted = {"config.json", *weights, *(f"voices/{name}.safetensors" for name in names)}
        found = {"family": KOKORO, "can": "voices", "engine": "kokoro", "voices": names,
                 "languages": list(dict.fromkeys(KOKORO_LANGUAGES.get(name[0], "en") for name in names))}
    elif "config.json" in files and settings.get("model_type") == "qwen3_tts":
        found = _qwen(settings)
        _refuse_converted(settings, tags)
        weights = {"model.safetensors"}
        if INDEX in files and "model.safetensors" not in files:
            shards = set((read(INDEX).get("weight_map") or {}).values())
            if not shards or not all(isinstance(s, str) and SHARD.fullmatch(s) for s in shards):
                raise Refused("model-unreadable", "The list of weights of this model cannot be read.")
            weights = {INDEX, *shards}
        needs = QWEN_NEEDS | weights
        if "tokenizer.json" not in files:
            needs = needs | {"vocab.json", "merges.txt"}
        names = TEXT_FILES | {f"speech_tokenizer/{name}" for name in TEXT_FILES}
        wanted = needs | (names & files.keys())
    else:
        _refuse_unknown(files, read, tags)

    absent = sorted(needs - files.keys())
    if absent:
        if any(name.endswith(".safetensors") for name in absent) and any(n.lower().endswith(CODE_FORMATS) for n in files):
            _refuse_format()
        raise Refused("model-incomplete", f"This {found['family']} model is not complete. Missing: {', '.join(absent[:4])}.")
    for name in sorted(wanted):
        if name.endswith("config.json") and _asks_for_code(read(name)):
            raise Refused("model-runs-code", "This model asks to run its own code. Voix Studio never runs code from a model.")
    chosen = {name: files[name] for name in sorted(wanted)}
    return {**found, "files": chosen, "size_mb": max(1, round(sum(chosen.values()) / 1e6))}


def _multilingual_languages() -> list[str]:
    from ..backends import get_tts_languages

    # Chinese needs a dictionary that the engine fetches from github.com: it is never loaded for an added model
    return [code for code in get_tts_languages("chatterbox") if code != "zh"]


def _refuse_converted(settings: dict, tags=()) -> None:
    if {"mlx", "gguf"} & set(tags) or settings.keys() & {"quantization", "quantization_config"}:
        raise Refused("model-converted", f"This copy was compressed or converted for another program. Choose its original version. {OTHERWISE}")


def _asks_for_code(value) -> bool:
    if isinstance(value, dict):
        return "auto_map" in value or any(map(_asks_for_code, value.values()))
    return isinstance(value, list) and any(map(_asks_for_code, value))


def _qwen(settings: dict) -> dict:
    from ..backends import LANGUAGE_CODE_TO_NAME

    kind = QWEN_KINDS.get(settings.get("tts_model_type"))
    if not kind or settings.get("tokenizer_type") != "qwen3_tts_tokenizer_12hz":
        raise Refused("model-family-unknown", f"This version of {QWEN} is not known. Voix Studio reads: {ACCEPTED}. {ELSEWHERE}")
    talker = settings.get("talker_config") or {}
    names = [str(name)[:100] for name in (talker.get("spk_id") or {})][:500]
    if kind[0] == "voices" and not names:
        raise Refused("model-no-voice", "This model says it has its own voices, but names none.")
    codes = {name: code for code, name in LANGUAGE_CODE_TO_NAME.items()}
    languages = [codes.get(n, n) for n in (talker.get("codec_language_id") or {}) if "dialect" not in n]
    return {"family": QWEN, "can": kind[0], "engine": kind[1], "voices": names if kind[0] == "voices" else [],
            "languages": languages}


def _refuse_format():
    raise Refused(
        "model-unsafe-format",
        "The weights of this model only come as .bin, .pt, .pth or .pkl files. Opening such a file can run hidden code, "
        f"so Voix Studio reads safetensors only. Look for a safetensors version of it. {OTHERWISE}"
    )


def _refuse_unknown(files, read: Callable[[str], dict], tags):
    """Say what this model is when it is a known case, why it cannot come in, and what to do."""
    names = {name.lower() for name in files}
    if any(name.rsplit("/", 1)[-1].startswith("adapter_") for name in names) or {"lora", "peft"} & set(tags):
        raise Refused(
            "model-lora",
            "This is a LoRA: a small change to another model, which cannot speak alone. Look for a version already merged "
            f"with its base model, in safetensors. {OTHERWISE}"
        )
    if "vocoder/vocos.bin" in names or {"fm_decoder.onnx", "text_encoder.onnx"} <= names:
        raise Refused(
            "model-luxtts",
            "This is a LuxTTS model. Part of it only exists as .bin and .pt files, which can run hidden code when they are "
            f"opened, so it cannot be added. {ELSEWHERE}"
        )
    settings = read("config.json") if "config.json" in files else {}
    if "TadaForCausalLM" in (settings.get("architectures") or ()):
        raise Refused(
            "model-tada",
            "This is a TADA model. It needs a file of a Meta model with restricted access, and Voix Studio uses no "
            f"account, so it cannot be added. {ELSEWHERE}"
        )
    if any(name.endswith(".gguf") for name in names):
        raise Refused("model-gguf", f"This model is in GGUF, a format for llama.cpp programs that no engine here reads. {ELSEWHERE}")
    if "mlx" in tags or any(name.endswith(".npz") for name in names):
        raise Refused("model-mlx", f"This model is in MLX, a format for Apple computers. Look for its original version. {OTHERWISE}")
    if any(name.endswith(".onnx") for name in names) and not any(name.endswith(".safetensors") for name in names):
        raise Refused("model-onnx", f"This model is in ONNX, and no engine here reads a voice model in that format. {ELSEWHERE}")
    safe = any(name.lower().endswith((".safetensors", ".onnx")) for name in files)
    if not safe and any(name.lower().endswith(CODE_FORMATS) for name in files):
        _refuse_format()
    raise Refused("model-family-unknown", f"This family of model is not known. Voix Studio reads: {ACCEPTED}. {ELSEWHERE}")


# --- a folder of this PC ----------------------------------------------------------------------------------------


def _folder_files(folder: Path) -> dict[str, int]:
    return {
        path.relative_to(folder).as_posix(): path.stat().st_size
        for place in (folder, folder / "speech_tokenizer", folder / "voices", folder / "vocoder") if place.is_dir()
        for path in place.iterdir() if path.is_file()
    }


def _folder_json(folder: Path) -> Callable[[str], dict]:
    def read(name: str) -> dict:
        path = folder / name
        try:
            if path.stat().st_size > JSON_LIMIT:
                raise ValueError("too large")
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as error:
            raise Refused("model-unreadable", f"The file {name} of this model cannot be read.") from error
        if not isinstance(data, dict):
            raise Refused("model-unreadable", f"The file {name} of this model cannot be read.")
        return data

    return read


def inspect_folder(text: str) -> dict:
    text = text.strip().strip('"')
    folder = Path(text)
    if text.startswith(("\\\\", "//")) or not folder.is_absolute() or not folder.is_dir():
        raise Refused("folder-not-here", "This folder is not on this PC. Choose the folder that holds the files of the model.")
    folder = folder.resolve()
    if any(e.get("folder") == str(folder) for e in entries()):
        raise Refused("model-already-added", "This model is already in your list.")
    found = recognise(_folder_files(folder), _folder_json(folder))
    try:
        card = (folder / "README.md").read_text(encoding="utf-8", errors="replace")[:20_000]
    except OSError:
        card = ""
    head = re.match(r"---\r?\n(.*?)\r?\n---", card, re.DOTALL)
    licence = re.search(r"^license:[ \t]*[\"']?([\w.+-]+)", head[1] if head else "", re.MULTILINE)
    name = licence[1].lower() if licence else None
    link = f"https://choosealicense.com/licenses/{name}/" if commercial_use(name) else None
    return {**found, "source": "folder", "name": folder.name[:80] or QWEN, "folder": str(folder),
            "licence": licence[1] if licence else None, "licence_url": link}


def checked_folder(engine: str) -> str:
    """The folder to load, looked at again: its files can have changed since it was added."""
    entry = get(engine)
    if entry is None:
        raise ValueError(MODEL_REMOVED)
    folder = Path(entry["folder"])
    if changed := _changed(entry):
        raise Failure(FOLDER_CHANGED, f"{entry['engine']}, {changed}")
    try:
        same = entry["source"] == "app" or recognise(_folder_files(folder), _folder_json(folder))["engine"] == entry["engine"]
    except Refused as error:
        raise Failure(FOLDER_CHANGED, f"{entry['engine']}, no longer recognised: {error.code}, {error.detail}") from error
    if not same:
        raise Failure(FOLDER_CHANGED, f"{entry['engine']} when it was added, the files are now of another engine")
    return str(folder)


def ready(entry: dict) -> bool:
    """Every file is there with its size. A voice server, or an engine that needs none, has no file."""
    return not _changed(entry)


def _changed(entry: dict) -> str:
    """The first file that is not as it was when the model was added, « » when all are."""
    for name, size in (entry.get("files") or {}).items():
        try:
            found = (Path(entry["folder"]) / name).stat().st_size
        except OSError as error:
            return f"{name}: {size} bytes expected, {type(error).__name__}"
        if found != size:
            return f"{name}: {size} bytes expected, {found} found"
    return ""


# --- Hugging Face -----------------------------------------------------------------------------------------------


def _only_hub(request: httpx.Request) -> None:
    """Called for each request, redirections included."""
    host = request.url.host
    if request.url.scheme != "https" or not (host in ("huggingface.co", "hf.co") or host.endswith((".huggingface.co", ".hf.co"))):
        raise Refused("hub-redirected", "Hugging Face sent the download to another site. Nothing was taken from it.")


def _hub_client() -> httpx.Client:
    # no token is ever sent, not even one kept on this PC
    return httpx.Client(follow_redirects=True, timeout=30, event_hooks={"request": [_only_hub]})


def _hub_json(client: httpx.Client, url: str) -> dict:
    try:
        with client.stream("GET", url) as answer:
            if answer.status_code in (401, 403, 404):
                raise Refused("hub-not-found", "Hugging Face does not show this model: the name is wrong, or it is private.",
                              f"answer {answer.status_code}")
            answer.raise_for_status()
            body = b""
            for piece in answer.iter_bytes(CHUNK):
                body += piece
                if len(body) > JSON_LIMIT:
                    raise Refused("model-unreadable", "A file of this model is too large to be read.")
        data = json.loads(body)
    except httpx.HTTPError as error:
        raise Refused("hub-silent", "Hugging Face did not answer. Check the internet connection, then try again.") from error
    except (ValueError, RecursionError) as error:
        if isinstance(error, Refused):
            raise
        raise Refused("model-unreadable", "A file of this model cannot be read.") from error
    if not isinstance(data, dict):
        raise Refused("model-unreadable", "A file of this model cannot be read.")
    return data


_REPO = re.compile(
    r"(?:(?:https?://)?(?:www\.)?(?:huggingface\.co|hf\.co)/)?"
    r"([A-Za-z0-9][\w.-]{0,95})/([A-Za-z0-9][\w.-]{0,95}?)(?:/(?:tree|blob|resolve)/([\w.-]{1,100})(?:/[^?#]*)?)?/?(?:[?#].*)?",
    re.ASCII,
)


def repo_and_revision(text: str) -> tuple[str, str]:
    match = _REPO.fullmatch(text.strip())
    if not match or match[1] in ("datasets", "spaces", "huggingface.co", "hf.co") or ".." in text:
        raise Refused("hub-address", "Type the address of a Hugging Face model, or its name, like author/model.")
    return f"{match[1]}/{match[2]}", match[3] or "main"


def inspect_hub(text: str, revision: Optional[str] = None) -> dict:
    """Read the card and the file list of a model. Downloads no weights."""
    from ..backends import get_tts_model_configs

    repo, asked = repo_and_revision(text)
    with _hub_client() as client:
        card = _hub_json(client, f"{HUB}/api/models/{repo}/revision/{revision or asked}?blobs=true")
        repo, commit = str(card.get("id") or repo), str(card.get("sha") or "")
        if not re.fullmatch(r"[0-9a-f]{40}", commit) or repo_and_revision(repo)[0] != repo:
            raise Refused("hub-no-version", "Hugging Face gave no fixed version for this model.")
        if card.get("gated"):
            raise Refused(
                "hub-restricted",
                "Access to this model is restricted: its author asks for an account and an agreement. "
                "Voix Studio uses no account. Accept the agreement on its page with your own account, download the "
                "files yourself, then add them under « Folder on this PC »."
            )
        if card.get("private") or card.get("disabled"):
            raise Refused("hub-withdrawn", "This model is private or was withdrawn by Hugging Face.")
        for known in get_tts_model_configs():
            if known.hf_repo_id == repo:
                raise Refused("model-already-added", f"This model is already in your list, as « {known.display_name} ».")
        listed = {s["rfilename"]: s for s in card.get("siblings") or [] if isinstance(s.get("size"), int)}
        found = recognise(
            {name: s["size"] for name, s in listed.items()},
            lambda name: _hub_json(client, f"{HUB}/{repo}/resolve/{commit}/{name}"),
            card.get("tags") or (),
        )
    about = card.get("cardData") or {}
    licence = about.get("license")
    licence = ", ".join(map(str, licence)) if isinstance(licence, list) else licence
    if licence == "other":
        licence = about.get("license_name") or licence
    link = about.get("license_link")
    if not (isinstance(link, str) and link.startswith("https://")):
        own = next((name for name in listed if re.fullmatch(r"licen[cs]e(\.\w+)?", name, re.IGNORECASE)), "README.md")
        link = f"{HUB}/{repo}/blob/{commit}/{own}"
    languages = about.get("language")
    languages = [languages] if isinstance(languages, str) else languages
    if found["family"] in (TURBO, CHATTERBOX) and isinstance(languages, list):
        found["languages"] = [str(code)[:20] for code in languages][:60] or ["en"]
    if found["family"] == MULTILINGUAL and isinstance(languages, list):
        found["languages"] = [code for code in found["languages"] if code in languages] or found["languages"]
    return {**found, "source": "hub", "name": repo.split("/")[1][:80], "repo": repo, "revision": commit,
            "licence": str(licence)[:80] if licence else None, "licence_url": link,
            "sha256": {n: listed[n]["lfs"]["sha256"] for n in found["files"] if (listed[n].get("lfs") or {}).get("sha256")}}


# --- a voice server ---------------------------------------------------------------------------------------------


def server_address(text: str) -> tuple[str, bool]:
    """(address up to /v1, whether it is another machine than this PC)."""
    text = text.strip()
    if "://" not in text:
        text = f"http://{text}"
    try:
        parts = urlsplit(text)
        host, port = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or parts.scheme not in ("http", "https") or parts.username or parts.password or parts.query or parts.fragment \
            or not re.fullmatch(r"[A-Za-z0-9.:-]+", host):
        raise Refused("server-address", "Type the address of the server, like http://127.0.0.1:8000")
    path = parts.path.rstrip("/").removesuffix("/audio/speech").rstrip("/")
    path = path if path.endswith("/v1") else f"{path}/v1"
    try:
        here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = host.lower() == "localhost"
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}{f':{port}' if port else ''}{path}", not here


def inspect_server(address: str, model: str, names: str, copies: bool, title: str = "") -> dict:
    base, leaves = server_address(address)
    model = model.strip()
    listed = list(dict.fromkeys(name.strip()[:100] for name in names.split(",") if name.strip()))[:200]
    if not model:
        raise Refused("server-model-name", "Type the name of the model, as the server knows it.")
    if not listed and not copies:
        raise Refused("server-no-voice", "Type at least one voice of this server, or say that it can copy a voice.")
    return {"source": "server", "family": "Voice server", "can": "copy" if copies else "voices", "engine": "server",
            "name": (title.strip() or model)[:80], "address": base, "model": model[:200], "voices": listed,
            "leaves_pc": leaves, "languages": [], "size_mb": 0, "licence": None, "licence_url": None}


# --- adding, downloading, removing ------------------------------------------------------------------------------


def checked_key(key: str) -> str:
    """A key as it can go in a request. The sentence never repeats it."""
    key = key.strip()
    if key and not vault.available():
        raise Refused("key-needs-windows", "A key can only be kept safely on Windows. This server cannot be added here.")
    if len(key) > KEY_LIMIT or not re.fullmatch(r"[!-~]*", key):
        raise Refused("key-invalid", "This is not a key: a key has no space and no accent. Copy it again from the server.")
    return key


def _id(found: dict) -> str:
    """The same for the same model, whatever name was typed: removed then added again, its voices speak again."""
    place = {"hub": found.get("repo"), "folder": os.path.normcase(found.get("folder") or ""),
             "server": f"{found.get('address')} {found.get('model')}"}[found["source"]]
    name = found["model"] if found["source"] == "server" else found["name"]
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20].strip("-") or "model"
    mark = hashlib.sha256(f"{found['source']} {place}".encode()).hexdigest()[:6]
    return f"{PREFIX}{found['can']}-{slug}-{mark}"


def add(found: dict, key: str = "") -> dict:
    entry = {**found, "id": _id(found)}
    if entry["source"] == "hub":
        entry["folder"] = download_folder(entry["id"])
    if key:
        entry["has_key"] = True  # the key itself is in the vault of Windows, nowhere else
    kept = False

    def with_it(known):
        nonlocal kept
        if any(e["id"] == entry["id"] for e in known):  # before the vault: the key of the one on the list stays
            raise Refused("model-already-added", "This model is already in your list.")
        if key:
            try:
                vault.keep(entry["id"], entry["address"], key)
            except OSError as error:
                raise Refused("key-not-kept", "Windows could not keep the key, so the server was not added. Try again.") from error
            kept = True
        return [*known, entry]

    try:
        _change(with_it)
    except Exception:
        if kept:
            vault.forget(entry["id"])  # no server on the list, no key left behind
        raise
    if entry["source"] == "hub":  # files left by a list that was lost can be of another version
        shutil.rmtree(entry["folder"], ignore_errors=True)
    return entry


class _Cancelled(Exception):
    pass


_running: dict[str, tuple[threading.Event, threading.Event]] = {}  # id -> (asked to stop, over)


def stopping(engine: str) -> bool:
    return engine in _running and _running[engine][0].is_set()


def cancel(engine: str) -> None:
    if engine in _running:
        _running[engine][0].set()


def own_folder(entry: dict) -> Optional[Path]:
    """The folder the app downloaded, None for one of the person: the only thing ever deleted."""
    folder = Path(entry.get("folder") or "")
    return folder if entry["source"] in ("hub", "app") and folder.name == entry["id"] and folder.parent.name == DOWNLOADS else None


def remove(engine: str) -> None:
    """Take a model off the list. Its files go only when the app downloaded them."""
    entry = get(engine)
    if entry is None:
        return
    cancel(engine)
    if engine in _running and not _running[engine][1].wait(40):
        raise Refused("model-still-stopping", "The download is still stopping. Try again in a moment.")
    folder = own_folder(entry)
    leaving = folder and folder.with_name(f"{folder.name}.{uuid.uuid4().hex[:6]}.removed")
    if folder and folder.exists():
        try:
            folder.rename(leaving)  # all or nothing: Windows refuses it while a file is open
        except OSError as error:
            raise Refused("model-in-use", "This model is in use. Wait for the sound being made, then remove it again.") from error
    if entry.get("has_key"):
        try:
            vault.forget(engine)
        except OSError as error:
            raise Refused("key-not-deleted", "Windows could not delete the key of this server. Try again.") from error
    _change(lambda known: [e for e in known if e["id"] != engine])
    if leaving:
        shutil.rmtree(leaving, ignore_errors=True)
        if leaving.exists():
            logger.warning("removing an added model: some of its files are still in %s", leaving.name)


def download(engine: str) -> None:
    """Fetch the files of a model at its fixed version. Runs in a thread, until done or cancelled."""
    from ..utils.problems import explain
    from ..utils.progress import get_progress_manager
    from ..utils.tasks import get_task_manager

    entry, tasks, progress = get(engine), get_task_manager(), get_progress_manager()
    if entry is None or engine in _running:
        return
    stop, over = _running[engine] = threading.Event(), threading.Event()
    folder = own_folder(entry)
    try:
        total, before = sum(entry["files"].values()), 0
        with _hub_client() as client:
            for name, size in entry["files"].items():
                target = folder / name
                if not (target.is_file() and target.stat().st_size == size):
                    target.parent.mkdir(parents=True, exist_ok=True)

                    def seen(done, name=name, before=before):
                        progress.update_progress(engine, before + done, total, name, "downloading")

                    _fetch(client, f"{HUB}/{entry['repo']}/resolve/{entry['revision']}/{name}", target, size,
                           entry["sha256"].get(name), stop, seen)
                before += size
        checked_folder(engine)
        progress.mark_complete(engine)
        tasks.complete_download(engine)
    except _Cancelled:
        shutil.rmtree(folder, ignore_errors=True)
        progress.clear(engine)
        tasks.cancel_download(engine)
    except Exception as error:
        logger.exception("added model not downloaded")
        shown = str(error) if isinstance(error, Refused) else explain(error)
        progress.mark_error(engine, shown)
        tasks.error_download(engine, shown)
    finally:
        _running.pop(engine, None)
        over.set()


# shortcut: a file cut by the network starts again from its beginning, resume it if people report slow lines
def _fetch(client, url: str, target: Path, size: int, sha256: Optional[str], stop: threading.Event, seen) -> None:
    draft, done, digest = target.with_name(target.name + ".part"), 0, hashlib.sha256()
    try:
        with client.stream("GET", url) as answer, open(draft, "wb") as out:
            answer.raise_for_status()
            for piece in answer.iter_bytes(CHUNK):
                if stop.is_set():
                    raise _Cancelled
                done += len(piece)
                if done > size:
                    break
                out.write(piece)
                digest.update(piece)
                seen(done)
        if stop.is_set():
            raise _Cancelled
        if done != size or (sha256 and digest.hexdigest() != sha256):
            raise Refused("download-mismatch", "A file of this model did not arrive as Hugging Face announced it. Try again.",
                          f"{target.name}: {size} bytes expected, {done} received")
        os.replace(draft, target)
    finally:
        draft.unlink(missing_ok=True)
