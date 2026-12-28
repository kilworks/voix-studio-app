"""The engines of the models added by the person: the classes of this app on other weights, or their own voice server."""

import asyncio
import base64
import hashlib
import io
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
import numpy as np

from ..engines import Recording
from ..services import added_models
from ..utils.model_lock import alone, load_alone, run_alone
from ..utils import vault
from ..utils.problems import (
    FOLDER_CHANGED,
    KEY_UNREADABLE,
    MODEL_REMOVED,
    NO_DESCRIPTION,
    NOT_COPYING,
    RECORDING,
    SERVER_KEY,
    SERVER_MOVED,
    SERVER_OTHER_VOICE,
    SERVER_REFUSED,
    SERVER_SILENT,
    SERVER_SOUND,
    SOUND_UNUSABLE,
    VOICE_GONE,
    WRONG_LANGUAGE,
    Failure,
)
from .base import (
    combine_voice_prompts as _combine_voice_prompts,
    empty_device_cache,
    get_torch_device,
    model_load_progress,
    patch_chatterbox_f32,
)

logger = logging.getLogger(__name__)

ANSWER_SECONDS = 300
ANSWER_BYTES = 100_000_000
SOUND_SECONDS = 1800
REFERENCE_BYTES = 30_000_000
CHECK_LINE = "This sentence is only here to check that the voice is the right one, before anything is kept."


def make_backend(engine: str):
    entry = added_models.get(engine)
    if entry is None:
        raise ValueError(MODEL_REMOVED)
    if entry["engine"] == "server":
        return SpeechServerBackend(entry)
    if entry["engine"] == "app":
        from ..engines import find

        return WrittenEngine(entry, find(engine)())
    if entry["engine"] == "chatterbox_turbo":
        return _turbo(entry)
    if entry["engine"] in ("chatterbox", "chatterbox_english"):
        return _chatterbox(entry)
    if entry["engine"] == "kokoro":
        return _kokoro(entry)
    return _qwen(entry)


class _Added:
    """What changes in an engine of this app when its weights are in a folder."""

    entry: dict

    def _get_model_path(self, model_size: Optional[str] = None) -> str:
        return added_models.checked_folder(self.entry["id"])

    def _is_model_cached(self, model_size: Optional[str] = None) -> bool:
        return added_models.ready(self.entry)


def _qwen(entry: dict):
    if entry["engine"] == "qwen":
        from .pytorch_backend import PyTorchTTSBackend as Engine
    elif entry["engine"] == "qwen_custom_voice":
        from .qwen_custom_voice_backend import QwenCustomVoiceBackend as Engine
    else:
        from .qwen_voice_design_backend import QwenVoiceDesignBackend as Engine

    class AddedQwen(_Added, Engine):
        def _load_model_sync(self, model_size: str) -> None:
            self._get_model_path()  # looked at again before anything is opened
            with model_load_progress(entry["id"], True):
                super()._load_model_sync(model_size)

    backend = AddedQwen("default")
    backend.entry = entry
    return backend


def _turbo(entry: dict):
    from .chatterbox_turbo_backend import ChatterboxTurboTTSBackend

    class AddedTurbo(_Added, ChatterboxTurboTTSBackend):
        def _load_model_sync(self) -> None:
            folder = self._get_model_path()
            with model_load_progress(entry["id"], True):
                from chatterbox import tts_turbo

                self._device = get_torch_device(force_cpu_on_mac=True, allow_xpu=True)
                # conds.pt, the voice that comes with the model, is never opened: it is not a safetensors file, and
                # without it a missing recording is an error instead of another voice
                no_voice = staticmethod(lambda *_, **__: SimpleNamespace(to=lambda _device: None))
                with patch.object(tts_turbo.Conditionals, "load", no_voice):
                    model = tts_turbo.ChatterboxTurboTTS.from_local(folder, self._device)
                patch_chatterbox_f32(model)
                self.model = model

    backend = AddedTurbo()
    backend.entry = entry
    return backend


def _chatterbox(entry: dict):
    from .chatterbox_backend import ChatterboxTTSBackend

    class AddedChatterbox(_Added, ChatterboxTTSBackend):
        def _load_model_sync(self) -> None:
            folder = Path(self._get_model_path())
            with model_load_progress(entry["id"], True):
                self._device = self._get_device()
                read = _multilingual if entry["engine"] == "chatterbox" else _english
                model = read(folder, self._device)
                patch_chatterbox_f32(model)
                self.model = model

        async def generate(self, text, voice_prompt, language="en", seed=None, instruct=None):
            if language not in entry["languages"]:
                raise Failure(WRONG_LANGUAGE, f"{entry['engine']}, language {language}")
            return await super().generate(text, voice_prompt, language, seed, instruct)

    backend = AddedChatterbox()
    backend.entry = entry
    return backend


