"""Answer a question and optionally record its outcome using a separate database role."""

import logging
import os
from time import perf_counter

import psycopg
from psycopg.conninfo import conninfo_to_dict

from clinvar_qa.config import QA_MODEL_NAME
from clinvar_qa.qa.query_templates import match_query_template
from clinvar_qa.qa.runner import QueryResult, run_query
from clinvar_qa.qa.safety import UnsafeSQLError
from clinvar_qa.qa.text_to_sql import generate_sql

logger = logging.getLogger(__name__)


def answer_question(question: str, *, use_templates: bool = True) -> tuple[str, QueryResult]:
    """Execute a template or model-generated SQL and optionally log the attempt."""
    database_url = os.getenv("DATABASE_URL_QUERY_LOG")
    started_at = perf_counter()
    sql = None
    parameters = None
    model_name = QA_MODEL_NAME
    status = "error"
    row_count = None
    etl_run_id = None
    try:
        template = match_query_template(question) if use_templates else None
        if template is None:
            sql = generate_sql(question)
        else:
            sql, parameters = template
            model_name = "template"
        result = run_query(sql, parameters=parameters, include_provenance=bool(database_url))
    except UnsafeSQLError:
        status = "rejected"
        raise
    else:
        status = "ok"
        row_count = len(result.rows)
        etl_run_id = result.etl_run_id
        return sql, result
    finally:
        if database_url:
            elapsed_ms = round((perf_counter() - started_at) * 1000)
            _log_question(
                database_url, question, sql, model_name, status, elapsed_ms, row_count, etl_run_id
            )


def _log_question(
    database_url: str,
    question: str,
    sql: str | None,
    model_name: str,
    status: str,
    elapsed_ms: int,
    row_count: int | None,
    etl_run_id: int | None,
) -> None:
    try:
        if conninfo_to_dict(database_url).get("user") != "clinvar_query_logger":
            logger.warning("Set DATABASE_URL_QUERY_LOG to a connection for clinvar_query_logger.")
            return
        with psycopg.connect(database_url, connect_timeout=2) as conn:
            conn.execute("SET LOCAL statement_timeout = '2s'")
            conn.execute(
                """
                INSERT INTO public.query_log (
                    question, generated_sql, model_name, status, elapsed_ms, result_row_count,
                    etl_run_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (question, sql, model_name, status, elapsed_ms, row_count, etl_run_id),
            )
    except (ValueError, psycopg.Error):
        logger.warning("Could not write the query log. Check its connection and migration.")
