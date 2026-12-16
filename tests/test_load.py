import gzip
import hashlib
import os
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.errors import RaiseException

from clinvar_qa import load, update
from clinvar_qa.snapshots import active_snapshot


@pytest.fixture
def compressed_sample(tmp_path):
    path = tmp_path / "sample_variants.tsv.gz"
    compressed = gzip.compress(load.SAMPLE_PATH.read_bytes(), mtime=0)
    path.write_bytes(compressed)
    return path, hashlib.sha256(compressed).hexdigest()


@pytest.fixture
def connect(monkeypatch):
    connect = Mock(side_effect=AssertionError("Checksum verification opened a database connection"))
    monkeypatch.setattr(load.psycopg, "connect", connect)
    return connect


def test_verify_accepts_compressed_file(compressed_sample, connect, capsys):
    path, digest = compressed_sample

    load.main(["--verify", str(path), "--sha256", digest])

    assert digest in capsys.readouterr().out
    connect.assert_not_called()


def test_verify_rejects_mismatched_sha256(compressed_sample, connect, capsys):
    path, _ = compressed_sample

    with pytest.raises(SystemExit) as error:
        load.main(["--verify", str(path), "--sha256", "0" * 64])

    assert error.value.code == 2
    assert "SHA-256 mismatch" in capsys.readouterr().err
    connect.assert_not_called()


def test_verify_requires_a_file_and_checksum(connect, capsys):
    with pytest.raises(SystemExit) as error:
        load.main(["--sha256", "0" * 64])

    assert error.value.code == 2
    assert "must be used together" in capsys.readouterr().err
    connect.assert_not_called()


def test_release_import_checks_sha256_before_connecting(compressed_sample, connect):
    path, _ = compressed_sample

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load.load_release(path, expected_sha256="0" * 64, release_id="test-release")

    connect.assert_not_called()


@pytest.fixture
def release_database(monkeypatch):
    admin_url = os.getenv("CLINVAR_TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("Set CLINVAR_TEST_DATABASE_URL to run release import integration tests.")

    name = f"clinvar_release_test_{uuid4().hex}"
    database = sql.Identifier(name)
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(database))
        try:
            database_url = make_conninfo(admin_url, dbname=name)
            sql_dir = load.ROOT_DIR / "sql"
            with psycopg.connect(database_url) as conn:
                for script in ("001_schema.sql", "002_views_readonly.sql"):
                    conn.execute((sql_dir / script).read_bytes())
            monkeypatch.setattr(load, "DB_URL", database_url)
            load.load_sample()
            with psycopg.connect(database_url) as conn:
                conn.execute((sql_dir / "004_release_ingest.sql").read_bytes())
            yield database_url
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(database))


def test_sample_run_records_load_time_and_unknown_download_time(release_database):
    with psycopg.connect(release_database) as conn:
        run = conn.execute(
            "SELECT downloaded_at, loaded_at IS NOT NULL, row_count FROM etl_runs"
        ).fetchone()

    assert run == (None, True, 25)


