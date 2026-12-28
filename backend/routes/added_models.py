"""Adding a voice model: look at it first, then add what was shown."""

import asyncio
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .. import models
from ..services import added_models
from ..utils.problems import ERROR_CODE
from .models import _ensure_room, trigger_model_download

router = APIRouter(prefix="/models/added", tags=["added models"])


class Source(BaseModel):
    source: Literal["hub", "folder", "server"]
    place: str = Field(..., min_length=1, max_length=1000, description="Hugging Face name, folder, or server address")
    # hub: the version that was shown
    revision: Optional[str] = Field(None, pattern="^[0-9a-f]{40}$")
    # server
    name: str = Field("", max_length=80)
    model: str = Field("", max_length=200)
    voices: str = Field("", max_length=5000, description="Names separated by commas")
    copies: bool = Field(False, description="The server reads ref_audio and ref_text")
    leaving_accepted: bool = Field(False, description="The person read that text and recordings leave this PC")


async def _look(data: Source) -> dict:
    try:
        if data.source == "hub":
            return await asyncio.to_thread(added_models.inspect_hub, data.place, data.revision)
        if data.source == "folder":
            return await asyncio.to_thread(added_models.inspect_folder, data.place)
        return added_models.inspect_server(data.place, data.model, data.voices, data.copies, data.name)
    except added_models.Refused as refused:
        raise HTTPException(status_code=400, detail=str(refused)) from refused


def _shown(found: dict) -> models.AddedModel:
    return models.AddedModel(**{**found, "commercial_use": added_models.commercial_use(found["licence"])})


@router.post("/look", response_model=models.AddedModel)
async def look(data: Source):
    """What this model is and allows. Downloads no weights and adds nothing."""
    return _shown(await _look(data))


@router.post("", response_model=models.AddedModel)
async def add(data: Source, x_server_key: Annotated[Optional[str], Header()] = None):
    """The key of a server comes in a header: a refused body is repeated in the answer, a header never is."""
    from ..backends import forget_tts_backend

    found = await _look(data)
    try:
        key = added_models.checked_key(x_server_key or "") if data.source == "server" else ""
    except added_models.Refused as refused:
        raise HTTPException(status_code=400, detail=str(refused)) from refused
    if found.get("leaves_pc") and not data.leaving_accepted:
        raise HTTPException(
            status_code=400,
            detail="This server is not on this PC: the text, and the recording of a copied voice, will be sent to it. Accept that first.",
            headers={ERROR_CODE: "server-not-accepted"},
        )
    if data.source == "hub":
        from ..backends import ModelConfig

        _ensure_room(ModelConfig(found["name"], found["name"], "", found["repo"], size_mb=found["size_mb"]))
    try:
        entry = await asyncio.to_thread(added_models.add, found, key)
    except added_models.Refused as refused:
        raise HTTPException(status_code=409, detail=str(refused)) from refused
    await asyncio.to_thread(forget_tts_backend, entry["id"])  # the one of the same model before it was removed
    if data.source == "hub":
        await trigger_model_download(models.ModelDownloadRequest(model_name=entry["id"]))
    return _shown(entry)
