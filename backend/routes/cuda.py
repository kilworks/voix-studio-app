"""CUDA backend management endpoints."""

import logging

import asyncio
import errno
import shutil
import tarfile

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from ..services import gpu_setup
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
    from ..services import cuda

    card = await asyncio.to_thread(gpu_setup.nvidia)
    pack = gpu_setup.find_pack()
    problem = gpu_setup.pack_problem(pack)
    return {
        "nvidia": {"name": card[0], "vram_mb": card[1]} if card else None,
        "installed": cuda.get_cuda_binary_path() is not None and _engine_is_ours(cuda.get_cuda_dir()),
        "outdated": cuda.get_cuda_binary_path() is not None and not _engine_is_ours(cuda.get_cuda_dir()),
        "active": cuda.is_cuda_active(),
        "pack": str(pack[0].parent) if pack else None,
        "pack_pieces": len(pack),
        "pack_problem": {"code": problem[0], "part": problem[1]} if problem else None,
        "unsupported": gpu_setup.unsupported(card),
        "recommended_size": gpu_setup.recommended_size(card),
        "too_small": bool(card) and card[1] < gpu_setup.SMALL_CARD_MB,
        "seconds_with_card": gpu_setup.SECONDS_WITH_CARD,
        "seconds_without": gpu_setup.SECONDS_WITHOUT,
    }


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
