"""Game lines: a table of lines, one voice per character, generated through the normal queue.

A project is one JSON file in the data directory. The sounds are ordinary generations: a take is
up to date while its text and voice profile still match the line, so a changed line (or a changed
voice) is redone and nothing else is.
"""

import csv
import functools
import hashlib
import io
import json
import logging
import os
import re
import threading
import time
import unicodedata
import zipfile

import numpy as np
import soundfile as sf

from fastapi import HTTPException

from .. import config, models
from ..database import Generation as DBGeneration
from ..database import GenerationVersion as DBGenerationVersion
from ..database import VoiceProfile as DBVoiceProfile
from ..tuning import MAX_LINES, MAX_TEXT, OLD_TONES, TONE_ALIASES as ALIASES, TONES
from ..utils.problems import CANCELLED, explain
from ..utils.synthetic import COMMENT, write_tagged
from .profiles import own_model

logger = logging.getLogger(__name__)

COLUMNS = {"id": ("identifiant", "id"), "character": ("personnage", "character"),
           "text": ("texte", "text"), "tone": ("ton", "tone")}


# one change of a project file at a time: routes run in several threads
_lock = threading.RLock()


def _locked(work):
    """Read, change and write a project without anyone else in between."""

    @functools.wraps(work)
    def one_at_a_time(*args, **kwargs):
        with _lock:
            return work(*args, **kwargs)

    return one_at_a_time


class Conflict(Exception):
    def __init__(self, current):
        super().__init__("This line was changed somewhere else.")
        self.current = current


def tone_name(value: str, old: bool = False):
    """The tone a word means, or None. ``old`` also reads the tones that are no longer offered."""
    plain = unicodedata.normalize("NFKD", value.strip().lower()).encode("ascii", "ignore").decode()
    if not plain and value.strip():
        return None
    plain = ALIASES.get(plain, plain)
    return plain if plain in TONES or (old and plain in OLD_TONES) else None


def split_tone(name: str):
    """« Name (tone) » -> (Name, tone). Anything else is a whole name, without tone."""
    match = re.fullmatch(r"(.+?) \(([^()]+)\)", name)
    tone = tone_name(match.group(2), old=True) if match else None
    return (match.group(1), tone) if tone else (name, None)


def voices(db):
    """Profiles named « Name (tone) » are one voice « Name » with several tones."""
    found: dict = {}
    for profile in db.query(DBVoiceProfile).order_by(DBVoiceProfile.name):
        # only cloned voices can speak a line with the cloning engines offered here
        if getattr(profile, "voice_type", "cloned") not in (None, "cloned"):
            continue
        name, tone = split_tone(profile.name)
        if (tone or "neutral") in found.get(name, {}):
            # « Guard » and « Guard (neutral) » are two voices: neither replaces the other
            name, tone = profile.name, None
        found.setdefault(name, {})[tone or "neutral"] = profile.id
    return [{"name": name, "tones": tones} for name, tones in found.items()]


def _valid_name(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9À-ÿ](?:[A-Za-z0-9À-ÿ _-]{0,38}[A-Za-z0-9À-ÿ_-])?", value)) and not re.fullmatch(
        r"(?i)con|prn|aux|nul|com\d|lpt\d", value)


