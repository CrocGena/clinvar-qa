"""Execute validated SQL against the read-only ClinVar views."""

import os
from dataclasses import dataclass

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import TupleRow

from clinvar_qa.config import QA_ALLOWED_VIEWS, QA_MAX_ROWS, QA_STATEMENT_TIMEOUT_MS
from clinvar_qa.qa.safety import validate_and_limit


@dataclass
class QueryResult:
    columns: tuple[str, ...]
    rows: list[TupleRow]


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


def run_query(query: str) -> QueryResult:
    """Return column names and at most the configured number of rows."""
    sql = validate_and_limit(query, allowed_views=QA_ALLOWED_VIEWS, max_rows=QA_MAX_ROWS)
    database_url = get_readonly_database_url()
    if type(QA_STATEMENT_TIMEOUT_MS) is not int or QA_STATEMENT_TIMEOUT_MS <= 0:
        raise ValueError("qa.statement_timeout_ms must be a positive integer.")

    with psycopg.connect(database_url) as conn:
        conn.read_only = True
        conn.execute("SET LOCAL search_path TO pg_catalog, public")
        conn.execute(
            "SELECT pg_catalog.set_config('statement_timeout', %s, true)",
            (f"{QA_STATEMENT_TIMEOUT_MS}ms",),
        )

        # Fetch from a server-side cursor to bound the rows sent to Python.
        with conn.cursor(name="clinvar_qa_result") as cursor:
            cursor.execute(sql)
            columns = tuple(column.name for column in cursor.description or ())
            return QueryResult(columns, cursor.fetchmany(QA_MAX_ROWS))
