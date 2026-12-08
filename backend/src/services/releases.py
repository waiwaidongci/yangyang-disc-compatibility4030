"""Read back published handoff artifacts by release version."""
from uuid import UUID

from src.database import pool
from src.errors import Problem
from src.models import datasets, releases
from src.services import exports


def list_for_dataset(dataset_id: UUID, limit: int, offset: int):
    with pool.connection() as conn:
        if datasets.retrieve(conn, dataset_id) is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        items = releases.list_for_dataset(conn, dataset_id, limit, offset)
        total = releases.count_for_dataset(conn, dataset_id)
    return {"dataset_id": dataset_id, "total": total, "limit": limit, "offset": offset, "items": items}


def read_version(dataset_id: UUID, version: int):
    with pool.connection() as conn:
        row = releases.retrieve_version(conn, dataset_id, version)
    if row is None:
        raise Problem(404, "release_version_missing",
                      "No approved release version exists for that batch and version.")
    release = exports.publication(row["run_id"])
    return {**release, "version": row["version"], "release_version": f"v{row['version']}"}


def list_all(dataset_id: UUID | None, limit: int, offset: int):
    with pool.connection() as conn:
        items = releases.list_all(conn, dataset_id, limit, offset)
    return {"limit": limit, "offset": offset, "items": items}
