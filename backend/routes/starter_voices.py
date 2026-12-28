"""Where the loading of the voices delivered with the application stands."""

from fastapi import APIRouter

from ..services import starter_voices

router = APIRouter(tags=["starter voices"])


@router.get("/starter-voices")
async def get_starter_voices():
    """state: none (this copy has none), loading, ready or failed."""
    return {"state": starter_voices.state}
