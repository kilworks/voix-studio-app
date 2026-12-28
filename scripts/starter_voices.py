"""The voices delivered with the application. They never enter git: every command takes their folder.

    python scripts/starter_voices.py clean <exported voices: folder or zip> <new folder> [--rename "Old=New"]
    python scripts/starter_voices.py check <folder>
    python scripts/starter_voices.py pack <folder> <Voix.Studio_starter-voices.zip>
    python scripts/starter_voices.py list <folder> <fingerprints.txt>
    python scripts/starter_voices.py installer <setup.exe> <fingerprints.txt> [--seven-zip 7z]

`clean` rebuilds each voice from nothing but its name, language, model, spoken text and sound: descriptions, dates,
pictures and notes inside the recordings stay behind. It prints the spoken texts, which a person must still read.
`list` writes the sha256 and the name of each voice, one per line. `installer` opens a finished installer and accepts
exactly the voices of that list, byte for byte: their number is the number of lines.
"""

import argparse
import hashlib
import io
import json
import re
import struct
import subprocess
import sys
import tempfile
import wave
import zipfile
from pathlib import Path

SUFFIX = ".voicebox.zip"
FOLDER = "starter-voices"  # its name inside the installer, read by backend/services/starter_voices.py
DESCRIPTION = "Included voice. Shared with the speaker's agreement for free use."
MODELS = ("qwen-tts-0.6B", "qwen-tts-1.7B", "chatterbox-turbo")
MEMBERS = ["manifest.json", "samples.json", "samples/reference.wav"]