def _multilingual(folder: Path, device: str):
    """What ``ChatterboxMultilingualTTS.from_local`` does, on safetensors only and without conds.pt."""
    from chatterbox import mtl_tts
    from chatterbox.models.t3.modules.t3_config import T3Config
    from chatterbox.models.tokenizers import tokenizer
    from safetensors.torch import load_file

    voice, speech, sound = mtl_tts.VoiceEncoder(), mtl_tts.T3(T3Config.multilingual()), mtl_tts.S3Gen()
    voice.load_state_dict(load_file(folder / "ve.safetensors"))
    speech.load_state_dict(load_file(folder / "t3_mtl23ls_v2.safetensors"))
    left = sound.load_state_dict(load_file(folder / "s3gen.safetensors"), strict=False)
    if left.unexpected_keys or set(left.missing_keys) - {"tokenizer.window"}:  # computed, not in the safetensors file
        raise ValueError(FOLDER_CHANGED)
    # the attention maps it reads while speaking do not exist with the default attention
    speech.tfmr.config._attn_implementation = "eager"
    for layer in speech.tfmr.layers:
        layer.self_attn._attn_implementation = "eager"
    # the Chinese dictionary comes from github.com: Chinese is not offered, so it is not built
    with patch.object(tokenizer, "ChineseCangjieConverter", lambda *_: None):
        words = mtl_tts.MTLTokenizer(str(folder / "grapheme_mtl_merged_expanded_v1.json"))
    parts = (part.to(device).eval() for part in (speech, sound, voice))
    return mtl_tts.ChatterboxMultilingualTTS(*parts, words, device, conds=None)


def _english(folder: Path, device: str):
    from chatterbox import tts

    no_voice = staticmethod(lambda *_, **__: SimpleNamespace(to=lambda _device: None))
    with patch.object(tts.Conditionals, "load", no_voice):  # conds.pt is never opened, as in _turbo
        model = tts.ChatterboxTTS.from_local(folder, device)
    speak = model.generate
    model.generate = lambda text, language_id=None, **settings: speak(text, **settings)
    return model


def _kokoro(entry: dict):
    from .kokoro_backend import KOKORO_HF_REPO, KokoroTTSBackend

    class AddedKokoro(_Added, KokoroTTSBackend):
        def _load_model_sync(self) -> None:
            from kokoro import KModel
            from safetensors.torch import load_file

            folder = Path(self._get_model_path())
            weights = next(name for name in entry["files"] if name.endswith(".safetensors") and "/" not in name)
            self._device = None
            with model_load_progress(entry["id"], True):
                with patch("torch.load", return_value={}):  # it only knows how to read a .pth: nothing is read here
                    model = KModel(repo_id=KOKORO_HF_REPO, config=str(folder / "config.json"), model=weights)
                left = model.load_state_dict(load_file(folder / weights), strict=False)
                # the published weights do not have these either: they stay at 1 and 0
                if left.unexpected_keys or any(not k.endswith((".norm.weight", ".norm.bias")) for k in left.missing_keys):
                    raise ValueError(FOLDER_CHANGED)
                self._voices = {}
                for name in entry["voices"]:
                    tensors = list(load_file(folder / "voices" / f"{name}.safetensors").values())
                    if len(tensors) != 1 or tensors[0].ndim != 3 or tensors[0].shape[1:] != (1, 256):
                        raise Failure(FOLDER_CHANGED, f"kokoro voice: {len(tensors)} tensors")
                    self._voices[name] = tensors[0].float()
                self._model = model.float().to(self.device).eval()

        def _get_pipeline(self, lang_code: str):
            pipeline = super()._get_pipeline(lang_code)
            pipeline.voices.update(self._voices)
            return pipeline

        async def generate(self, text, voice_prompt, language="en", seed=None, instruct=None):
            voice = voice_prompt.get("preset_voice_id")
            if voice not in entry["voices"]:  # the engine would look for a .pt file of that name
                raise Failure(VOICE_GONE, f"{entry['engine']}, {len(entry['voices'])} voices")
            return await super().generate(text, voice_prompt, language, seed, instruct)

    backend = AddedKokoro()
    backend.entry = entry
    return backend


