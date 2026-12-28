"""The sound of a video or sound file, without asking the person to install anything.

libsndfile reads wav, mp3, ogg and flac; Windows itself reads the others (mp4, mov, m4a, mkv, webm); an ffmpeg
already on the PC is the last chance. The file is only read, never changed.
"""

import ctypes
import subprocess
import sys
import uuid
from pathlib import Path

import numpy as np

KINDS = (".mp4", ".mkv", ".mov", ".webm", ".mp3", ".wav", ".m4a", ".ogg", ".flac")
RATE = 44100


class Unreadable(ValueError):
    """``str(error)`` is one of the reasons below."""


NO_SOUND = "no_sound"
DAMAGED = "damaged"
TOO_LONG = "too_long"


def read(path, longest_s: float = 30 * 60) -> np.ndarray:
    """(2, samples) at RATE, float32. Raises Unreadable, without reading further than ``longest_s``."""
    reason = DAMAGED
    for reader in (_soundfile, _windows, _ffmpeg):
        try:
            sound, rate = reader(Path(path), longest_s)
        except Unreadable as error:
            if str(error) == TOO_LONG:
                raise
            reason = NO_SOUND if str(error) == NO_SOUND else reason
            continue
        if not sound.size:
            continue
        sound = np.nan_to_num(sound)
        if len(sound) == 1:
            sound = sound[[0, 0]]
        elif len(sound) > 2:  # surround: the voices are in the middle one, the third
            sound = sound[:2] + 0.7 * sound[2]
        if rate != RATE:
            import soxr

            sound = soxr.resample(sound.T, rate, RATE).T
        return np.ascontiguousarray(sound, dtype=np.float32)
    raise Unreadable(reason)


def _soundfile(path: Path, longest_s: float):
    import soundfile as sf

    try:
        with sf.SoundFile(str(path)) as file:
            rate = file.samplerate
            sound = file.read(int(longest_s * rate) + 1, dtype="float32", always_2d=True)
    except (sf.LibsndfileError, RuntimeError) as error:
        raise Unreadable(DAMAGED) from error
    if len(sound) > longest_s * rate:
        raise Unreadable(TOO_LONG)
    return sound.T, rate


def _ffmpeg(path: Path, longest_s: float):
    from ..utils.ffmpeg import find_ffmpeg, tool_env

    tool = find_ffmpeg()
    if tool is None:
        raise Unreadable(DAMAGED)
    done = subprocess.run(
        [tool, "-v", "error", "-nostdin", "-i", str(path), "-t", str(longest_s + 1), "-vn", "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"],
        capture_output=True, env=tool_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if not done.stdout:
        raise Unreadable(NO_SOUND if b"does not contain any stream" in done.stderr else DAMAGED)
    sound = np.frombuffer(done.stdout, np.float32).reshape(-1, 2).T
    if sound.shape[1] > longest_s * RATE:
        raise Unreadable(TOO_LONG)
    return sound, RATE


# --- Media Foundation, the reader of Windows ------------------------------------------------------------------
# Numbers of the methods in mfreadwrite.h and mfobjects.h, constants of mfapi.h.

_FIRST_AUDIO, _ALL = 0xFFFFFFFD, 0xFFFFFFFE
_ERROR, _END = 0x1, 0x2
_NO_SUCH_STREAM = 0xC00D36B3


class _Guid(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.memmove(ctypes.byref(self), uuid.UUID(text).bytes_le, 16)


def _windows(path: Path, longest_s: float):
    if sys.platform != "win32":
        raise Unreadable(DAMAGED)
    pointer, dword = ctypes.c_void_p, ctypes.c_uint32
    ole, platform, reading = ctypes.OleDLL("ole32"), ctypes.OleDLL("mfplat"), ctypes.OleDLL("mfreadwrite")
    major, subtype = _Guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f"), _Guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
    audio, floats = _Guid("73647561-0000-0010-8000-00aa00389b71"), _Guid("00000003-0000-0010-8000-00aa00389b71")
    channels_key, rate_key = _Guid("37e48bf5-645e-4c5b-89de-ada9e29b696a"), _Guid("5faeeae7-0290-4c31-9e8a-c534f68d9dba")
    held = []

    def call(thing, number, *arguments, kinds=()):
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(pointer))).contents
        return ctypes.WINFUNCTYPE(ctypes.HRESULT, pointer, *kinds)(table[number])(thing, *arguments)

    def release(thing):
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(pointer))).contents
        ctypes.WINFUNCTYPE(dword, pointer)(table[2])(thing)

    ref = ctypes.byref
    guid = ctypes.POINTER(_Guid)
    opened = ctypes.windll.ole32.CoInitializeEx(None, 0) >= 0  # refused when the thread is already set another way
    started = False
    try:
        platform.MFStartup(0x20070, 1)
        started = True
        reader = pointer()
        reading.MFCreateSourceReaderFromURL(ctypes.c_wchar_p(str(path.resolve())), None, ref(reader))
        held.append(reader)
        call(reader, 4, _ALL, 0, kinds=(dword, ctypes.c_int))
        call(reader, 4, _FIRST_AUDIO, 1, kinds=(dword, ctypes.c_int))
        wanted = pointer()
        platform.MFCreateMediaType(ref(wanted))
        held.append(wanted)
        call(wanted, 24, ref(major), ref(audio), kinds=(guid, guid))
        call(wanted, 24, ref(subtype), ref(floats), kinds=(guid, guid))
        call(reader, 7, _FIRST_AUDIO, None, wanted, kinds=(dword, pointer, pointer))
        pieces, channels, rate = [], dword(), dword()

        def look():
            got = pointer()
            call(reader, 6, _FIRST_AUDIO, ref(got), kinds=(dword, pointer))
            try:
                call(got, 7, ref(channels_key), ref(channels), kinds=(guid, pointer))
                call(got, 7, ref(rate_key), ref(rate), kinds=(guid, pointer))
            finally:
                release(got)
            return channels.value, rate.value

        shape, size = look(), 0
        while True:
            flags, sample = dword(), pointer()
            call(reader, 9, _FIRST_AUDIO, 0, None, ref(flags), None, ref(sample),
                 kinds=(dword, dword, pointer, pointer, pointer, pointer))
            if sample:
                buffer = pointer()
                try:
                    call(sample, 41, ref(buffer), kinds=(pointer,))
                    data, length = pointer(), dword()
                    call(buffer, 3, ref(data), None, ref(length), kinds=(pointer, pointer, pointer))
                    pieces.append(ctypes.string_at(data, length.value))
                    size += length.value
                    call(buffer, 4)
                finally:
                    if buffer:
                        release(buffer)
                    release(sample)
            if flags.value & _ERROR:
                raise Unreadable(DAMAGED)
            if size > longest_s * shape[0] * shape[1] * 4:
                raise Unreadable(TOO_LONG)
            if flags.value & _END:
                break
            if len(pieces) < 2:
                shape = look()  # some files only say their real rate with the first sound
        if not shape[0] or not shape[1]:
            raise Unreadable(DAMAGED)
        sound = np.frombuffer(b"".join(pieces), np.float32)
        return sound[: len(sound) // shape[0] * shape[0]].reshape(-1, shape[0]).T, shape[1]
    except OSError as error:
        raise Unreadable(NO_SOUND if (error.winerror or 0) & 0xFFFFFFFF == _NO_SUCH_STREAM else DAMAGED) from error
    finally:
        for thing in reversed(held):
            release(thing)
        if started:
            platform.MFShutdown()
        if opened:
            ole.CoUninitialize()
