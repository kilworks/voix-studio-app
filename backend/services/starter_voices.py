"""The voices delivered with the application, loaded once and in the background: the application opens anyway.

The files are made by scripts/starter_voices.py and put next to the application by its installer; the desktop shell
gives their folder. Without it (sources, a build made without voices) there is nothing to do. See VOICES.md.
"""

import json
import logging
import os
import zipfile
from pathlib import Path

from ..database import ProfileSample, StarterVoice, VoiceProfile, get_db
from . import export_import, game_lines, profiles
from .task_queue import create_background_task

logger = logging.getLogger(__name__)

SUFFIX = ".voicebox.zip"
CODE = "included-voice-not-loaded"  # stable: reports and assistants rely on it
state = "none"


def start():
    global state
    folder = os.environ.get("VOIX_STUDIO_STARTER_VOICES")
    if folder:
        state = "loading"  # now: the screen may ask before the task begins, and stops asking on « none »
        create_background_task(_load_with_own_session(Path(folder)))


async def _load_with_own_session(folder):
    global state
    try:
        for db in get_db():  # one session, closed at the end
            await load(folder, db)
    except Exception:  # whatever it is, the person works without these voices
        _failed("open")
        state = "failed"


def _failed(step, file="", number=0):
    """The journal names the file. The error report, that people send, only gets its number, in alphabetical order."""
    logger.exception("%s: step %s, file %s %s", CODE, step, number, file,
                     extra={"report": f"{CODE}: step {step}, file {number}"})


def _texts(file):
    """What is said in this voice: it recognises one the person already has under another name."""
    with zipfile.ZipFile(file) as archive:
        return json.loads(archive.read("samples.json")).values()


async def load(folder, db):
    global state
    files = sorted(folder.glob("*" + SUFFIX), key=_name) if folder else []
    voices = {}  # a voice and its tones, together
    for file in files:
        voices.setdefault(game_lines.split_tone(_name(file))[0], []).append(file)
    state = "loading" if voices else "none"
    failed = False
    for name, group in voices.items():
        file, step = group[0], "compare"
        try:
            new = [f for f in group if not db.get(StarterVoice, _name(f))]
            if not new:
                continue
            # Some tones came before and none is left: the person deleted this voice, the rest of it stays out too.
            unwanted = len(new) < len(group) and not _has(name, db, included=True)
            if not unwanted:
                step, said = "read", set()
                for file in group:
                    said.update(_texts(file))
                step = "compare"
                unwanted = _has(name, db, included=False) or _has_text(said, db)
            for file in new:
                step = "add"
                if not unwanted:
                    await _add(file, db)
                step = "note"  # each one at once: a later tone that fails must not bring this one back
                db.add(StarterVoice(name=_name(file)))
                db.commit()
        except Exception:  # damaged file, full disk: the other voices still come, this one is tried again next time
            _failed(step, file.name, files.index(file) + 1)
            db.rollback()
            failed = True
    if voices:
        state = "failed" if failed else "ready"


def _name(file):
    return file.name[: -len(SUFFIX)]


def _has(voice, db, included):
    """Is there a profile of this voice, whatever its tone: one of ours, or one of the person's?"""
    return any(game_lines.split_tone(p.name)[0].casefold() == voice.casefold()
               for p in db.query(VoiceProfile).filter_by(included=included))


def _has_text(said, db):
    return db.query(ProfileSample).join(VoiceProfile, ProfileSample.profile_id == VoiceProfile.id).filter(
        VoiceProfile.included.is_(False), ProfileSample.reference_text.in_(said)).first() is not None


async def _add(file, db):
    name = _name(file)
    if any(p.name.casefold() == name.casefold() for p in db.query(VoiceProfile).filter_by(included=False)):
        return  # the person made it while the others were loading: theirs stays, ours does not come
    before = db.query(VoiceProfile).filter_by(name=name, included=True).first()
    if before:
        if db.query(ProfileSample).filter_by(profile_id=before.id).first():
            return  # loaded just before the program was closed
        await profiles.delete_profile(before.id, db)
    await export_import.import_profile_from_zip(file.read_bytes(), db, included=True)
