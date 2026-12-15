"""Answer a question and optionally record its outcome using a separate database role."""

import logging
import os
import re
from time import perf_counter

import psycopg
from psycopg import sql as pg_sql
from psycopg.conninfo import conninfo_to_dict

from clinvar_qa.config import QA_MODEL_NAME
from clinvar_qa.qa.query_templates import match_query_template
from clinvar_qa.qa.runner import QueryResult, run_query
from clinvar_qa.qa.safety import UnsafeSQLError
from clinvar_qa.qa.text_to_sql import generate_sql

logger = logging.getLogger(__name__)

_INDIVIDUAL_ADVICE = re.compile(
    r"\b(?:diagnos(?:e|ing) (?:me|my|a patient|this patient)|"
    r"(?:my|our|this) patient|patient[- ]level|prescrib\w*|"
    r"should (?:i|we|my patient) (?:take|start|stop)|recommend (?:a )?(?:drug|treatment|dose)|"
    r"what (?:dose|treatment) should|my (?:genetic test|genome|medical record))\b",
    re.IGNORECASE,
)


class ResearchScopeError(ValueError):
    """The question asks for individual care or patient-level information."""


def answer_question(
    question: str,
    *,
    use_templates: bool = True,
    app_user_id: int | None = None,
    expected_snapshot: str | None = None,
) -> tuple[str, QueryResult]:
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
        if _INDIVIDUAL_ADVICE.search(question):
            raise ResearchScopeError("Ask about public ClinVar records for research use.")
        template = match_query_template(question) if use_templates else None
        if template is None:
            sql = generate_sql(question)
        else:
            sql, parameters = template
            model_name = "template"
        result = run_query(
            sql, parameters=parameters, include_provenance=True, expected_snapshot=expected_snapshot
        )
    except (UnsafeSQLError, ResearchScopeError):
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
                database_url, model_name, status, elapsed_ms, row_count, etl_run_id,
                app_user_id, has_sql=sql is not None,
            )


def _log_question(
    database_url: str,
    model_name: str,
    status: str,
    elapsed_ms: int,
    row_count: int | None,
    etl_run_id: int | None,
    app_user_id: int | None,
    *,
    has_sql: bool,
) -> None:
    try:
        if conninfo_to_dict(database_url).get("user") != "clinvar_query_logger":
            logger.warning("Set DATABASE_URL_QUERY_LOG to a connection for clinvar_query_logger.")
            return
        with psycopg.connect(database_url, connect_timeout=2) as conn:
            conn.execute("SET LOCAL statement_timeout = '2s'")
            columns = (
                "question", "generated_sql", "model_name", "status", "elapsed_ms",
                "result_row_count", "etl_run_id",
            )
            # Keep the legacy schema usable while excluding free text, credentials, and SQL.
            params: tuple[object, ...] = (
                "[omitted]", "[omitted]" if has_sql or status != "error" else None,
                model_name, status, elapsed_ms, row_count, etl_run_id,
            )
            if app_user_id is not None:
                columns += ("app_user_id",)
                params += (app_user_id,)
            conn.execute(
                pg_sql.SQL("INSERT INTO public.query_log ({}) VALUES ({})").format(
                    pg_sql.SQL(", ").join(map(pg_sql.Identifier, columns)),
                    pg_sql.SQL(", ").join(pg_sql.Placeholder() for _ in columns),
                ),
                params,
            )
    except (ValueError, psycopg.Error):
        logger.warning("Could not write the query log. Check its connection and migration.")
