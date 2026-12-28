"""
Generation versions management module.

Each generation can have multiple audio versions: a clean (unprocessed)
version and any number of processed versions with different effects chains.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from pathlib import Path
from typing import List, Optional

import soundfile as sf
from sqlalchemy.orm import Session

from ..database import (
    GenerationVersion as DBGenerationVersion,
    Generation as DBGeneration,
)
from ..models import GenerationVersionResponse, EffectConfig
from .. import config

logger = logging.getLogger(__name__)


def _version_response(v: DBGenerationVersion) -> GenerationVersionResponse:
    """Convert a DB version row to a Pydantic response."""
    effects_chain = None
    if v.effects_chain:
        raw = json.loads(v.effects_chain)
        effects_chain = [EffectConfig(**e) for e in raw]
    return GenerationVersionResponse(
        id=v.id,
        generation_id=v.generation_id,
        label=v.label,
        audio_path=v.audio_path,
        effects_chain=effects_chain,
        source_version_id=v.source_version_id,
        is_default=v.is_default,
        created_at=v.created_at,
    )


def sound_length(audio_path: str) -> Optional[float]:
    """Seconds in a stored sound, or None when it cannot be read."""
    file = config.resolve_storage_path(audio_path)
    try:
        return sf.info(str(file)).duration if file is not None else None
    except sf.LibsndfileError:
        logger.warning("Could not read the length of %s", file)
        return None


def _show(generation_id: str, audio_path: str, db: Session) -> None:
    """Point the generation at the version now heard. Its length follows: a timbre can change the speed."""
    gen = db.query(DBGeneration).filter_by(id=generation_id).first()
    if not gen:
        return
    gen.audio_path = audio_path
    gen.duration = sound_length(audio_path) or gen.duration
    db.commit()


def list_versions(generation_id: str, db: Session) -> List[GenerationVersionResponse]:
    """List all versions for a generation."""
    versions = (
        db.query(DBGenerationVersion)
        .filter_by(generation_id=generation_id)
        .order_by(DBGenerationVersion.created_at)
        .all()
    )
    return [_version_response(v) for v in versions]


def get_version(version_id: str, db: Session) -> Optional[GenerationVersionResponse]:
    """Get a specific version by ID."""
    v = db.query(DBGenerationVersion).filter_by(id=version_id).first()
    if not v:
        return None
    return _version_response(v)


def get_default_version(generation_id: str, db: Session) -> Optional[GenerationVersionResponse]:
    """Get the default version for a generation."""
    v = (
        db.query(DBGenerationVersion)
        .filter_by(generation_id=generation_id, is_default=True)
        .first()
    )
    if not v:
        # Fallback: return the first version
        v = (
            db.query(DBGenerationVersion)
            .filter_by(generation_id=generation_id)
            .order_by(DBGenerationVersion.created_at)
            .first()
        )
    if not v:
        return None
    return _version_response(v)


def create_version(
    generation_id: str,
    label: str,
    audio_path: str,
    db: Session,
    effects_chain: Optional[List[dict]] = None,
    is_default: bool = False,
    source_version_id: Optional[str] = None,
) -> GenerationVersionResponse:
    """Create a new version for a generation.

    If ``is_default`` is True, all other versions for this generation
    are un-defaulted first.
    """
    if is_default:
        _clear_defaults(generation_id, db)

    version = DBGenerationVersion(
        id=str(uuid.uuid4()),
        generation_id=generation_id,
        label=label,
        audio_path=audio_path,
        effects_chain=json.dumps(effects_chain) if effects_chain else None,
        source_version_id=source_version_id,
        is_default=is_default,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    db.info.setdefault("made", []).append(version.id)  # what undo() takes back

    # If this version is the default, update the generation's audio_path
    if is_default:
        _show(generation_id, audio_path, db)

    return _version_response(version)


def undo_point(generation_id: str, db: Session) -> tuple:
    """What undo() needs to give the sound back as it is now."""
    shown = db.query(DBGenerationVersion).filter_by(generation_id=generation_id, is_default=True).first()
    gen = db.get(DBGeneration, generation_id)
    db.info["made"] = []
    return shown and shown.id, gen and gen.audio_path, gen and gen.duration


def undo(generation_id: str, before: tuple, db: Session) -> None:
    """Take back the versions this session made since undo_point(), with their files.

    The sound is given back first: a file held open by another program cannot be deleted. What another session made
    or is making meanwhile, like a timbre, stays. Call it in a thread: it can wait for one being made.
    """
    shown, audio_path, duration = before
    with _timbre_lock:
        db.rollback()
        db.expire_all()
        made = db.query(DBGenerationVersion).filter(DBGenerationVersion.id.in_(db.info.pop("made", []))).all()
        files = {config.resolve_storage_path(version.audio_path) for version in made}
        for version in made:
            db.delete(version)
        db.commit()
        left = db.query(DBGenerationVersion).filter_by(generation_id=generation_id).all()
        if not any(v.is_default for v in left) and not (shown and set_default_version(shown, db)):
            if gen := db.get(DBGeneration, generation_id):
                gen.audio_path, gen.duration = audio_path, duration
                db.commit()
        kept = {config.resolve_storage_path(path) for path in (*(v.audio_path for v in left), audio_path) if path}
        for file in files - kept - {None}:
            file.unlink(missing_ok=True)


def set_default_version(version_id: str, db: Session) -> Optional[GenerationVersionResponse]:
    """Set a version as the default for its generation."""
    version = db.query(DBGenerationVersion).filter_by(id=version_id).first()
    if not version:
        return None

    _clear_defaults(version.generation_id, db)
    version.is_default = True
    db.commit()
    db.refresh(version)

    # Update generation's audio_path to point to this version
    _show(version.generation_id, version.audio_path, db)

    return _version_response(version)


TIMBRE_LABEL = "timbre"
_timbre_lock = threading.Lock()  # two quick moves of a slider must not both become the version heard


def clean_take(every: List[GenerationVersionResponse]) -> Optional[GenerationVersionResponse]:
    """The take without any effect behind the version now heard."""
    by_id = {v.id: v for v in every}
    clean = next((v for v in every if v.is_default), None)
    while clean and clean.effects_chain:
        clean = by_id.get(clean.source_version_id or "")
    return clean or next((v for v in every if not v.effects_chain), None)


def set_timbre(generation_id: str, effects_chain: List[dict], db: Session) -> Optional[GenerationVersionResponse]:
    """Give a finished sound a timbre without generating it again. An empty chain gives the clean take back.

    Always computed from the clean take. The versions already made stay, and one made with the same timbre is
    used again. Returns None when the sound or its clean take is gone.
    """
    from ..utils.audio import load_audio, save_audio
    from ..utils.effects import apply_effects

    with _timbre_lock:
        db.expire_all()
        every = list_versions(generation_id, db)
        clean = clean_take(every)
        source = config.resolve_storage_path(clean.audio_path) if clean else None
        if source is None or not source.exists():
            return None
        if not effects_chain:
            return set_default_version(clean.id, db)

        wanted = [EffectConfig(**e) for e in effects_chain]
        for made in every:
            file = config.resolve_storage_path(made.audio_path)
            if made.source_version_id == clean.id and made.effects_chain == wanted and file and file.exists():
                return set_default_version(made.id, db)

        audio, sample_rate = load_audio(str(source), sample_rate=None)
        target = config.get_generations_dir() / f"{generation_id}_{uuid.uuid4().hex[:8]}.wav"
        save_audio(apply_effects(audio, sample_rate, effects_chain), str(target), sample_rate)
        return create_version(
            generation_id, TIMBRE_LABEL, config.to_storage_path(target), db, effects_chain, True, clean.id
        )


def delete_version(version_id: str, db: Session) -> bool:
    """Delete a version. Cannot delete the last remaining version."""
    version = db.query(DBGenerationVersion).filter_by(id=version_id).first()
    if not version:
        return False

    # Don't allow deleting the last version
    count = (
        db.query(DBGenerationVersion)
        .filter_by(generation_id=version.generation_id)
        .count()
    )
    if count <= 1:
        return False

    was_default = version.is_default
    gen_id = version.generation_id

    # Delete audio file
    audio_path = config.resolve_storage_path(version.audio_path)
    if audio_path is not None and audio_path.exists():
        audio_path.unlink()

    db.delete(version)
    db.commit()

    # If this was the default, promote the first remaining version
    if was_default:
        first = (
            db.query(DBGenerationVersion)
            .filter_by(generation_id=gen_id)
            .order_by(DBGenerationVersion.created_at)
            .first()
        )
        if first:
            first.is_default = True
            db.commit()
            _show(gen_id, first.audio_path, db)

    return True


def delete_versions_for_generation(generation_id: str, db: Session, commit: bool = True) -> int:
    """Delete all versions for a generation (used when deleting a generation).

    This runs as part of a wider cascade — deleting one generation, sweeping
    failed ones, or deleting a whole profile. A version file the OS won't let
    us remove (locked by playback on Windows) must not abort that cascade and
    strand the caller half-deleted, so the row goes regardless and the leaked
    file is logged. ``delete_version`` keeps raising, because a single
    user-initiated delete should fail loudly.

    Pass ``commit=False`` when the caller owns the transaction and will commit
    the whole cascade itself.
    """
    versions = (
        db.query(DBGenerationVersion)
        .filter_by(generation_id=generation_id)
        .all()
    )
    count = 0
    for v in versions:
        audio_path = config.resolve_storage_path(v.audio_path)
        if audio_path is not None and audio_path.exists():
            try:
                audio_path.unlink()
            except OSError:
                logger.warning(
                    "Could not delete version audio %s; removing the row anyway", audio_path
                )
        db.delete(v)
        count += 1
    if count > 0 and commit:
        db.commit()
    return count


def _clear_defaults(generation_id: str, db: Session) -> None:
    """Clear the is_default flag on all versions for a generation."""
    db.query(DBGenerationVersion).filter_by(
        generation_id=generation_id, is_default=True
    ).update({"is_default": False})
    db.flush()