class WrittenEngine:
    """An engine of backend/engines, as the rest of the app calls one: threads, model lock, refusals."""

    model_size = "default"

    def __init__(self, entry: dict, engine):
        self.entry, self.engine = entry, engine
        self.device, self._loaded = "cpu", False

    def is_loaded(self) -> bool:
        return self._loaded

    @alone
    def unload_model(self) -> None:
        self.engine.unload()
        if self._loaded:
            self._loaded = False
            empty_device_cache(self.device)

    def _get_model_path(self, model_size: Optional[str] = None) -> str:
        return added_models.checked_folder(self.entry["id"])

    def _is_model_cached(self, model_size: Optional[str] = None) -> bool:
        return added_models.ready(self.entry)

    async def load_model(self, model_size: Optional[str] = None) -> None:
        if not self._loaded:
            await load_alone(self, self.is_loaded, self._load)

    def _load(self) -> None:
        folder = Path(self._get_model_path()) if self.entry["files"] else None
        self.device = get_torch_device(allow_xpu=True)
        self.engine.load(folder, self.device)
        self._loaded = True

    async def combine_voice_prompts(self, audio_paths, reference_texts):
        return await _combine_voice_prompts(audio_paths, reference_texts)

    async def create_voice_prompt(self, audio_path: str, reference_text: str, use_cache: bool = True):
        if self.entry["can"] != "copy":
            raise ValueError(NOT_COPYING)
        return {"ref_audio": str(audio_path), "ref_text": reference_text}, False

    def _voice(self, prompt: dict):
        can = self.entry["can"]
        if can == "copy":
            if not prompt.get("ref_audio") or not Path(prompt["ref_audio"]).is_file():
                raise ValueError(RECORDING)
            return Recording(prompt["ref_audio"], prompt.get("ref_text") or "")
        if prompt.get("ref_audio"):
            raise ValueError(NOT_COPYING)
        if can == "voices":
            if prompt.get("preset_voice_id") not in self.entry["voices"]:
                raise ValueError(VOICE_GONE)
            return prompt["preset_voice_id"]
        if not (prompt.get("design_prompt") or "").strip():
            raise ValueError(NO_DESCRIPTION)
        return prompt["design_prompt"]

    async def generate(
        self, text: str, voice_prompt: dict, language: str = "en", seed: Optional[int] = None, instruct: Optional[str] = None
    ) -> tuple[np.ndarray, int]:
        voice = self._voice(voice_prompt)
        await self.load_model()

        def work():
            if not self._loaded:  # another model took the memory while this one waited
                self._load()
            audio, rate = self.engine.speak(text, voice, language, seed, instruct)
            audio = np.asarray(audio, dtype=np.float32)
            if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
                raise Failure(SOUND_UNUSABLE, f"{self.entry['id']}: {_shape(audio)}")
            return audio, int(rate)

        return await run_alone(work)


def _shape(audio: np.ndarray) -> str:
    return f"sound of shape {audio.shape}, {'all' if np.isfinite(audio).all() else 'not all'} values are numbers"


