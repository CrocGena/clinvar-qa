import os

import psycopg
import pytest
from psycopg import sql
from psycopg.errors import InsufficientPrivilege

from clinvar_qa.qa.runner import run_query
from clinvar_qa.qa.safety import UnsafeSQLError


@pytest.fixture
def fixture_database(monkeypatch):
    database_url = os.getenv("CLINVAR_TEST_DATABASE_URL_READONLY")
    if not database_url:
        pytest.skip("Set CLINVAR_TEST_DATABASE_URL_READONLY to a database loaded with the fixture.")
    monkeypatch.setenv("DATABASE_URL_READONLY", database_url)
    return database_url


def test_runner_rejects_base_table_before_connecting(monkeypatch):
    monkeypatch.delenv("DATABASE_URL_READONLY", raising=False)

    with pytest.raises(UnsafeSQLError):
        run_query("SELECT COUNT(*) FROM variants")


@pytest.mark.parametrize(
    "database_url", ["", "invalid connection string", "postgresql://clinvar_admin@localhost/clinvar"]
)
def test_runner_requires_a_read_only_connection(monkeypatch, database_url):
    monkeypatch.setenv("DATABASE_URL_READONLY", database_url)

    with pytest.raises(ValueError, match="DATABASE_URL_READONLY"):
        run_query("SELECT COUNT(*) FROM variants_grch38")


def test_runner_returns_fixture_count(fixture_database):
    result = run_query("SELECT COUNT(*) AS variant_count FROM public.variants_grch38")

    assert result.columns == ("variant_count",)
    assert result.rows == [(25,)]


def test_runner_caps_results_at_500_rows(fixture_database):
    result = run_query(
        "SELECT a.variation_id FROM variants_grch38 AS a CROSS JOIN variants_grch38 AS b"
    )

    assert len(result.rows) == 500


def test_runner_uses_read_only_transaction_with_five_second_timeout(fixture_database):
    result = run_query(
        "SELECT current_user, current_setting('transaction_read_only'), "
        "current_setting('statement_timeout') FROM variants_grch38 LIMIT 1"
    )

    assert result.rows == [("clinvar_readonly", "on", "5s")]


@pytest.mark.parametrize("table", ["variants", "etl_runs"])
def test_postgres_denies_direct_base_table_access(fixture_database, table):
    query = sql.SQL("SELECT 1 FROM public.{} LIMIT 1").format(sql.Identifier(table))

    with pytest.raises(InsufficientPrivilege), psycopg.connect(fixture_database) as conn:
        conn.execute(query)
