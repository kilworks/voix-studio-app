"""CUDA backend management endpoints."""

import asyncio
import errno
import logging
import shutil
import sys
import tarfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from .. import nvidia_torch
from ..config import get_data_dir
from ..database import get_db
from ..services import engine_download, gpu_setup
from ..services.task_queue import create_background_task
from ..utils.progress import get_progress_manager

router = APIRouter()
_installing = asyncio.Lock()

logger = logging.getLogger(__name__)


@router.get("/backend/cuda-status")
async def get_cuda_status():
    """Get CUDA backend download/availability status."""
    from ..services import cuda

    return cuda.get_cuda_status()


@router.post("/backend/download-cuda")
async def download_cuda_backend():
    """Download the CUDA backend binary."""
    from ..services import cuda

    unsupported_reason = cuda.get_cuda_download_unsupported_reason()
    if unsupported_reason:
        raise HTTPException(status_code=409, detail=unsupported_reason)

    if cuda.get_cuda_binary_path() is not None:
        raise HTTPException(status_code=409, detail="CUDA backend already downloaded")

    progress_manager = get_progress_manager()
    existing = progress_manager.get_progress(cuda.PROGRESS_KEY)
    if existing and existing.get("status") == "downloading":
        raise HTTPException(status_code=409, detail="CUDA backend download already in progress")

    async def _download():
        try:
            await cuda.download_cuda_binary()
        except Exception as e:
            logger.error("CUDA download failed: %s", e)

    create_background_task(_download())
    return {"message": "CUDA backend download started", "progress_key": "cuda-backend"}


@router.get("/backend/gpu-setup")
async def get_gpu_setup():
    """What the first screen and the GPU page need to guide someone with, or without, an NVIDIA card."""
    from ..backends import speech_on_processor
    from ..services import accelerator, cuda
    from ..services.task_queue import is_idle

    card = await asyncio.to_thread(gpu_setup.nvidia)
    other = None if card else await asyncio.to_thread(gpu_setup.other_card)
    rule = gpu_setup.rule(card, other)
    report = accelerator.get_report()
    next_on_processor = report["selected"] == "cpu"
    loaded = await asyncio.to_thread(speech_on_processor)
    on_processor = next_on_processor if loaded is None else loaded
    # the pack made with a team build holds the package of recent cards only
    pack = gpu_setup.find_pack() if rule["pack"] == "cu128" else []
    # a build without a pack of its own still takes the official PyTorch: nothing is wrong then
    problem = None if _downloadable(rule) and gpu_setup.no_engine() == "no_engine" else gpu_setup.pack_problem(pack)
    return {
        "nvidia": {"name": card[0], "vram_mb": card[1]} if card else None,
        "installed": (cuda.get_cuda_binary_path() is not None and _engine_is_ours(cuda.get_cuda_dir()))
        or nvidia_torch.installed(get_data_dir()) is not None,
        # the official PyTorch, fetched by this PC when the person asks; None where no package fits
        "engine": {**engine_download.status(rule["pack"]), "idle": is_idle()} if _downloadable(rule) else None,
        "has_pack": bool(_accepted_sha256()),
        "outdated": not gpu_setup.no_engine()
        and cuda.get_cuda_binary_path() is not None
        and not _engine_is_ours(cuda.get_cuda_dir()),
        "active": cuda.is_cuda_active(),
        "pack": str(pack[0].parent) if pack else None,
        "pack_pieces": len(pack),
        "pack_problem": {"code": problem[0], "part": problem[1]} if problem else None,
        "recommended_size": gpu_setup.recommended_size(card),
        "large_model_ram_gb": gpu_setup.large_model_ram_gb(),
        "card_usable": rule["pack"] is not None,
        "other_card": other[1] if other else None,
        "note_en": rule["note_en"],
        "checking": report["status"] == "pending",
        "device": "cpu" if on_processor else "card",
        # a sentence in progress ends where it began
        "changing": report["status"] != "pending" and on_processor != next_on_processor,
        "preference": report["preference"],
        "preference_locked": report["preference_source"] in ("env", "force_cpu_env"),
        "fallback": report["reason_code"] if report["fallback_to_cpu"] else None,
        "seconds_with_card": gpu_setup.SECONDS_WITH_CARD,
        "seconds_without": gpu_setup.SECONDS_WITHOUT,
    }


@router.post("/backend/speed-test")
async def speed_test(model_size: str = Query(pattern="^(1.7B|0.6B)$"), db: Session = Depends(get_db)):
    """Say one sentence with the person's first voice and return how long it took on which device."""
    from ..services.speed_test import run

    return await run(db, model_size)


