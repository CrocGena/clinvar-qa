"""Execute validated SQL against the read-only ClinVar views."""

import logging
import os
from dataclasses import dataclass

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import TupleRow

from clinvar_qa.config import QA_ALLOWED_VIEWS, QA_MAX_ROWS, QA_STATEMENT_TIMEOUT_MS
from clinvar_qa.qa.safety import validate_and_limit

logger = logging.getLogger(__name__)


@dataclass
class QueryResult:
    columns: tuple[str, ...]
    rows: list[TupleRow]
    etl_run_id: int | None = None
    parameters: tuple[str, ...] = ()


def get_readonly_database_url() -> str:
    """Read and validate the connection setting used for QA."""
    database_url = os.getenv("DATABASE_URL_READONLY", "")
    message = "Set DATABASE_URL_READONLY to a connection for clinvar_readonly."
    try:
        username = conninfo_to_dict(database_url).get("user")
    except psycopg.ProgrammingError as error:
        raise ValueError(message) from error
    if username != "clinvar_readonly":
        raise ValueError(message)
    return database_url


def run_query(
    query: str, *, parameters: tuple[str, ...] | None = None, include_provenance: bool = False
) -> QueryResult:
    """Return column names and at most the configured number of rows."""
    sql = validate_and_limit(query, allowed_views=QA_ALLOWED_VIEWS, max_rows=QA_MAX_ROWS)
    database_url = get_readonly_database_url()
    if type(QA_STATEMENT_TIMEOUT_MS) is not int or QA_STATEMENT_TIMEOUT_MS <= 0:
        raise ValueError("qa.statement_timeout_ms must be a positive integer.")

    with psycopg.connect(database_url) as conn:
        conn.read_only = True
        if include_provenance:
            conn.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
        conn.execute("SET LOCAL search_path TO pg_catalog, public")
        conn.execute(
            "SELECT pg_catalog.set_config('statement_timeout', %s, true)",
            (f"{QA_STATEMENT_TIMEOUT_MS}ms",),
        )

        if include_provenance:
            # Lock the view and its base table before taking the query's snapshot.
            # An import cannot replace the variants until this transaction ends.
            conn.execute("LOCK TABLE public.variants_grch38 IN ACCESS SHARE MODE")

        # Fetch from a server-side cursor to bound the rows sent to Python.
        with conn.cursor(name="clinvar_qa_result") as cursor:
            cursor.execute(sql, parameters)
            columns = tuple(column.name for column in cursor.description or ())
            rows = cursor.fetchmany(QA_MAX_ROWS)

        etl_run_id = _read_etl_run_id(conn) if include_provenance else None
        return QueryResult(columns, rows, etl_run_id, parameters or ())


def _read_etl_run_id(conn: psycopg.Connection[TupleRow]) -> int | None:
    try:
        # A missing migration can leave the provenance view unavailable.
        with conn.transaction():
            run = conn.execute("SELECT etl_run_id FROM public.qa_active_etl_run").fetchone()
    except psycopg.Error:
        logger.warning("Could not read the dataset provenance. Check the query log migration.")
        return None
    return run[0] if run is not None else None
