"""Make a voice from clips: the files, the work, what the screen shows."""

import asyncio
import io
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..clips import components, weights, work  # noqa: F401 components: the steps are registered
from ..database import get_db
from ..models import VoiceProfileCreate
from ..services import profiles

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/voice-from-clips", tags=["voice from clips"])


class Start(BaseModel):
    consent: bool = False


class Person(BaseModel):
    number: int = Field(..., ge=0)


class PartChange(BaseModel):
    words: Optional[str] = Field(None, max_length=1000)
    use: Optional[bool] = None


class Save(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


async def _do(action, *arguments):
    try:
        return await asyncio.to_thread(action, *arguments)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except work.Refused as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("")
async def list_jobs():
    return await _do(lambda: [work.view(job["id"]) for job in work.jobs()])


@router.post("")
async def create():
    return await _do(lambda: work.view(work.create()["id"]))


@router.get("/components")
async def list_components():
    """What must be downloaded once, with its size and its licence."""
    return await _do(weights.view)


@router.post("/components/download")
async def download_components():
    await _do(weights.start)
    return await _do(weights.view)


@router.post("/components/cancel")
async def cancel_components():
    await _do(weights.cancel)
    return await _do(weights.view)


@router.get("/{job_id}")
async def show(job_id: str):
    return await _do(work.view, job_id)


@router.delete("/{job_id}", status_code=204)
async def delete(job_id: str):
    await _do(work.delete, job_id)


@router.put("/{job_id}/clips")
async def add_clip(job_id: str, name: str, request: Request):
    """The file itself is the body: a long video is written once, straight to its folder."""
    try:
        clip = await work.add_clip(job_id, name, request.stream())
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except work.Refused as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {k: clip[k] for k in ("id", "name", "seconds", "refused", "done")}


@router.delete("/{job_id}/clips/{clip_id}", status_code=204)
async def remove_clip(job_id: str, clip_id: str):
    await _do(work.remove_clip, job_id, clip_id)


@router.post("/{job_id}/start")
async def start(job_id: str, data: Start):
    await _do(work.start, job_id, data.consent)
    return await _do(work.view, job_id)


@router.post("/{job_id}/cancel")
async def cancel(job_id: str):
    await _do(work.cancel, job_id)
    return await _do(work.view, job_id)


@router.put("/{job_id}/person")
async def choose_person(job_id: str, data: Person):
    await _do(work.choose_person, job_id, data.number)
    return await _do(work.view, job_id)


@router.put("/{job_id}/parts/{part_id}")
async def change_part(job_id: str, part_id: str, data: PartChange):
    await _do(work.change_part, job_id, part_id, data.words, data.use)
    return await _do(work.view, job_id)


@router.get("/{job_id}/voice")
async def hear_voice(job_id: str):
    """The voice made, saying a line of the last check. Watermarked like any other sound."""

    def find():
        path = work.folder(job_id) / "voice" / "said-0.wav"
        if not (work.load(job_id)["voice"] or {}).get("line") or not path.is_file():
            raise LookupError("This voice is not ready yet.")
        return path

    return FileResponse(await _do(find), media_type="audio/wav")


@router.post("/{job_id}/save")
async def save(job_id: str, data: Save, db: Session = Depends(get_db)):
    """Add the voice to the others. The person said yes before anything was computed."""
    job = await _do(work.load, job_id)
    if job_id in work._running:
        raise HTTPException(status_code=400, detail="Wait for the end of the work, or press Cancel.")
    if not job["consent"] or not job["picked"] or not (job["voice"] or {}).get("line"):
        raise HTTPException(status_code=400, detail="This voice is not ready yet.")
    try:
        profile = await profiles.create_profile(VoiceProfileCreate(name=data.name, consent=True), db)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    recording = work.folder(job_id) / "voice" / f"{job['picked']['name']}.wav"
    try:
        await profiles.add_profile_sample(profile.id, str(recording), job["picked"]["text"], db)
    except BaseException:
        await profiles.delete_profile(profile.id, db)  # never a voice without its recording
        raise
    try:
        await asyncio.to_thread(work.delete, job_id)  # the voice keeps its recording, the sound of the clips is not kept
    except Exception as error:  # the voice is there: never an error for the person. The message would name the file
        logger.warning("The clips of a saved voice could not be deleted: %s %s", type(error).__name__, getattr(error, "winerror", ""))
    return profile


@router.get("/{job_id}/clips/{clip_id}/{when}")
async def hear_clip(job_id: str, clip_id: str, when: str):
    """A clip before or after the voice was isolated."""

    def find():
        clip = work._clip(work.load(job_id), clip_id)
        path = work.folder(job_id) / when / f"{clip['id']}.flac"
        if when not in ("before", "after") or not path.is_file():
            raise LookupError("This sound is not ready yet.")
        return path

    return FileResponse(await _do(find), media_type="audio/flac")


@router.get("/{job_id}/parts/{part_id}")
async def hear_part(job_id: str, part_id: str):
    def cut():
        import soundfile as sf

        part = next((p for p in work.parts(job_id) if p.id == part_id), None)
        if part is None:
            raise LookupError("This part is not in the list any more.")
        sound, rate = work.sound_of(job_id, part)
        out = io.BytesIO()
        sf.write(out, sound, rate, format="WAV", subtype="PCM_16")
        return out.getvalue()

    return Response(await _do(cut), media_type="audio/wav")
