"""Game lines endpoints."""

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import config
from ..database import Generation as DBGeneration
from ..database import ProfileSample as DBProfileSample
from ..database import get_db
from ..services import game_lines, speakers

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game lines"])


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)


class Cast(BaseModel):
    character: str = Field(..., max_length=80)
    voice: str = Field(..., max_length=100)


class LineEdit(BaseModel):
    version: int
    character: Optional[str] = Field(None, max_length=80)
    text: Optional[str] = Field(None, max_length=500)
    tone: Optional[str] = Field(None, max_length=40)
    chosen: Optional[str] = Field(None, max_length=64)


class NewLine(BaseModel):
    id: str = Field(..., max_length=64)
    character: str = Field("", max_length=80)
    text: str = Field(..., max_length=500)
    tone: str = Field("neutral", max_length=40)


class LineModel(BaseModel):
    engine: str
    model_size: Optional[str] = None


class Generate(BaseModel):
    mode: str = Field("changed", pattern="^(all|changed)$")
    takes: int = Field(1, ge=1, le=3)
    ids: Optional[list[str]] = None
    model_size: Optional[str] = Field(None, pattern="^(1\\.7B|0\\.6B)$")
    engine: str = Field("qwen", pattern="^(qwen|added-copy-[a-z0-9-]{1,39})$")
    # the model decided on screen for each voice (profile id); a voice not named here brings its own
    models: dict[str, LineModel] = {}


def _raise(error: Exception):
    if isinstance(error, game_lines.Conflict):
        raise HTTPException(status_code=409, detail={"message": str(error), "current": error.current})
    raise HTTPException(status_code=404 if isinstance(error, LookupError) else 400, detail=str(error))


@router.get("/voices")
def list_voices(db: Session = Depends(get_db)):
    return game_lines.voices(db)


@router.get("/projects")
def list_projects():
    return game_lines.projects()


@router.post("/projects")
def create_project(data: ProjectCreate):
    try:
        game_lines.create(data.name.strip())
    except ValueError as error:
        _raise(error)


@router.get("/projects/{name}")
def get_project(name: str, db: Session = Depends(get_db)):
    try:
        return game_lines.view(db, name)
    except (ValueError, LookupError) as error:
        _raise(error)


@router.post("/projects/{name}/import")
async def import_table(name: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(status_code=413, detail="Table too large.")
    try:
        return game_lines.import_table(db, name, file.filename or "", raw)
    except (ValueError, LookupError, RecursionError) as error:
        _raise(error)


@router.put("/projects/{name}/cast")
def set_cast(name: str, data: Cast):
    try:
        game_lines.set_cast(name, data.character, data.voice)
    except (ValueError, LookupError) as error:
        _raise(error)


@router.post("/projects/{name}/lines")
def add_line(name: str, data: NewLine):
    try:
        game_lines.add_line(name, data.model_dump())
    except (ValueError, LookupError) as error:
        _raise(error)


@router.put("/projects/{name}/lines/{line_id}")
def edit_line(name: str, line_id: str, data: LineEdit):
    try:
        game_lines.edit_line(name, line_id, data.version, data.model_dump(exclude={"version"}, exclude_none=True))
    except (ValueError, LookupError, game_lines.Conflict) as error:
        _raise(error)


@router.post("/projects/{name}/generate")
async def generate(name: str, data: Generate, db: Session = Depends(get_db)):
    try:
        return await game_lines.generate(db, name, data.mode, data.takes, data.ids, data.engine, data.model_size,
                                         {voice: model.model_dump() for voice, model in data.models.items()})
    except (ValueError, LookupError) as error:
        _raise(error)


@router.post("/speakers")
async def check_speakers(file: UploadFile = File(...)):
    """Warn before a voice is made from a recording where several people talk."""
    data = await file.read(60_000_000)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / ("recording" + Path(file.filename or "x.wav").suffix[:8])
        path.write_bytes(data)
        try:
            return {"several": await asyncio.to_thread(speakers.several_speakers, path)}
        except Exception as error:  # unreadable audio or encoder not downloadable
            logger.exception("Counting the people in a recording: %s bytes of %s", len(data), path.suffix)
            raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/likeness/{generation_id}")
async def get_likeness(generation_id: str, db: Session = Depends(get_db)):
    take = db.get(DBGeneration, generation_id)
    sound = config.resolve_storage_path(take.audio_path) if take and take.audio_path else None
    references = tuple(
        str(path)
        for sample in (db.query(DBProfileSample).filter_by(profile_id=take.profile_id) if take else [])
        if (path := config.resolve_storage_path(sample.audio_path)) and path.is_file()
    )
    if not sound or not sound.is_file() or not references:
        raise HTTPException(status_code=404, detail="Nothing to compare.")
    return await asyncio.to_thread(speakers.likeness, str(sound), references)


@router.get("/projects/{name}/zip")
def download_zip(name: str, rate: int = 24000, db: Session = Depends(get_db)):
    try:
        data = game_lines.export_zip(db, name, rate)
    except (ValueError, LookupError) as error:
        _raise(error)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.zip"})
