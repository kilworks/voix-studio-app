"""What a person reads when something fails: one short text per cause, that says what to do.

The technical message never reaches the screen: it is logged, and kept in the log. The report for an AI assistant (diagnose.py) gives
its cause a code: the name of the text here, explained in codes.py.
The texts name buttons and pages of the interface: rename them together.
"""

import logging
import re
import traceback
from pathlib import Path
from typing import Optional, Union

logger = logging.getLogger(__name__)
_BACKEND = Path(__file__).resolve().parent.parent

CANCELLED = "Generation cancelled"  # the interface looks for this exact text

GPU_MEMORY = (
    "The graphics card ran out of memory. Close games and other apps that use it, then try again. "
    "If it comes back, choose a smaller Model."
)
MEMORY = (
    "This PC ran out of memory. Close the apps you are not using, then try again. "
    "If it comes back, choose a smaller Model."
)
DISK = "The disk is full. Free some space on it, then try again."
FILE = (
    "A file could not be written or read. Check that no other app is using it and that the folder is not "
    "read-only, then try again."
)
GPU = (
    "The graphics card had a problem. Restart Voix Studio, then try again. "
    "If it comes back, update the driver of the graphics card."
)
DAMAGED = "The files of this model are damaged or incomplete. Open Models, delete it, then download it again."
MISSING = "This model is not on this PC. Press Download on this screen, then try again."
NETWORK = "The download did not go through. Check the internet connection, then try again."
RECORDING = "The recording of this voice cannot be read. Open Voices, choose this voice and add a new recording."
WRONG_MODEL = "This voice does not work with this Model. Choose another Model, then try again."
UNSTABLE = "The voice did not come out clean, even after several tries. Shorten the line or cut it in two, then try again."
EMPTY = "There is nothing to say. Type a line, then try again."
TOO_SHORT = "This line is too short for this Model. Write a longer line or choose another Model."
MODEL_REMOVED = "This Model is no longer in Models. Add it again there, or choose another Model or voice, then try again."
FOLDER_CHANGED = (
    "The files of this model are missing or were changed. Put them back in the same folder, or open Models, remove it, "
    "add it again, then try again."
)
VOICE_GONE = "This Model does not have this voice. Choose another voice, then try again."
WRONG_LANGUAGE = "This Model does not speak this language. Choose another language or another Model, then try again."
NO_DESCRIPTION = "This Model needs the description of a voice. Choose a described voice, then try again."
NOT_COPYING = "This Model has its own voices and cannot copy a recording. Choose another Model, then try again."
SERVER_SILENT = "The voice server did not answer. Check that it is running and that its address, in Models, is right, then try again."
SERVER_REFUSED = "The voice server refused this line. Check its model name and its voice, in Models, then try again."
SERVER_SOUND = "The voice server did not send a sound that can be used. Write a shorter line or choose another Model, then try again."
SERVER_KEY = "The voice server asks for a key, or refused this one. Open Models, remove it, add it with the right key, then try again."
SERVER_MOVED = (
    "The address of this voice server changed after its key was typed, so the key was not sent. Open Models, remove it, "
    "add it again with its key, then try again."
)
KEY_UNREADABLE = "Windows did not give back the key of this server. Open Models, remove it, add it again with its key, then try again."
SOUND_UNUSABLE = "This Model gave no sound that can be used. Write a shorter line or choose another Model, then try again."
SERVER_OTHER_VOICE = (
    "The voice server did not copy this voice: it spoke with another one, so nothing was kept. Choose another Model, then try again."
)
UNKNOWN = (
    "Something unexpected went wrong. Try again. If it comes back, restart Voix Studio. "
    "\"Debug with AI\", next to the error or in Settings, General, helps you find the cause."
)

TEXTS = frozenset({
    GPU_MEMORY, MEMORY, DISK, FILE, GPU, DAMAGED, MISSING, NETWORK, RECORDING, WRONG_MODEL, UNSTABLE, EMPTY,
    TOO_SHORT, UNKNOWN, MODEL_REMOVED, FOLDER_CHANGED, SERVER_SILENT, SERVER_REFUSED, SERVER_SOUND,
    SERVER_OTHER_VOICE, VOICE_GONE, NO_DESCRIPTION, NOT_COPYING, SOUND_UNUSABLE,
    SERVER_KEY, SERVER_MOVED, KEY_UNREADABLE, WRONG_LANGUAGE,
})
ERROR_CODE = "X-Error-Code"  # the header of a refused request


