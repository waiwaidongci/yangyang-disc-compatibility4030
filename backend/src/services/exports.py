import csv
import io
from collections import OrderedDict

from src.database import pool
from src.domain.contract import PRIMARY_OUTPUT, RESOURCE
from src.enums import Verdict
from src.errors import Problem
from src.models import releases, reviews, runs


# Approved publications are immutable: the run report and the final review are
# never updated after approval. Cache the assembled manifest in the API process
# so 16 concurrent readers of a 5000-disc release do not each pay JSONB decode
# and assembly. Bounded to avoid unbounded growth across many releases.
_PUBLICATION_CACHE: "OrderedDict[object, dict]" = OrderedDict()
_PUBLICATION_CACHE_MAX = 128


def _cache_get(run_id):
    payload = _PUBLICATION_CACHE.get(run_id)
    if payload is not None:
        _PUBLICATION_CACHE.move_to_end(run_id)
    return payload


def _cache_put(run_id, payload):
    _PUBLICATION_CACHE[run_id] = payload
    _PUBLICATION_CACHE.move_to_end(run_id)
    while len(_PUBLICATION_CACHE) > _PUBLICATION_CACHE_MAX:
        _PUBLICATION_CACHE.popitem(last=False)


def publication(run_id):
    cached = _cache_get(run_id)
    if cached is not None:
        return cached
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        review = reviews.retrieve(conn, run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "release_not_approved", "Publication requires reviewer approval.")
        version_row = releases.retrieve_by_run(conn, run_id)
        if version_row is None:
            # Covers approvals recorded before the version registry existed.
            version_row = releases.register_for_run(conn, run_id)
        payload = {
            "release_id": run_id,
            "version": version_row["version"] if version_row else None,
            "release_version": f"v{version_row['version']}" if version_row else None,
            "resource": RESOURCE,
            "dataset_id": run["dataset_id"],
            "dataset_sha256": run["report"]["dataset_sha256"],
            "handoff": run["report"]["handoff"],
            "metrics": run["report"].get("metrics"),
            "diagnostics": run["report"]["diagnostics"],
            "artifact": run["report"]["artifact"],
            "review": review,
        }
    _cache_put(run_id, payload)
    return payload


def render_csv(release):
    artifact = release["artifact"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=artifact["columns"])
    writer.writeheader()
    for row in artifact["records"]:
        # Untrusted sample IDs and categories must not become spreadsheet formulas.
        safe = {
            key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            for key, value in row.items()
        }
        writer.writerow(safe)
    return buffer.getvalue()


def artifact_slice(run_id, mode, limit, offset):
    """Read a release's lineage and matching rows in their published order."""
    release = publication(run_id)
    artifact = release["artifact"]
    rows = artifact["records"]
    if mode == "review":
        rows = [row for row in rows if row["review"]]
    elif mode == "routine":
        rows = [row for row in rows if not row["review"]]
    return release, artifact["columns"], rows, rows[offset:offset + limit]


def view_metadata(release, total, offset):
    return {"run_id": release["release_id"], "version": release.get("version"),
            "release_version": release.get("release_version"),
            "dataset_sha256": release["dataset_sha256"],
            "action": release["handoff"]["action"], "total": total, "offset": offset}


def workflow_view(run_id, mode, limit, offset, selecting):
    """Expose an approved prediction as a bounded worklist for the receiving shift."""
    release, _, rows, page = artifact_slice(run_id, mode, limit, offset)
    all_records = release["artifact"]["records"]
    if selecting and selecting != PRIMARY_OUTPUT:
        raise Problem(422, "invalid_work_plan_field", "Use this workflow's primary result for work planning.")
    def work(row):
        return {"id": row["id"], "estimate": row[PRIMARY_OUTPUT],
                "disposition": "inspect" if row["review"] else "routine"}
    inspect = sum(bool(row["review"]) for row in all_records)
    return {**view_metadata(release, len(rows), offset), "estimate_field": PRIMARY_OUTPUT,
            "inspect_total": inspect, "routine_total": len(all_records) - inspect,
            "items": [work(row) for row in page]}
