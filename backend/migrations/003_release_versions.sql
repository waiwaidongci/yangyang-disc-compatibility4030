-- Immutable, versioned publications of approved runs.
-- A run has at most one published version; versions are sequential per batch
-- (dataset) so downstream can read a specific release back by version.
CREATE TABLE release_versions (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL UNIQUE REFERENCES runs(id),
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    version integer NOT NULL CHECK (version >= 1),
    dataset_sha256 char(64) NOT NULL,
    verdict text NOT NULL CHECK (verdict IN ('approve','reject')),
    review_note text NOT NULL CHECK (char_length(review_note) BETWEEN 8 AND 600),
    reviewer_id uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (dataset_id, version)
);

CREATE INDEX release_versions_dataset ON release_versions (dataset_id, version DESC);
CREATE INDEX release_versions_created ON release_versions (created_at DESC, id DESC);

-- Backfill approvals that existed before versioning was introduced.
INSERT INTO release_versions
    (id, run_id, dataset_id, version, dataset_sha256, verdict, review_note, reviewer_id, created_at)
SELECT gen_random_uuid(),
       r.id,
       r.dataset_id,
       row_number() OVER (PARTITION BY r.dataset_id ORDER BY rv.created_at, r.finished_at)::integer,
       r.report ->> 'dataset_sha256',
       rv.verdict,
       rv.note,
       rv.reviewer_id,
       rv.created_at
FROM reviews rv
JOIN runs r ON r.id = rv.run_id
WHERE rv.verdict = 'approve'
  AND r.report IS NOT NULL;