def _valid_id(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?", value)) and not re.fullmatch(
        r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", value)


def _path(name: str):
    if not _valid_name(name):
        raise ValueError("Project name: letters, digits, spaces, - or _ (40 at most).")
    folder = config.get_data_dir() / "game_lines"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{name}.json"


def projects():
    return sorted(p.stem for p in (config.get_data_dir() / "game_lines").glob("*.json"))


def load(name: str) -> dict:
    path = _path(name)
    backup = path.with_suffix(".bak")
    if not path.exists() and not backup.exists():
        raise LookupError("Unknown project.")
    with _lock:
        for candidate in (path, backup):
            try:
                project = json.loads(candidate.read_text(encoding="utf-8"))
                for line in project.get("lines", []):  # a project made by an older version
                    line["tone"] = tone_name(line["tone"], old=True) or line["tone"]
                return project
            except (OSError, ValueError):
                logger.exception("Opening a game project: a readable %s file expected, %s bytes found", candidate.suffix,
                                 candidate.stat().st_size if candidate.exists() else "no file, 0")
    raise ValueError("This project file is damaged and has no usable copy.")


def save(name: str, project: dict) -> None:
    path = _path(name)
    data = json.dumps(project, ensure_ascii=False, indent=1).encode("utf-8")
    with _lock:
        # written and forced to disk before it takes the place of the previous one, which is kept
        for target in (path.with_suffix(".bak"), path):
            tmp = target.with_suffix(target.suffix + ".tmp")
            with open(tmp, "wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, target)


@_locked
def create(name: str) -> None:
    if not _path(name).exists():
        save(name, {"cast": {}, "lines": []})


def parse(filename: str, raw: bytes):
    """Rows of a CSV or JSON table. A faulty row keeps its error instead of failing the table."""
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("cp1252", "replace")
    if filename.lower().endswith(".json"):
        rows = json.loads(content)
        if isinstance(rows, dict):
            rows = rows.get("lines") or rows.get("repliques")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("The JSON must be a list of objects.")
    else:
        header = content.split("\n", 1)[0]
        delimiter = max(",;\t", key=header.count)  # French Excel writes semicolons
        try:
            rows = list(csv.DictReader(io.StringIO(content, newline=""), delimiter=delimiter))
        except csv.Error as error:
            raise ValueError(f"Unreadable CSV: {error}") from error
    if not rows:
        raise ValueError("The table is empty.")
    if len(rows) > MAX_LINES:
        raise ValueError(f"Too many lines: {MAX_LINES} at most.")
    parsed, seen = [], set()
    for row in rows:
        row = {str(k).strip().lower(): v for k, v in row.items()}
        line = {key: str(next((row[n] for n in names if row.get(n) is not None), "")).strip()
                for key, names in COLUMNS.items()}
        line["text"] = line["text"].encode("utf-8", "replace").decode()
        if not _valid_id(line["id"]) or line["id"].casefold() in seen:
            continue_with = None
        else:
            continue_with = line
        seen.add(line["id"].casefold())
        parsed.append(continue_with or {**line, "rejected": True})
    return parsed


@_locked
def import_table(db, name: str, filename: str, raw: bytes) -> dict:
    """Merge a table: add new lines, update changed ones, delete nothing."""
    project = load(name)
    # ids name the files: « Hello » and « hello » would be one file on Windows, so they are one line
    lines = {line["id"].casefold(): line for line in project["lines"]}
    known = {voice["name"] for voice in voices(db)}
    added = changed = rejected = 0
    for row in parse(filename, raw):
        if row.pop("rejected", False):
            rejected += 1
            continue
        row["tone"] = tone_name(row["tone"]) or row["tone"][:40]
        old = lines.get(row["id"].casefold())
        if old:
            row["id"] = old["id"]
        if not old:
            project["lines"].append({**row, "version": 1, "chosen": "", "takes": []})
            added += 1
        elif any(old[k] != row[k] for k in ("character", "text", "tone")):
            old.update(row, version=old["version"] + 1)
            changed += 1
        if row["character"] in known:
            project["cast"].setdefault(row["character"], row["character"])
    save(name, project)
    return {"added": added, "changed": changed, "rejected": rejected}


@_locked
def set_cast(name: str, character: str, voice: str) -> None:
    project = load(name)
    project["cast"][character] = voice
    save(name, project)


@_locked
def edit_line(name: str, line_id: str, version: int, changes: dict) -> None:
    """Change a line only if nobody changed it since it was read."""
    project = load(name)
    line = next((x for x in project["lines"] if x["id"] == line_id), None)
    if not line:
        raise LookupError("Unknown line.")
    if line["version"] != version:
        raise Conflict(line)
    if "text" in changes and not 0 < len(changes["text"].strip()) <= MAX_TEXT:
        raise ValueError(f"A line needs 1 to {MAX_TEXT} characters.")
    line.update({k: v for k, v in changes.items() if k in ("character", "text", "tone", "chosen")})
    line["version"] += 1
    save(name, project)


@_locked
def add_line(name: str, line: dict) -> None:
    """One line typed by hand, for someone without a table yet."""
    project = load(name)
    if not _valid_id(line["id"]) or any(x["id"].casefold() == line["id"].casefold() for x in project["lines"]):
        raise ValueError("Line id: letters, digits, . - _ and not already used.")
    if not 0 < len(line["text"].strip()) <= MAX_TEXT:
        raise ValueError(f"A line needs 1 to {MAX_TEXT} characters.")
    project["lines"].append({**line, "tone": tone_name(line["tone"]) or "neutral", "version": 1, "chosen": "", "takes": []})
    save(name, project)


def _target(project, by_name, line):
    """(profile_id, problem) for a line: the voice of its character in the tone asked.

    A tone no longer offered has both: the voice of the takes already made, and why no new one is.
    """
    voice = project["cast"].get(line["character"], "")
    tones = by_name.get(voice)
    if not tones:
        return "", "no_voice"
    tone = tone_name(line["tone"], old=True)
    if tone not in tones:
        return "", "no_tone"  # never replaced by another tone in silence
    if not 0 < len(line["text"]) <= MAX_TEXT:
        return "", "bad_text"
    return tones[tone], "old_tone" if tone in OLD_TONES else ""


def view(db, name: str) -> dict:
    project = load(name)
    by_name = {voice["name"]: voice["tones"] for voice in voices(db)}
    ids = [take for line in project["lines"] for take in line["takes"]]
    found = {g.id: g for g in db.query(DBGeneration).filter(DBGeneration.id.in_(ids))} if ids else {}
    # the timbre heard in each take, and the one now kept with its voice
    heard = {v.generation_id: json.loads(v.effects_chain or "[]") for v in db.query(DBGenerationVersion).filter(
        DBGenerationVersion.generation_id.in_(ids), DBGenerationVersion.is_default)} if ids else {}
    kept = {p.id: json.loads(p.effects_chain or "[]") for p in db.query(DBVoiceProfile)}
    lines = []
    for line in project["lines"]:
        profile_id, problem = _target(project, by_name, line)
        # a take stopped by the person never existed: the line is to do again, not failed
        takes = [found[i] for i in line["takes"] if i in found and found[i].error != CANCELLED]
        current = [t for t in takes if t.profile_id == profile_id and t.text == line["text"]]
        ok = [t for t in current if t.status == "completed"]
        chosen = next((t for t in ok if t.id == line["chosen"]), ok[-1] if ok else None)
        if problem == "old_tone" and chosen:
            problem = ""
        if problem:
            state = "blocked"
        elif line.get("error") and not ok:
            state = "failed"
        elif any(t.status not in ("completed", "failed") for t in current):
            state = "queued"
        elif chosen:
            state = "ok"
        elif current:
            state = "failed"
        else:
            state = "stale" if takes else "todo"
        lines.append({**{k: line[k] for k in ("id", "character", "text", "tone", "version")},
                      "state": state, "problem": problem,
                      "running": [t.id for t in current if t.status not in ("completed", "failed")], "chosen": chosen.id if chosen else "",
                      "takes": [{"id": t.id, "duration": t.duration or 0,
                                 # what to apply to follow the voice; null when it already sounds like it
                                 "timbre": kept[profile_id] if heard.get(t.id, []) != kept[profile_id] else None}
                                for t in ok],
                      "error": line.get("error") or (explain(current[-1].error) if current else "") if state == "failed" else ""})
    characters = sorted({line["character"] for line in project["lines"]})
    return {"name": name, "lines": lines,
            "characters": [{"name": c, "voice": project["cast"].get(c, "")} for c in characters]}


@_locked
def _update_line(name: str, line_id: str, take: str | None = None, error: str | None = None) -> None:
    project = load(name)
    line = next((x for x in project["lines"] if x["id"] == line_id), None)
    if not line:
        return  # removed meanwhile
    if take:
        line["takes"].append(take)
        line["chosen"] = ""
    if error is not None:
        line["error"] = error
    save(name, project)


def _model_for(db, profile_id: str, engine: str, model_size: str | None, asked: dict) -> dict:
    """The model asked for this voice, taken as it is; else its own engine, with the size asked for the project first."""
    if profile_id in asked:
        return asked[profile_id]
    own_engine, own_size = own_model(db.get(DBVoiceProfile, profile_id))
    return {"engine": own_engine or engine, "model_size": model_size or own_size}


async def generate(db, name: str, mode: str, takes: int, ids, engine: str, model_size: str | None = None,
                   asked: dict | None = None) -> dict:
    """``mode`` « all » redoes everything, « changed » only what has no up-to-date sound."""
    from ..routes.generations import generate_speech

    state = {line["id"]: line["state"] for line in view(db, name)["lines"]}
    project = load(name)
    by_name = {voice["name"]: voice["tones"] for voice in voices(db)}
    queued, skipped = 0, 0
    for line in project["lines"]:
        if (ids is not None and line["id"] not in ids) or state[line["id"]] == "queued":
            continue
        if mode != "all" and state[line["id"]] == "ok":
            continue
        profile_id, problem = _target(project, by_name, line)
        if problem:
            skipped += 1
            continue
        _update_line(name, line["id"], error="")
        model = _model_for(db, profile_id, engine, model_size, asked or {})
        try:
            for _ in range(takes):
                generation = await generate_speech(models.GenerationRequest(
                    profile_id=profile_id, text=line["text"], language="en",
                    **model, require_downloaded=True), db)
                _update_line(name, line["id"], take=generation.id)
                queued += 1
        except HTTPException as refused:
            # the reason is shown on the line: it can name the voice, so it stays out of the log
            logger.error("Asking for a game line: refused with status %s (engine %s, size %s)", refused.status_code,
                         model["engine"], model["model_size"])
            detail = refused.detail if isinstance(refused.detail, str) else str(refused.detail.get("message", refused.detail))
            if refused.status_code == 409:  # the model is missing: every line would fail the same way
                raise
            _update_line(name, line["id"], error=detail[:300])
            skipped += 1
    return {"queued": queued, "skipped": skipped}


def export_zip(db, name: str, rate: int = 24000) -> bytes:
    """One WAV per line, named by its id, and the list file."""
    if rate not in (24000, 48000):
        raise ValueError("Export rate: 24000 or 48000.")
    project = load(name)
    shown = view(db, name)
    out, listing = io.BytesIO(), []
    by_profile = {p.id: p.name for p in db.query(DBVoiceProfile)}
    with zipfile.ZipFile(out, "w") as archive:
        for line in shown["lines"]:
            entry = {"id": line["id"], "character": line["character"], "text": line["text"], "tone": line["tone"],
                     "status": "ready" if line["chosen"] else "failed" if line["state"] == "failed" else "missing"}
            take = db.get(DBGeneration, line["chosen"]) if line["chosen"] else None
            source = config.resolve_storage_path(take.audio_path) if take else None
            if source and source.is_file():
                audio, source_rate = sf.read(source, dtype="float32")
                comment = COMMENT
                if rate != source_rate:
                    import soxr

                    audio = np.clip(soxr.resample(audio, source_rate, rate), -1, 1)
                    comment += f" Resampled from {source_rate} to {rate} Hz, no quality gain."
                data = io.BytesIO()
                write_tagged(data, audio, rate, comment)
                archive.writestr(f"{line['id']}.wav", data.getvalue())
                entry.update(file=f"{line['id']}.wav", voice=by_profile.get(take.profile_id, ""),
                             date=take.created_at.isoformat(timespec="seconds"),
                             sha256=hashlib.sha256(data.getvalue()).hexdigest(), sample_rate=rate)
                if rate != source_rate:
                    entry["note"] = f"resampled from {source_rate} Hz, no quality gain"
            elif line["chosen"]:
                entry["status"] = "missing"
            listing.append(entry)
        archive.writestr("lines.json", json.dumps(
            {"synthetic_voice": True, "project": project.get("name", name),
             "exported": time.strftime("%Y-%m-%d %H:%M:%S"), "lines": listing}, ensure_ascii=False, indent=1))
    return out.getvalue()
