"""Nothing private in the project: no recording, no voice, no model, no key, no address, no path of somebody's computer.

    python scripts/check_leaks.py            every file git follows, and the new ones
    python scripts/check_leaks.py --test     this check sees what it must see

It never prints what it found, only where: the logs of a proposal are public. It knows no name of anybody, so it cannot
tell that a text speaks of a real person: whoever reads the proposal does.
"""

import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 5_000_000
FORBIDDEN = {  # by the end of the name
    "a recording": ".wav .mp3 .ogg .oga .opus .flac .m4a .aac .wma .aif .aiff .amr .caf .webm .mp4 .mkv .mov",
    "a voice or a model": ".voicebox .safetensors .pt .pth .ckpt .onnx .gguf .bin .pkl .pickle .npy .npz .joblib .h5",
    "an archive, a program or a database": ".zip .7z .rar .gz .tar .whl .exe .dll .pyd .db .sqlite .sqlite3",
    "a key": ".pem .key .pfx .p12 .ppk .jks .keystore .kdbx .p8 .der .env .gpg .asc",
}
KINDS = {end: kind for kind, ends in FORBIDDEN.items() for end in ends.split()}
STARTS = {  # by the first bytes, whatever the name says
    b"RIFF": "a recording", b"OggS": "a recording", b"fLaC": "a recording", b"ID3": "a recording", b"caff": "a recording",
    b"\x1aE\xdf\xa3": "a recording", b"GGUF": "a voice or a model", b"\x80\x02": "a voice or a model", b"\x80\x04": "a voice or a model",
    b"PK\x03\x04": "an archive, a program or a database", b"\x1f\x8b": "an archive, a program or a database",
    b"SQLite": "an archive, a program or a database",
}
# Bounded repetitions only: a long line of numbers must not hold the check
TEXT = {
    "a key": re.compile(
        r"\bgh[pousr]_\w{20,99}|\bgithub_pat_\w{20,99}|\bsk-[\w-]{20,99}|\bhf_[A-Za-z]{30,40}\b|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\bAIza[\w-]{35}|"
        r"\bxox[abeoprs]-[\w-]{10,99}|-----BEGIN [A-Z ]{0,30}PRIVATE KEY|/api/webhooks/\d{5,25}/[\w-]{20,99}"),
    "a path of a computer": re.compile(r"(?i)\b[a-z]:[\\/]{1,4}(?:users|documents and settings)[\\/]{1,4}(?!runner|you\b|me\b|<|%|\.\.\.)[^\\/\s\"'`<>|:]{1,60}|"
                                       r"(?<![\w.])/(?:home|Users)/(?!runner|you\b|me\b|user\b|voicebox\b|u\b)[\w.-]{1,60}"),
    "an e-mail address": re.compile(r"(?<![\w.+/:-])[\w.+-]{1,64}@(?!example\.|users\.noreply)[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,4}\.(?!png|svg|webp|js|ts|css|json)[a-z]{2,12}\b"),
    "an address of a private network": re.compile(r"(?<![\w.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\w.])"),
}
# How many of a kind a file may hold: each was looked at. One more in the same file is refused.
ACCEPTED = {
    # invented for a test
    ("backend/tests/test_added_models.py", "an address of a private network"): 1,
    ("backend/tests/test_anyone.py", "a path of a computer"): 1,
    ("backend/tests/test_diagnose.py", "a path of a computer"): 2,
    ("backend/tests/test_problems.py", "a path of a computer"): 2,
    ("backend/tests/test_speakable.py", "a path of a computer"): 1,
    ("backend/tests/test_redact.py", "an e-mail address"): 1,
    ("backend/tests/test_request_guard.py", "an address of a private network"): 6,
    # the authors of other projects, in their licences
    ("THIRD_PARTY_NOTICES.md", "an e-mail address"): 1,
    ("legal/OFL-1.1.txt", "an e-mail address"): 1,
    ("scripts/fetch-gpl-sources.sh", "an e-mail address"): 1,
    ("legal/gpl-source-pins.env", "a key"): 1,  # versions of the GPL sources, no key
}


def problems(path: str, data: bytes):
    """(line, kind) of what has no place here."""
    if kind := KINDS.get(Path(path).suffix.lower()):
        yield 0, kind
    elif data[8:12] != b"WEBP" and (kind := next((k for start, k in STARTS.items() if data.startswith(start)), None)):
        yield 0, kind
    if len(data) > MAX_BYTES:
        yield 0, f"a file over {MAX_BYTES // 1000} KB"
    if b"\0" in data:
        return
    for number, line in enumerate(data.decode("utf-8", "replace").split("\n"), 1):
        for kind, pattern in TEXT.items():
            if pattern.search(line):
                yield number, kind


def test():
    key, person = "gh" + "p_" + "a1B2" * 9, "C:\\Us" + "ers\\Somebody\\voice"
    seen = {
        "a.WAV": b"", "a.txt": b"RIFF\x10\0\0\0WAVE", "v.voicebox": b"", "k.md": key.encode(), "p.py": person.encode(),
        "m.md": ("somebody" + "@mail.org").encode(), "n.md": ("192." + "168.0.7").encode(), "big.txt": b"1 " * MAX_BYTES,
    }
    for path, data in seen.items():
        assert list(problems(path, data)), f"not seen: {path}"
    for text in ("C:\\Users\\you\\voice", "you@example.com", "logo@2x.png", "version 10.2.3", "0.123456 " * 100_000):
        assert not list(problems("a.md", text.encode())), f"seen for nothing: {text[:40]}"
    print("the check sees what it must see")


def main():
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                            capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    files = [path for path in listed if path and (ROOT / path).is_file()]
    if not files:
        sys.exit("git gives no file: nothing was checked")
    seen = [(path, line, kind) for path in files for line, kind in problems(path, (ROOT / path).read_bytes())]
    count = Counter((path, kind) for path, _, kind in seen)
    found = [(path, line, kind) for path, line, kind in seen if count[path, kind] > ACCEPTED.get((path, kind), 0)]
    for path, line, kind in found:
        print(f"{path}{f':{line}' if line else ''}: {kind}")
    print(f"{len(files)} files read, {len(found)} problems")
    sys.exit(bool(found))


if __name__ == "__main__":
    test() if "--test" in sys.argv else main()
