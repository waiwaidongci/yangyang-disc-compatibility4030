from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = "id, name, checksum, row_count, created_at"


def insert(conn, name, checksum, rows, actor_id):
    # A batch is identified by its project-unique name and, independently, by
    # the canonical content checksum. Any conflict means the batch already
    # exists; resolve the existing row instead of failing the retransmission.
    created = conn.execute(
        f"INSERT INTO datasets(id,name,checksum,rows,row_count,created_by) "
        f"VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING {SUMMARY}",
        (uuid4(), name, checksum, Jsonb(rows), len(rows), actor_id),
    ).fetchone()
    if created:
        return created, True
    existing = conn.execute(
        f"SELECT {SUMMARY} FROM datasets WHERE name=%s OR checksum=%s "
        f"ORDER BY CASE WHEN name=%s THEN 0 ELSE 1 END, created_at, id LIMIT 1",
        (name, checksum, name),
    ).fetchone()
    return existing, False


def retrieve(conn, dataset_id):
    return conn.execute("SELECT * FROM datasets WHERE id=%s", (dataset_id,)).fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM datasets ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()