class Failure(ValueError):
    """One of the texts above, and for the report what a developer needs: expected, found, file, size, port.

    ``detail`` never holds a key, a typed text, the name of a voice or of the Windows user, nor a whole path.
    """

    def __init__(self, text: str, detail: str = ""):
        super().__init__(text)
        self.detail = detail
        self.add_note(f"[{code_of(self)}] {detail}".rstrip())  # printed under the error in the log, read by codes.recognise


class Coded(Failure):
    """A refusal written for one place, with its stable code."""

    def __init__(self, code: str, text: str, detail: str = ""):
        self.code = code
        super().__init__(text, detail)


def name_of(text: str) -> str:
    """GPU_MEMORY for the text of GPU_MEMORY: the code of a problem."""
    return next((name for name, value in globals().items() if name.isupper() and value == text), "UNKNOWN")


# In this order: the first that matches wins. « enforce fail … not enough memory » is both memory and a torch error,
# a full disk also breaks a model file.
_CAUSES = [(re.compile(pattern, re.IGNORECASE | re.DOTALL), text) for pattern, text in (
    (r"no space left|not enough space|disk (is )?full|Errno 28\b|WinError (112|39)\b|disk quota", DISK),
    (r"(cuda|gpu|mps|xpu|vulkan|hip).{0,80}out of memory|out of memory.{0,80}(cuda|gpu|mps|xpu)|^OutOfMemoryError"
     r"|CUDA_ERROR_OUT_OF_MEMORY|cublas_status_alloc_failed", GPU_MEMORY),
    (r"MemoryError|not enough memory|DefaultCPUAllocator|paging file|WinError (8|14|1455)\b|Errno 12\b"
     r"|cannot allocate memory|can't allocate memory|unable to allocate|bad_alloc|out of memory", MEMORY),
    (r"remained unstable|unstable TTS output", UNSTABLE),
    (r"from empty text|needs non-empty text", EMPTY),
    (r"too short for \w+", TOO_SHORT),
    (r"does not support \w+ voice|only supports engine|missing (preset engine|design_prompt)", WRONG_MODEL),
    (r"no samples found|invalid reference audio|audio file not found|could not decode .*audio", RECORDING),
    (r"header too (large|small)|deserializing header|incomplete metadata|MetadataIncompleteBuffer|SafetensorError"
     r"|PytorchStreamReader|failed finding central directory|unexpected EOF|EOFError|UnpicklingError|invalid load key"
     r"|size mismatch|error\(s\) in loading state_dict|consistency check|unable to load weights"
     r"|not a valid (json|safetensors)|JSONDecodeError|meta tensor|file might be corrupted", DAMAGED),
    (r"offline mode|OfflineMode|outgoing traffic has been disabled", MISSING),
    (r"getaddrinfo|connection ?(error|refused|reset|aborted)|max retries|timed? ?out|SSLError|ProxyError|HTTPError"
     r"|temporary failure in name|LocalProtocolError|RemoteProtocolError|IncompleteRead", NETWORK),
    (r"LocalEntryNotFound|not in the cached files|couldn't find them in the cached files"
     r"|does not appear to have a file|model .{0,60}not (downloaded|cached)", MISSING),
    (r"cuda|cudnn|cublas|nvml|device-side assert|no kernel image|torch_directml", GPU),
    (r"PermissionError|WinError (5|32)\b|Errno (13|30)\b|read-only file", FILE),
)]


def _chain(exc: BaseException) -> str:
    """Every link: libraries wrap the real cause (a full disk) in a vague one."""
    links, seen = [], set()
    link: Optional[BaseException] = exc
    while link is not None and id(link) not in seen:
        seen.add(id(link))
        number = getattr(link, "winerror", None)
        links.append(f"{type(link).__name__}: {link}" + (f" [WinError {number}]" if number else ""))
        link = link.__cause__ or (None if link.__suppress_context__ else link.__context__)
    return "\n".join(links)


def explain(problem: Union[BaseException, str, None]) -> str:
    """The text to show for an error, or for one stored in raw form by an older version. Never empty."""
    if isinstance(problem, str) and (problem in TEXTS or problem == CANCELLED):
        return problem
    if isinstance(problem, Coded) or (isinstance(problem, BaseException) and str(problem) in TEXTS):
        return str(problem)
    raw = _chain(problem) if isinstance(problem, BaseException) else problem or ""
    return next((text for cause, text in _CAUSES if cause.search(raw)), UNKNOWN)


