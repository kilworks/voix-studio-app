"""The keys of voice servers, in the Windows Credential Manager: encrypted by Windows for this user only.

A key is never written anywhere else: not in the list of added models, a log, a report or an answer of the API.
Called directly (advapi32), so nothing is added to the app for it.
"""

import ctypes
import sys
from ctypes import wintypes
from typing import Optional

PREFIX = "Voix Studio/server/"
MAX_BYTES = 2560  # what Windows accepts for one credential
_GENERIC, _THIS_PC, _NOT_FOUND = 1, 2, 1168


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def available() -> bool:
    return sys.platform == "win32"


def _call(name: str, *types):
    function = getattr(ctypes.WinDLL("advapi32", use_last_error=True), name)
    function.argtypes, function.restype = types, wintypes.BOOL
    return function


def keep(name: str, address: str, key: str) -> None:
    """The key, with the address it was typed for. ``OSError`` when Windows does not keep it."""
    raw = f"{address}\n{key}".encode("utf-8")
    entry = _Credential(
        Type=_GENERIC, TargetName=PREFIX + name, UserName="Voix Studio", Persist=_THIS_PC,
        CredentialBlobSize=len(raw), CredentialBlob=ctypes.create_string_buffer(raw, len(raw)),
    )
    if not _call("CredWriteW", ctypes.POINTER(_Credential), wintypes.DWORD)(ctypes.byref(entry), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def read(name: str) -> Optional[tuple[str, str]]:
    """(address, key), or None when there is no key of this name on this PC."""
    if not available():
        return None
    found = ctypes.POINTER(_Credential)()
    get = _call("CredReadW", wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_Credential)))
    if not get(PREFIX + name, _GENERIC, 0, ctypes.byref(found)):
        if ctypes.get_last_error() == _NOT_FOUND:
            return None
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = found.contents
        address, _, key = ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize).decode("utf-8").partition("\n")
        return address, key
    finally:
        free = ctypes.WinDLL("advapi32").CredFree
        free.argtypes, free.restype = [ctypes.c_void_p], None
        free(found)


def forget(name: str) -> None:
    if not available():
        return
    delete = _call("CredDeleteW", wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
    if not delete(PREFIX + name, _GENERIC, 0) and ctypes.get_last_error() != _NOT_FOUND:
        raise ctypes.WinError(ctypes.get_last_error())