class SpeechServerBackend:
    """A server the person runs, through ``POST /v1/audio/speech``. Its sound is watermarked like any other."""

    device = "cpu"
    model_size = "default"

    def __init__(self, entry: dict):
        self.entry = entry
        self._copied: set = set()  # recordings this server was heard to copy

    def is_loaded(self) -> bool:
        return False  # it takes no memory of this app

    def unload_model(self) -> None:
        return

    async def load_model(self, model_size: Optional[str] = None) -> None:
        return

    def _get_model_path(self, model_size: Optional[str] = None) -> str:
        return self.entry["address"]

    def _is_model_cached(self, model_size: Optional[str] = None) -> bool:
        return True

    async def combine_voice_prompts(self, audio_paths, reference_texts):
        return await _combine_voice_prompts(audio_paths, reference_texts)

    async def create_voice_prompt(self, audio_path: str, reference_text: str, use_cache: bool = True):
        """The recording to send. A server that ignores it would speak with another voice: it is heard once first."""
        from ..services.speakers import same_voice

        if self.entry["can"] != "copy":
            raise ValueError(NOT_COPYING)
        path = Path(audio_path)
        if not path.is_file() or path.stat().st_size > REFERENCE_BYTES:
            raise ValueError(RECORDING)
        prompt = {"ref_audio": str(path), "ref_text": reference_text}
        # by its content: a voice of several recordings is written again, the same, for each line
        key = hashlib.sha256(await asyncio.to_thread(path.read_bytes)).digest()
        if key not in self._copied:
            heard, rate = await self.generate(CHECK_LINE, prompt)
            if not await asyncio.to_thread(same_voice, heard, rate, str(path)):
                raise Failure(SERVER_OTHER_VOICE, f"{self._where()}, sound of {len(heard) / rate:.1f} s compared with the recording")
            self._copied.add(key)
        return prompt, False

    async def generate(
        self,
        text: str,
        voice_prompt: dict,
        language: str = "en",
        seed: Optional[int] = None,
        instruct: Optional[str] = None,
    ) -> tuple[np.ndarray, int]:
        body = {"model": self.entry["model"], "input": text, "response_format": "wav"}
        if voice := voice_prompt.get("preset_voice_id"):
            body["voice"] = voice
        elif recording := voice_prompt.get("ref_audio"):
            # the fields of vLLM-Omni (docs/serving/speech_api.md): OpenAI's own interface has none for a recording
            sound = base64.b64encode(await asyncio.to_thread(Path(recording).read_bytes)).decode()
            body.update(task_type="Base", ref_audio=f"data:audio/wav;base64,{sound}", ref_text=voice_prompt["ref_text"])
        else:
            raise ValueError(VOICE_GONE)
        if instruct:
            body["instructions"] = instruct
        try:
            raw = await asyncio.wait_for(self._ask(body), ANSWER_SECONDS)
        except (httpx.HTTPError, httpx.InvalidURL, asyncio.TimeoutError) as error:
            raise Failure(SERVER_SILENT, f"{self._where()}, no whole answer, {ANSWER_SECONDS} s allowed") from error
        return await asyncio.to_thread(_read_sound, raw)

    def _where(self) -> str:
        parts = urlsplit(self.entry["address"])
        place = "another machine" if self.entry["leaves_pc"] else "this PC"
        return f"voice server on {place}, port {parts.port or {'https': 443}.get(parts.scheme, 80)}"

    async def _ask(self, body: dict) -> bytes:
        headers = {"Accept-Encoding": "identity"}
        if self.entry.get("has_key"):
            try:
                kept = await asyncio.to_thread(vault.read, self.entry["id"])
            except OSError as error:
                raise Failure(KEY_UNREADABLE, self._where()) from error
            if not kept:  # deleted in Windows, or the list came from another PC
                raise Failure(SERVER_KEY, f"{self._where()}, no key in the vault of Windows")
            if kept[0] != self.entry["address"]:  # the list was changed by something else than the app
                raise Failure(SERVER_MOVED, f"{self._where()}, not the address kept with the key")
            headers["Authorization"] = f"Bearer {kept[1]}"
        # no redirection and no proxy: the text goes to the address shown in Models, nowhere else
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=ANSWER_SECONDS) as client:
            async with client.stream(
                "POST", f"{self.entry['address']}/audio/speech", json=body, headers=headers
            ) as answer:
                if answer.status_code in (401, 403):
                    sent = "with" if "Authorization" in headers else "without"
                    raise Failure(SERVER_KEY, f"{self._where()}, answer {answer.status_code} to a request {sent} a key")
                if answer.status_code != 200:
                    logger.warning("the voice server answered %d", answer.status_code)
                    raise Failure(SERVER_REFUSED, f"{self._where()}, answer {answer.status_code}, 200 expected")
                raw = bytearray()
                async for piece in answer.aiter_raw():
                    raw += piece
                    if len(raw) > ANSWER_BYTES:
                        raise Failure(SERVER_SOUND, f"{self._where()}, answer over {ANSWER_BYTES} bytes")
                return bytes(raw)


def _read_sound(raw: bytes) -> tuple[np.ndarray, int]:
    import soundfile as sf

    try:
        with sf.SoundFile(io.BytesIO(raw)) as sound:
            rate = sound.samplerate
            if not 8000 <= rate <= 192_000 or sound.channels > 2:
                raise Failure(SERVER_SOUND, f"{rate} Hz, {sound.channels} channels: 8000 to 192000 Hz and 1 or 2 expected")
            audio = sound.read(SOUND_SECONDS * rate, dtype="float32", always_2d=True).mean(axis=1)
            if sound.tell() < sound.frames:
                raise Failure(SERVER_SOUND, f"{sound.frames / rate:.0f} s of sound, {SOUND_SECONDS} at most")
    except (sf.LibsndfileError, RuntimeError, MemoryError) as error:
        raise Failure(SERVER_SOUND, f"a sound file was expected, {len(raw)} bytes received") from error
    if not len(audio) or not np.isfinite(audio).all():
        raise Failure(SERVER_SOUND, _shape(audio))
    return audio, rate
