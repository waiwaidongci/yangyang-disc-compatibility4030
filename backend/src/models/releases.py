"""Versioned publication registry for approved runs."""
from uuid import uuid4


SUMMARY = (
    "rv.id, rv.run_id, rv.dataset_id, rv.version, rv.dataset_sha256, "
    "rv.verdict, rv.review_note, rv.reviewer_id, rv.created_at, "
    "u.username AS reviewer"
)


def register_for_run(conn, run_id):
    """Assign the next per-batch version and record the approved release.

    Idempotent per run. An advisory lock keyed by the batch serializes concurrent
    approvals of different runs of the same batch so ``(dataset_id, version)``
    never collides.
    """
    conn.execute(
        "SELECT pg_advisory_xact_lock(8819201, hashtext("
        "(SELECT dataset_id::text FROM runs WHERE id=%s)))",
        (run_id,),
    )
    conn.execute(
        """
        INSERT INTO release_versions
            (id, run_id, dataset_id, version, dataset_sha256, verdict, review_note, reviewer_id)
        SELECT %s, r.id, r.dataset_id,
               COALESCE((SELECT MAX(version) FROM release_versions WHERE dataset_id = r.dataset_id), 0) + 1,
               r.report ->> 'dataset_sha256', rv.verdict, rv.note, rv.reviewer_id
        FROM runs r
        JOIN reviews rv ON rv.run_id = r.id
        WHERE r.id = %s AND r.state = 'succeeded' AND rv.verdict = 'approve'
        ON CONFLICT (run_id) DO NOTHING
        """,
        (uuid4(), run_id),
    )
    return retrieve_by_run(conn, run_id)


def retrieve_by_run(conn, run_id):
    return conn.execute(
        f"SELECT {SUMMARY} FROM release_versions rv "
        "JOIN users u ON u.id = rv.reviewer_id WHERE rv.run_id = %s",
        (run_id,),
    ).fetchone()


def retrieve_version(conn, dataset_id, version):
    return conn.execute(
        f"SELECT {SUMMARY} FROM release_versions rv "
        "JOIN users u ON u.id = rv.reviewer_id "
        "WHERE rv.dataset_id = %s AND rv.version = %s",
        (dataset_id, version),
    ).fetchone()


def list_for_dataset(conn, dataset_id, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM release_versions rv "
        "JOIN users u ON u.id = rv.reviewer_id "
        "WHERE rv.dataset_id = %s ORDER BY rv.version DESC LIMIT %s OFFSET %s",
        (dataset_id, limit, offset),
    ).fetchall()


def count_for_dataset(conn, dataset_id):
    return conn.execute(
        "SELECT count(*) AS total FROM release_versions WHERE dataset_id=%s", (dataset_id,),
    ).fetchone()["total"]


def list_all(conn, dataset_id, limit, offset):
    if dataset_id is None:
        return conn.execute(
            f"SELECT {SUMMARY} FROM release_versions rv "
            "JOIN users u ON u.id = rv.reviewer_id "
            "ORDER BY rv.created_at DESC, rv.id DESC LIMIT %s OFFSET %s",
            (limit, offset),
        ).fetchall()
    return conn.execute(
        f"SELECT {SUMMARY} FROM release_versions rv "
        "JOIN users u ON u.id = rv.reviewer_id "
        "WHERE rv.dataset_id = %s ORDER BY rv.version DESC LIMIT %s OFFSET %s",
        (dataset_id, limit, offset),
    ).fetchall()
