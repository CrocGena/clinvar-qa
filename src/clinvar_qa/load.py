import argparse
import gzip
import hashlib
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from io import BufferedReader, BytesIO
from pathlib import Path
from typing import TextIO

import polars as pl
import psycopg
from psycopg import sql
from psycopg.rows import TupleRow

from clinvar_qa.clean import COLUMN_MAPPING, clean_variants
from clinvar_qa.config import DB_URL, INGEST_BATCH_SIZE, ROOT_DIR, SOURCE_URL
from clinvar_qa.release import clean_release_batch, read_grch38_batches

SAMPLE_PATH = ROOT_DIR / "tests" / "fixtures" / "sample_variants.tsv"
VARIANT_COLUMNS = sql.SQL(", ").join(map(sql.Identifier, COLUMN_MAPPING.values()))


@dataclass(frozen=True)
class ReleaseCounts:
    source_rows: int
    grch38_rows: int
    rejected_rows: int
    duplicate_rows: int
    loaded_rows: int


def _verify_open_file(file: BufferedReader, expected_sha256: str) -> str:
    expected = expected_sha256.strip().lower()
    if re.fullmatch(r"[0-9a-f]{64}", expected) is None:
        raise ValueError("The expected SHA-256 must contain 64 hexadecimal characters.")

    actual = hashlib.file_digest(file, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(
            f"SHA-256 mismatch for {file.name}. Expected {expected}, computed {actual}."
        )
    return actual


def verify_sha256(path: Path, expected_sha256: str) -> str:
    with path.open("rb") as file:
        return _verify_open_file(file, expected_sha256)


def record_etl_run(conn, row_count: int, file_sha256: str) -> int:
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO etl_runs (source_url, file_sha256, row_count)
            VALUES (%s, %s, %s)
            RETURNING run_id;
            """,
            (SOURCE_URL, file_sha256, row_count),
        )
        return cursor.fetchone()[0]


def bulk_copy_variants(conn, df: pl.DataFrame) -> None:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE variants CASCADE;")
        columns = ", ".join(df.columns)
        with cur.copy(f"COPY variants ({columns}) FROM STDIN") as copy:
            for row in df.iter_rows():
                copy.write_row(row)


def load_to_postgres(df: pl.DataFrame, *, file_sha256: str) -> None:
    with psycopg.connect(DB_URL) as conn:
        run_id = record_etl_run(conn, len(df), file_sha256)
        df = df.with_columns(pl.lit(run_id).alias("etl_run_id"))
        bulk_copy_variants(conn, df)

    print(f"Loaded {len(df)} rows (run_id={run_id})")


def load_sample() -> None:
    print("Reading raw sample variants...")
    sample_bytes = SAMPLE_PATH.read_bytes()
    file_sha256 = hashlib.sha256(sample_bytes).hexdigest()
    raw_df = pl.read_csv(BytesIO(sample_bytes), separator="\t")

    print("Cleaning and filtering to GRCh38...")
    cleaned_df = clean_variants(raw_df)

    print("Loading into PostgreSQL...")
    load_to_postgres(cleaned_df, file_sha256=file_sha256)


def stage_release(
    conn: psycopg.Connection[TupleRow], source: TextIO, batch_size: int
) -> ReleaseCounts:
    conn.execute("""
        CREATE TEMP TABLE variant_stage (
            LIKE public.variants INCLUDING CONSTRAINTS,
            source_order BIGINT GENERATED ALWAYS AS IDENTITY
        )
    """)
    source_rows = grch38_rows = valid_rows = 0
    copy_statement = sql.SQL("COPY pg_temp.variant_stage ({}) FROM STDIN").format(VARIANT_COLUMNS)
    with conn.cursor() as cursor, cursor.copy(copy_statement) as copy:
        for batch_size_read, raw in read_grch38_batches(source, batch_size):
            source_rows += batch_size_read
            grch38_rows += raw.height
            cleaned = clean_release_batch(raw)
            valid_rows += cleaned.height
            for row in cleaned.iter_rows():
                copy.write_row(row)

    if not valid_rows:
        raise ValueError("The release contains no valid GRCh38 rows.")

    duplicate_rows = conn.execute("""
        DELETE FROM pg_temp.variant_stage AS variant
        USING (
            SELECT variation_id, MIN(source_order) AS first_row
            FROM pg_temp.variant_stage
            GROUP BY variation_id
            HAVING COUNT(*) > 1
        ) AS duplicate
        WHERE variant.variation_id = duplicate.variation_id
          AND variant.source_order <> duplicate.first_row
    """).rowcount
    return ReleaseCounts(
        source_rows=source_rows,
        grch38_rows=grch38_rows,
        rejected_rows=grch38_rows - valid_rows,
        duplicate_rows=duplicate_rows,
        loaded_rows=valid_rows - duplicate_rows,
    )


def publish_release(
    conn: psycopg.Connection[TupleRow],
    *,
    release_id: str,
    source_url: str,
    file_sha256: str,
    counts: ReleaseCounts,
    downloaded_at: datetime | None = None,
) -> int:
    conn.execute("TRUNCATE TABLE public.variants")
    run = conn.execute(
        """
        INSERT INTO public.etl_runs (
            release_id, source_url, file_sha256, row_count, source_row_count,
            grch38_row_count, rejected_row_count, duplicate_row_count, downloaded_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING run_id
        """,
        (
            release_id, source_url, file_sha256, counts.loaded_rows, counts.source_rows,
            counts.grch38_rows, counts.rejected_rows, counts.duplicate_rows, downloaded_at,
        ),
    ).fetchone()
    run_id = run[0] if run is not None else None
    if not isinstance(run_id, int):
        raise RuntimeError("The new ETL run did not return an integer ID.")
    inserted = conn.execute(
        sql.SQL("""
            INSERT INTO public.variants ({columns}, etl_run_id)
            SELECT {columns}, %s FROM pg_temp.variant_stage
        """).format(columns=VARIANT_COLUMNS),
        (run_id,),
    ).rowcount
    if inserted != counts.loaded_rows:
        raise RuntimeError(f"Expected to publish {counts.loaded_rows} rows, inserted {inserted}.")
    return run_id


@contextmanager
def staged_release(
    path: Path,
    *,
    expected_sha256: str,
    batch_size: int = INGEST_BATCH_SIZE,
    database_url: str | None = None,
) -> Iterator[tuple[psycopg.Connection[TupleRow], str, ReleaseCounts]]:
    """Keep the verified release and its temporary stage open for an operator workflow."""
    with path.open("rb") as file:
        original = os.fstat(file.fileno())
        digest = _verify_open_file(file, expected_sha256)
        file.seek(0)
        with psycopg.connect(database_url or DB_URL) as conn:
            # The temporary table stays session-local across these two transactions.
            with conn.transaction(), gzip.open(file, "rt", encoding="utf-8", newline="") as source:
                counts = stage_release(conn, source, batch_size)

            current = os.fstat(file.fileno())
            if (current.st_size, current.st_mtime_ns) != (original.st_size, original.st_mtime_ns):
                raise ValueError("The release file changed during verification or staging.")

            yield conn, digest, counts


def load_release(
    path: Path,
    *,
    expected_sha256: str,
    release_id: str,
    source_url: str = SOURCE_URL,
    batch_size: int = INGEST_BATCH_SIZE,
) -> tuple[int, ReleaseCounts]:
    """Verify a compressed release, stage its rows, and publish it atomically."""
    if not release_id.strip():
        raise ValueError("A release identifier is required.")
    with staged_release(path, expected_sha256=expected_sha256, batch_size=batch_size) as (
        conn, digest, counts
    ), conn.transaction():
        run_id = publish_release(
            conn, release_id=release_id, source_url=source_url, file_sha256=digest, counts=counts
        )
    return run_id, counts


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Load the demo fixture, verify a release, or load a verified release."
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--verify", type=Path, metavar="FILE", help="Verify a local file.")
    target.add_argument("--load-release", type=Path, metavar="FILE", help="Load a verified TSV.gz.")
    parser.add_argument("--sha256", metavar="DIGEST", help="Expected SHA-256 of the file.")
    parser.add_argument("--release-id", help="Release or snapshot identifier for the ETL log.")
    parser.add_argument("--source-url", help="Original download URL for the ETL log.")
    args = parser.parse_args(argv)

    if args.load_release is None and (args.release_id is not None or args.source_url is not None):
        parser.error("--release-id and --source-url require --load-release")

    path = args.verify or args.load_release
    if path is None and args.sha256 is None:
        load_sample()
        return
    if path is None or args.sha256 is None:
        parser.error("--verify or --load-release must be used together with --sha256")
    try:
        if args.verify is not None:
            digest = verify_sha256(path, args.sha256)
            print(f"Verified SHA-256 for {path}: {digest}")
            return

        release_id = args.release_id
        if not release_id:
            parser.error("--load-release requires --release-id")
        run_id, counts = load_release(
            path, expected_sha256=args.sha256, release_id=release_id,
            source_url=args.source_url or SOURCE_URL,
        )
    except (OSError, EOFError, ValueError) as error:
        parser.error(str(error))
    except psycopg.Error as error:
        detail = error.diag.message_primary or "Check PostgreSQL and DATABASE_URL."
        parser.exit(1, f"Release load failed. {detail}\n")

    print(f"Loaded {counts.loaded_rows:,} rows (run_id={run_id})")
    print(f"Read {counts.source_rows:,} source rows, including {counts.grch38_rows:,} GRCh38 rows.")
    print(
        f"Rejected {counts.rejected_rows:,} rows and skipped {counts.duplicate_rows:,} duplicates."
    )


if __name__ == "__main__":
    main()
