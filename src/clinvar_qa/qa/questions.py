"""Answer a question and optionally record its outcome using a separate database role."""

import logging
import os
from time import perf_counter

import psycopg
from psycopg.conninfo import conninfo_to_dict

from clinvar_qa.config import QA_MODEL_NAME
from clinvar_qa.qa.runner import QueryResult, run_query
from clinvar_qa.qa.safety import UnsafeSQLError
from clinvar_qa.qa.text_to_sql import generate_sql

logger = logging.getLogger(__name__)


def answer_question(question: str) -> tuple[str, QueryResult]:
    """Generate and execute SQL, then record the attempt if logging is configured."""
    started_at = perf_counter()
    sql = None
    status = "error"
    row_count = None
    try:
        sql = generate_sql(question)
        result = run_query(sql)
    except UnsafeSQLError:
        status = "rejected"
        raise
    else:
        status = "ok"
        row_count = len(result.rows)
        return sql, result
    finally:
        elapsed_ms = round((perf_counter() - started_at) * 1000)
        _log_question(question, sql, status, elapsed_ms, row_count)


def _log_question(
    question: str, sql: str | None, status: str, elapsed_ms: int, row_count: int | None
) -> None:
    database_url = os.getenv("DATABASE_URL_QUERY_LOG")
    if not database_url:
        return

    try:
        if conninfo_to_dict(database_url).get("user") != "clinvar_query_logger":
            logger.warning("Set DATABASE_URL_QUERY_LOG to a connection for clinvar_query_logger.")
            return
        with psycopg.connect(database_url, connect_timeout=2) as conn:
            conn.execute("SET LOCAL statement_timeout = '2s'")
            conn.execute(
                """
                INSERT INTO public.query_log (
                    question, generated_sql, model_name, status, elapsed_ms, result_row_count
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (question, sql, QA_MODEL_NAME, status, elapsed_ms, row_count),
            )
    except (ValueError, psycopg.Error):
        logger.warning("Could not write the query log. Check its connection and migration.")
