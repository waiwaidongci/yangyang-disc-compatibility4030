from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.principal import current_user
from src.services import releases as release_service

router = APIRouter(prefix="/releases", tags=["Release versions"])


@router.get("")
def list_releases(
    dataset_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    """List published release versions, optionally scoped to one batch."""
    return release_service.list_all(dataset_id, limit, offset)
