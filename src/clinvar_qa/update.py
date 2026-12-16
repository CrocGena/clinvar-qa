"""Verify and stage a manifest-pinned ClinVar release before explicit publication."""

import argparse
import fcntl
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.request import HTTPRedirectHandler, Request, build_opener

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from clinvar_qa.config import UPDATE_SETTINGS, snapshot_archive_dir
from clinvar_qa.load import ReleaseCounts, publish_release, staged_release
from clinvar_qa.snapshots import active_snapshot, archive_path

_RELEASE_URL = (
    r"^https://ftp\.ncbi\.nlm\.nih\.gov/pub/clinvar/tab_delimited/"
    r"(?:variant_summary\.txt\.gz|archive/variant_summary_\d{4}-\d{2}\.txt\.gz)$"
)


class ReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    release_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")
    source_url: str = Field(pattern=_RELEASE_URL)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    min_loaded_rows: int = Field(ge=1)
    max_rejected_rows: int | None = Field(default=None, ge=0, strict=True)


@dataclass(frozen=True)
class UpdateResult:
    counts: ReleaseCounts
    run_id: int | None
    published: bool


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _download(url: str, destination: Path) -> None:
    limit = UPDATE_SETTINGS["max_download_bytes"]
    deadline = monotonic() + 3600
    request = Request(url, headers={"Accept-Encoding": "identity", "User-Agent": "clinvar-qa"})
    with (
        build_opener(_NoRedirect()).open(request, timeout=30) as response,
        destination.open("xb") as file,
    ):
        received = 0
        while block := response.read(1024 * 1024):
            received += len(block)
            if received > limit or monotonic() > deadline:
                raise ValueError("The download exceeded its byte or time limit.")
            file.write(block)


def run_update(
    manifest: ReleaseManifest, *, database_url: str, publish: bool = False
) -> UpdateResult:
    directory = snapshot_archive_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    retained = archive_path(manifest.sha256, directory)
    with (directory / ".update.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("A ClinVar update is already using this archive.") from error
        with TemporaryDirectory(dir=directory) as work:
            path = retained if retained.is_file() else Path(work) / "download.tsv.gz"
            if path != retained:
                if len(list(directory.glob("*.tsv.gz"))) >= UPDATE_SETTINGS["max_archives"]:
                    raise ValueError("The snapshot archive is full. Review retained snapshots.")
                _download(manifest.source_url, path)
            if path.stat().st_size > UPDATE_SETTINGS["max_download_bytes"]:
                raise ValueError("The snapshot exceeds the archive byte limit.")
            downloaded = datetime.fromtimestamp(path.stat().st_mtime, UTC)

            with staged_release(
                path, expected_sha256=manifest.sha256, database_url=database_url
            ) as (conn, digest, counts):
                if counts.loaded_rows < manifest.min_loaded_rows:
                    raise ValueError("The validated row count is below the manifest minimum.")
                max_rejected = manifest.max_rejected_rows
                if max_rejected is None:
                    max_rejected = int(
                        counts.grch38_rows * UPDATE_SETTINGS["max_rejected_fraction"]
                    )
                if counts.rejected_rows > max_rejected:
                    raise ValueError(
                        f"Validation rejected {counts.rejected_rows:,} of {counts.grch38_rows:,} "
                        f"GRCh38 rows. The rejection limit is {max_rejected:,}."
                    )
                if path != retained:
                    os.replace(path, retained)
                if not publish:
                    return UpdateResult(counts, None, False)

                with conn.transaction():
                    # Check for a repeat under the same lock used to publish the next dataset.
                    conn.execute("LOCK TABLE public.variants IN ACCESS EXCLUSIVE MODE")
                    active = active_snapshot(conn)
                    if active is not None and active.file_sha256 == digest:
                        return UpdateResult(counts, active.run_id, False)
                    run_id = publish_release(
                        conn,
                        release_id=manifest.release_id,
                        source_url=manifest.source_url,
                        file_sha256=digest,
                        counts=counts,
                        downloaded_at=downloaded,
                    )
                return UpdateResult(counts, run_id, True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="Approved JSON manifest")
    parser.add_argument("--publish", action="store_true", help="Publish after validation")
    args = parser.parse_args(argv)
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        parser.error("Set DATABASE_URL to the ETL database connection.")
    try:
        manifest = ReleaseManifest.model_validate_json(args.manifest.read_bytes())
        result = run_update(manifest, database_url=database_url, publish=args.publish)
    except ValidationError:
        parser.exit(1, "Invalid release manifest. Check its fields and approved source URL.\n")
    except (OSError, EOFError, ValueError) as error:
        parser.exit(1, f"Update failed: {error}\n")
    except psycopg.Error:
        parser.exit(1, "Update failed in PostgreSQL. Check the ETL connection and migrations.\n")
    print(f"Release {manifest.release_id} · SHA-256 {manifest.sha256}")
    for label, count in asdict(result.counts).items():
        print(f"{label}: {count}")
    if result.published:
        print(f"Published ETL run {result.run_id}.")
    elif result.run_id is not None:
        print(f"This snapshot is already active as ETL run {result.run_id}.")
    else:
        print("Verified, staged and archived. Use --publish to activate this release.")


if __name__ == "__main__":
    main()