def _downloadable(rule) -> bool:
    return rule["pack"] is not None and sys.platform == "win32"


@router.post("/backend/gpu-engine", status_code=202)
async def download_gpu_engine():
    """Fetch PyTorch for the card of this PC from pytorch.org. The caller chooses nothing: the table does."""
    from ..services import cuda

    rule = gpu_setup.rule(await asyncio.to_thread(gpu_setup.nvidia))
    if not _downloadable(rule):
        raise HTTPException(status_code=409, detail={"code": "no_card"})
    if cuda.is_cuda_active():
        raise HTTPException(status_code=409, detail={"code": "in_use"})
    return {"started": engine_download.begin(rule["pack"])}


@router.delete("/backend/gpu-engine")
async def cancel_gpu_engine():
    """Stop the download and delete what was received."""
    engine_download.cancel()
    return {"cancelled": True}


def _accepted_sha256() -> str:
    return gpu_setup.expected()[0]


@router.post("/backend/cuda/import")
async def import_gpu_pack(file: list[UploadFile] = File(...)):
    """Install the graphics card engine from the pack of this build: one file, or all its pieces."""
    return await _install([(item.filename or "", item.file) for item in file])


@router.post("/backend/cuda/import-found")
async def import_found_gpu_pack():
    """Same, from what the application found itself: no path comes from the caller."""
    paths = gpu_setup.find_pack()
    if not paths:
        raise HTTPException(status_code=404, detail={"code": "missing", "part": gpu_setup.PACK_NAME})
    handles = [path.open("rb") for path in paths]
    try:
        return await _install([(path.name, handle) for path, handle in zip(paths, handles)])
    finally:
        for handle in handles:
            handle.close()


def _engine_is_ours(target) -> bool:
    """The engine on disk came from the pack made with this build (not from an earlier one)."""
    if gpu_setup.no_engine():  # the application refuses every engine then, see pinned_pack in main.rs
        return False
    expected = _accepted_sha256()
    try:
        return not expected or (target / "pack.sha256").read_text(encoding="ascii").strip() == expected
    except OSError:
        return False


async def _install(sources):
    from ..services import cuda

    target = cuda.get_cuda_dir()
    if cuda.is_cuda_active():  # this very engine is running
        raise HTTPException(status_code=409, detail="engine_in_use")
    if _installing.locked():
        raise HTTPException(status_code=409, detail="already_installing")
    async with _installing:
        archive = target.parent / "gpu-pack.part"
        try:
            digest = await asyncio.to_thread(gpu_setup.assemble, sources, archive)
            await asyncio.to_thread(_extract, archive, target)
            (target / "pack.sha256").write_text(digest, encoding="ascii")
        except gpu_setup.PackError as error:
            logger.error("Graphics engine files refused (%s): %s", error.code, Path(error.part).name, exc_info=True)
            raise HTTPException(status_code=400, detail={"code": error.code, "part": error.part}) from error
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            raise HTTPException(status_code=400, detail={"code": "disk", "part": ""}) from error
        finally:
            archive.unlink(missing_ok=True)
    return {"installed": True}


def _extract(archive, target):
    """All or nothing: unpack aside, then swap. A cut install leaves no half engine to be launched."""
    fresh = target.parent / f"{target.name}.new"
    shutil.rmtree(fresh, ignore_errors=True)  # left by an install that was killed
    fresh.mkdir(parents=True)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(fresh, filter="data")
        # the old engine is set aside, not deleted: if the new one cannot take its place it comes back
        aside = target.parent / f"{target.name}.old"
        shutil.rmtree(aside, ignore_errors=True)
        if target.exists():
            target.rename(aside)  # fails here, engine untouched, if one of its files is open
        try:
            fresh.rename(target)
        except OSError:
            if aside.exists():
                aside.rename(target)
            raise
        shutil.rmtree(aside, ignore_errors=True)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)


@router.delete("/backend/cuda")
async def delete_cuda_backend():
    """Delete the downloaded CUDA backend binary."""
    from ..services import cuda

    if cuda.is_cuda_active():
        raise HTTPException(
            status_code=409,
            detail="Cannot delete CUDA backend while it is active. Switch to CPU first.",
        )

    deleted = await cuda.delete_cuda_binary()
    if not deleted:
        raise HTTPException(status_code=404, detail="No CUDA backend found to delete")

    return {"message": "CUDA backend deleted"}


@router.get("/backend/cuda-progress")
async def get_cuda_download_progress():
    """Get CUDA backend download progress via Server-Sent Events."""
    progress_manager = get_progress_manager()

    async def event_generator():
        async for event in progress_manager.subscribe("cuda-backend"):
            yield event

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