def write_zip(target, members):
    """Same content, same bytes: no date, no name of the PC."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            archive.writestr(info, data)


def voice_bytes(name, language, model, text, params, frames):
    sound = io.BytesIO()
    with wave.open(sound, "wb") as out:
        out.setparams(params)
        out.writeframes(frames)
    manifest = {"version": "1.0", "profile": {"name": name, "description": DESCRIPTION, "language": language,
                                              "default_engine": "qwen", "recommended_model": model}, "has_avatar": False}
    voice = io.BytesIO()
    write_zip(voice, [("manifest.json", json.dumps(manifest, indent=2)),
                      ("samples.json", json.dumps({"reference.wav": text}, indent=2)),
                      ("samples/reference.wav", sound.getvalue())])
    return voice.getvalue()


def read_voice(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        profile = json.loads(archive.read("manifest.json"))["profile"]
        texts = json.loads(archive.read("samples.json"))
        if len(texts) != 1:
            raise SystemExit(f"{profile['name']}: one recording expected, {len(texts)} found")
        [(file, text)] = texts.items()
        with wave.open(io.BytesIO(archive.read(f"samples/{file}"))) as sound:
            params, frames = sound.getparams(), sound.readframes(sound.getnframes())
    if profile["recommended_model"] not in MODELS or not re.fullmatch(r"[\w .()-]{1,60}", profile["name"]):
        raise SystemExit(f"{profile['name']}: unexpected name or model")
    return profile["name"], profile["language"], profile["recommended_model"], text, params, frames


def exported(source):
    """Every voice of a folder or of a zip, whatever its place in it."""
    if source.is_dir():
        return [p.read_bytes() for p in sorted(source.rglob("*" + SUFFIX))]
    with zipfile.ZipFile(source) as archive:
        return [archive.read(n) for n in sorted(archive.namelist()) if n.endswith(SUFFIX)]


def clean(source, target, renames):
    target.mkdir(parents=True)  # refuses to write over an earlier folder
    for data in exported(source):
        name, *rest = read_voice(data)
        for old, new in renames:
            if name == old or name.startswith(old + " ("):
                name = new + name[len(old):]
        file = target / (name + SUFFIX)
        if file.exists():
            raise SystemExit(f"{name}: two voices with this name")
        file.write_bytes(voice_bytes(name, *rest))
        print(f"{name}: {rest[2]}")


def check(folder):
    """The voices of the folder, {file name: bytes}, or a refusal: each must be exactly what `clean` writes."""
    if not folder.is_dir():
        raise SystemExit(f"{folder} is not a folder")
    voices = {}
    for path in sorted(folder.iterdir()):
        if not path.name.endswith(SUFFIX) or not path.is_file():
            raise SystemExit(f"{path.name}: only {SUFFIX} files may be here")
        data = path.read_bytes()
        name, *rest = read_voice(data)
        if path.name != name + SUFFIX or data != voice_bytes(name, *rest):
            raise SystemExit(f"{path.name}: not cleaned, run: python scripts/starter_voices.py clean")
        voices[path.name] = data
    if not voices:
        raise SystemExit(f"{folder}: no voice in it")
    return voices


def pack(folder, target):
    write_zip(target, sorted(check(folder).items()))


def fingerprints(voices):
    return {name: hashlib.sha256(data).hexdigest() for name, data in voices.items()}


def write_list(folder, target):
    lines = [f"{digest}  {name}\n" for name, digest in fingerprints(check(folder)).items()]
    target.write_text("".join(lines), encoding="utf-8", newline="\n")


def read_list(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    wanted = {name: digest for digest, _, name in (line.partition("  ") for line in lines)}
    if not wanted or len(wanted) != len(lines) or not all(
            re.fullmatch("[0-9a-f]{64}", digest) and name.endswith(SUFFIX) for name, digest in wanted.items()):
        raise SystemExit(f"{path}: not a list made by the list command")
    return wanted


def installer(setup, wanted, seven_zip):
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([seven_zip, "x", "-y", f"-o{tmp}", str(setup)], check=True, stdout=subprocess.DEVNULL)
        problems = compare(Path(tmp), wanted)
    if problems:
        raise SystemExit("INSTALLER REFUSED: " + "; ".join(problems))
    print(f"{setup.name}: {len(wanted)} voices, nothing else")


def compare(unpacked, wanted):
    """Anything that is a voice, or sits in the voices folder, anywhere in the installer."""
    found = {p.relative_to(unpacked).as_posix(): p for p in unpacked.rglob("*")
             if p.is_file() and (FOLDER in p.relative_to(unpacked).parts or p.name.endswith(SUFFIX))}
    expected = {f"{FOLDER}/{name}": digest for name, digest in wanted.items()}
    problems = [f"{name} is missing" for name in sorted(expected.keys() - found.keys())]
    problems += [f"{name} should not be there" for name in sorted(found.keys() - expected.keys())]
    return problems + [f"{name} is another file" for name in sorted(found.keys() & expected.keys())
                       if hashlib.sha256(found[name].read_bytes()).hexdigest() != expected[name]]


def chunks(data):
    """Names of the blocks of a WAV: only fmt and data may remain."""
    names, at = [], 12
    while at + 8 <= len(data):
        names.append(data[at:at + 4])
        size = struct.unpack("<I", data[at + 4:at + 8])[0]
        at += 8 + size + size % 2
    return names


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("clean")
    one.add_argument("source", type=Path)
    one.add_argument("target", type=Path)
    one.add_argument("--rename", action="append", default=[], type=lambda text: tuple(text.split("=", 1)))
    commands.add_parser("check").add_argument("folder", type=Path)
    one = commands.add_parser("pack")
    one.add_argument("folder", type=Path)
    one.add_argument("target", type=Path)
    one = commands.add_parser("list")
    one.add_argument("folder", type=Path)
    one.add_argument("target", type=Path)
    one = commands.add_parser("installer")
    one.add_argument("setup", type=Path)
    one.add_argument("list", type=Path)
    one.add_argument("--seven-zip", default="7z")
    args = parser.parse_args()
    if args.command == "clean":
        clean(args.source, args.target, args.rename)
    elif args.command == "check":
        print(f"{len(check(args.folder))} voices, all clean")
    elif args.command == "pack":
        pack(args.folder, args.target)
    elif args.command == "list":
        write_list(args.folder, args.target)
    else:
        installer(args.setup, read_list(args.list), args.seven_zip)


if __name__ == "__main__":
    main()