def test_load_release_streams_grch38_and_publishes_counts(release_database, tmp_path):
    sample = load.SAMPLE_PATH.read_text(encoding="utf-8").splitlines()
    header = sample[0].split("\t")
    assembly_index, name_index, id_index, start_index = (
        header.index(column) for column in ("Assembly", "Name", "VariationID", "Start")
    )
    records = (line.split("\t") for line in sample[1:])
    first = next(record for record in records if record[assembly_index] == "GRCh38")
    duplicate = first.copy()
    duplicate[name_index] = "Later placement"
    invalid = first.copy()
    invalid[id_index], invalid[start_index] = "99999998", "-1"
    path = tmp_path / "release.tsv.gz"
    compressed = gzip.compress(
        "\n".join([*sample, "\t".join(duplicate), "\t".join(invalid)]).encode(), mtime=0
    )
    path.write_bytes(compressed)
    digest = hashlib.sha256(compressed).hexdigest()
    source_url = "https://example.test/clinvar-release.tsv.gz"

    with psycopg.connect(release_database) as conn:
        conn.execute(
            "UPDATE variants SET variation_id = 99999999 WHERE variation_id = %s",
            (int(first[id_index]),),
        )

    run_id, counts = load.load_release(
        path, expected_sha256=digest, release_id="test-release", source_url=source_url, batch_size=7
    )

    assert counts == load.ReleaseCounts(52, 27, 1, 1, 25)
    with psycopg.connect(release_database) as conn:
        assert conn.execute("SELECT DISTINCT assembly, etl_run_id FROM variants").fetchall() == [
            ("GRCh38", run_id)
        ]
        assert conn.execute(
            "SELECT variant_name FROM variants WHERE variation_id = %s", (int(first[id_index]),)
        ).fetchone() == (first[name_index],)
        assert conn.execute(
            "SELECT COUNT(*) FROM variants WHERE variation_id IN (99999998, 99999999)"
        ).fetchone() == (0,)
        assert conn.execute(
            """
            SELECT release_id, source_url, file_sha256, row_count, source_row_count,
                   grch38_row_count, rejected_row_count, duplicate_row_count
            FROM etl_runs WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone() == ("test-release", source_url, digest, 25, 52, 27, 1, 1)


def test_failed_publication_preserves_variants_and_etl_history(release_database, compressed_sample):
    path, digest = compressed_sample
    variant_query = "SELECT * FROM variants ORDER BY variation_id"
    runs_query = "SELECT * FROM etl_runs ORDER BY run_id"
    with psycopg.connect(release_database) as conn:
        before_variants = conn.execute(variant_query).fetchall()
        before_runs = conn.execute(runs_query).fetchall()
        conn.execute("""
            CREATE FUNCTION fail_publication() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'fixture publication failure';
            END;
            $$;

            CREATE TRIGGER fail_publication BEFORE INSERT ON variants
            FOR EACH STATEMENT EXECUTE FUNCTION fail_publication();
        """)

    with pytest.raises(RaiseException, match="fixture publication failure"):
        load.load_release(
            path, expected_sha256=digest, release_id="failed-test-release", batch_size=7
        )

    with psycopg.connect(release_database) as conn:
        assert conn.execute(variant_query).fetchall() == before_variants
        assert conn.execute(runs_query).fetchall() == before_runs


@pytest.fixture
def update_database(release_database):
    with psycopg.connect(release_database, autocommit=True) as conn:
        conn.execute(
            "CREATE VIEW public.qa_active_etl_run AS "
            "SELECT etl_run_id FROM public.variants LIMIT 1"
        )
        conn.execute((load.ROOT_DIR / "sql" / "007_snapshot_catalogue.sql").read_bytes())
    return release_database


def _update_manifest(digest, minimum=1):
    return update.ReleaseManifest(
        release_id="sample-review",
        source_url="https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz",
        sha256=digest,
        min_loaded_rows=minimum,
    )


def test_update_stages_then_publishes_and_reuses_the_archive(
    update_database, compressed_sample, tmp_path, monkeypatch
):
    path, digest = compressed_sample
    directory = tmp_path / "archive"
    monkeypatch.setenv("CLINVAR_SNAPSHOT_DIR", str(directory))
    download = Mock(side_effect=lambda _, destination: destination.write_bytes(path.read_bytes()))
    monkeypatch.setattr(update, "_download", download)
    manifest = _update_manifest(digest, 25)
    with psycopg.connect(update_database) as conn:
        baseline = active_snapshot(conn)
    staged = update.run_update(manifest, database_url=update_database)
    with psycopg.connect(update_database) as conn:
        assert active_snapshot(conn) == baseline
    assert staged.run_id is None and staged.counts.loaded_rows == 25
    assert (directory / f"{digest}.tsv.gz").is_file()

    published = update.run_update(manifest, database_url=update_database, publish=True)
    repeated = update.run_update(manifest, database_url=update_database, publish=True)
    assert published.published and not repeated.published
    assert repeated.run_id == published.run_id
    download.assert_called_once()
    with psycopg.connect(update_database) as conn:
        active = active_snapshot(conn)
        assert active and (active.run_id, active.file_sha256) == (published.run_id, digest)
        assert conn.execute(
            "SELECT downloaded_at IS NOT NULL FROM etl_runs WHERE run_id = %s",
            (published.run_id,),
        ).fetchone() == (True,)


def test_update_enforces_a_checksum_pinned_rejection_limit(
    update_database, tmp_path, monkeypatch
):
    sample = load.SAMPLE_PATH.read_text(encoding="utf-8").splitlines()
    header = sample[0].split("\t")
    assembly_index = header.index("Assembly")
    rows = [line.split("\t") for line in sample[1:]]
    invalid_row = next(row for row in rows if row[assembly_index] == "GRCh38")
    invalid_row[header.index("Chromosome")] = "Un"
    sample.extend(["\t".join(invalid_row)] * 2)
    compressed = gzip.compress(("\n".join(sample) + "\n").encode())
    digest = hashlib.sha256(compressed).hexdigest()
    monkeypatch.setenv("CLINVAR_SNAPSHOT_DIR", str(tmp_path))
    (tmp_path / f"{digest}.tsv.gz").write_bytes(compressed)
    manifest = _update_manifest(digest, 25)

    with psycopg.connect(update_database) as conn:
        baseline = active_snapshot(conn)
    with pytest.raises(ValueError, match="rejected 2 of 27 GRCh38 rows"):
        update.run_update(manifest, database_url=update_database, publish=True)

    approved = manifest.model_copy(update={"max_rejected_rows": 2})
    staged = update.run_update(approved, database_url=update_database)
    assert staged.counts.rejected_rows == 2 and staged.counts.loaded_rows == 25
    with psycopg.connect(update_database) as conn:
        assert active_snapshot(conn) == baseline


@pytest.mark.parametrize("failure", ["download", "checksum", "validation", "publication"])
def test_failed_update_leaves_active_snapshot(
    update_database, compressed_sample, tmp_path, monkeypatch, failure
):
    path, digest = compressed_sample
    directory = tmp_path / "archive"
    monkeypatch.setenv("CLINVAR_SNAPSHOT_DIR", str(directory))
    outcomes = {
        "download": Mock(side_effect=OSError("download failed")),
        "checksum": Mock(side_effect=lambda _, target: target.write_bytes(b"bad download")),
        "validation": Mock(side_effect=lambda _, target: target.write_bytes(path.read_bytes())),
        "publication": Mock(side_effect=lambda _, target: target.write_bytes(path.read_bytes())),
    }
    monkeypatch.setattr(update, "_download", outcomes[failure])
    with psycopg.connect(update_database) as conn:
        baseline = active_snapshot(conn)
        if failure == "publication":
            conn.execute("""
                CREATE FUNCTION reject_update() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'fixture update failure';
                END;
                $$;
                CREATE TRIGGER reject_update BEFORE INSERT ON variants
                FOR EACH STATEMENT EXECUTE FUNCTION reject_update();
            """)
    manifest = _update_manifest(digest, 26 if failure == "validation" else 1)

    with pytest.raises((OSError, ValueError, RaiseException)):
        update.run_update(manifest, database_url=update_database, publish=True)

    with psycopg.connect(update_database) as conn:
        assert active_snapshot(conn) == baseline
    assert bool(list(directory.glob("*.tsv.gz"))) == (failure == "publication")