def code_of(problem: Union[BaseException, str, None]) -> str:
    """The stable code of an error, or of a text already shown."""
    return problem.code if isinstance(problem, Coded) else name_of(explain(problem))


_PRIVATE = re.compile(
    # What is quoted can be the typed text or a file name: from the first quote to the last one, or to the end when it
    # is not closed. An apostrophe inside or at the end of a word (can't, players') opens nothing.
    r"\".*\"|\".*|`.*`|`.*|«.*»|«.*|“.*”|“.*"
    r"|(?<!\w)[bruf]{0,2}['‘](?:.*['’](?!\w)|.*)"
    r"|[a-z]:[\\/][^\r\n]*|\\\\[^\r\n]*|(?<![\w.])/[\w.~-]+/[^\r\n]*"  # a path carries the Windows user name
    r"|\S+@\S+|https?://\S+",
    re.IGNORECASE,
)


def technical(exc: BaseException) -> str:
    """The message of an error for the report, without anything that can name a person or quote their text."""
    first = next((line for line in str(exc).splitlines() if line.strip()), "")
    return " ".join(_PRIVATE.sub("...", first).split())[:200]


def raised_here(exc: BaseException) -> bool:
    """True for an error written by this application (its message is meant for people), false for a library's."""
    frames = traceback.extract_tb(exc.__traceback__)
    return bool(frames) and Path(frames[-1].filename).resolve().is_relative_to(_BACKEND)


def _raw(detail: str, cause: Optional[BaseException], status: int) -> bool:
    if not detail.strip():
        return True
    if cause is None or (str(cause) and str(cause) not in detail):
        return False  # a sentence written for this answer
    return status == 500 or not raised_here(cause)


class PlainErrors:
    """Answers an unexpected error itself: past the CORS layer, the interface only sees « Failed to fetch »."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        started = False

        async def watched(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                self.note(scope, message["status"])
            await send(message)

        try:
            await self.app(scope, receive, watched)
        except Exception as exc:
            if scope["type"] != "http" or started:
                raise
            logger.exception("%s failed", scope.get("path"))
            from fastapi.responses import JSONResponse

            await JSONResponse({"detail": explain(exc)}, 500, {ERROR_CODE: code_of(exc)})(scope, receive, watched)

    @staticmethod
    def note(scope, status):
        """What the person did last, for the report: the route, never what was sent."""
        if scope["type"] == "http" and scope["path"] != "/report" and (scope["method"] not in ("GET", "HEAD", "OPTIONS") or status >= 400):
            logger.info("action %s %s -> %s", scope["method"], getattr(scope.get("route"), "path", "/?"), status)


async def http_error(request, exc):
    from fastapi.exception_handlers import http_exception_handler
    from starlette.exceptions import HTTPException

    cause = exc.__cause__ or exc.__context__
    raw = isinstance(exc.detail, str) and exc.status_code >= 400 and _raw(exc.detail, cause, exc.status_code)
    if raw:
        logger.error("%s failed", request.url.path, exc_info=cause or exc)
        exc = HTTPException(exc.status_code, explain(cause or exc.detail), exc.headers)
    if isinstance(cause, Coded) or (isinstance(exc.detail, str) and exc.detail in TEXTS):
        code = cause.code if isinstance(cause, Coded) else name_of(exc.detail)
        exc = HTTPException(exc.status_code, exc.detail, {ERROR_CODE: code, **(exc.headers or {})})
    if not raw and exc.status_code >= 400 and request.method != "GET":
        said = exc.detail
        if isinstance(said, dict):
            said = f"{said.get('code', '')}, {said.get('message', '')}"
        code = (exc.headers or {}).get(ERROR_CODE)
        detail = getattr(cause, "detail", "") if isinstance(cause, Failure) else ""
        said = " ".join(part for part in (f"[{code}]" if code else "", detail, str(said)) if part)
        logger.warning("refused with %s: %s", exc.status_code, said[:300])
    return await http_exception_handler(request, exc)


def install(application) -> None:
    from starlette.exceptions import HTTPException

    application.add_exception_handler(HTTPException, http_error)  # routes/openai_compat.py wraps it for /v1
    application.add_middleware(PlainErrors)
