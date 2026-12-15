"""Read public release metadata and locate retained snapshot files."""

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.rows import TupleRow

from clinvar_qa.config import snapshot_archive_dir


@dataclass(frozen=True)
class DatasetSnapshot:
    run_id: int
    release_id: str | None
    file_sha256: str
    loaded_at: datetime
    row_count: int
    active: bool


class SnapshotMismatchError(ValueError):
    """The selected checksum differs from the active dataset."""


def active_snapshot(conn: psycopg.Connection[TupleRow]) -> DatasetSnapshot | None:
    row = conn.execute(
        "SELECT run_id, release_id, file_sha256, loaded_at, row_count, active "
        "FROM public.qa_snapshots WHERE active"
    ).fetchone()
    return DatasetSnapshot(*row) if row is not None else None


def read_active_snapshot(database_url: str) -> DatasetSnapshot | None:
    with psycopg.connect(
        database_url, connect_timeout=3, options="-c statement_timeout=5000"
    ) as conn:
        conn.read_only = True
        return active_snapshot(conn)


def read_catalogue(database_url: str) -> list[DatasetSnapshot]:
    with psycopg.connect(
        database_url, connect_timeout=3, options="-c statement_timeout=5000"
    ) as conn:
        conn.read_only = True
        rows = conn.execute(
            "SELECT run_id, release_id, file_sha256, loaded_at, row_count, active "
            "FROM public.qa_snapshots ORDER BY active DESC, run_id DESC LIMIT 100"
        ).fetchall()
    return [DatasetSnapshot(*row) for row in rows]


def archive_path(checksum: str, directory: Path | None = None) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", checksum):
        raise ValueError("A lowercase SHA-256 checksum is required.")
    return (directory or snapshot_archive_dir()) / f"{checksum}.tsv.gz"
