import json
import os
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from httpx import ReadTimeout
from ollama import ChatResponse, Client, Message
from psycopg.errors import InsufficientPrivilege
from typer.testing import CliRunner

from clinvar_qa import cli
from clinvar_qa.qa import questions, text_to_sql
from clinvar_qa.qa.query_templates import match_query_template
from clinvar_qa.qa.runner import QueryResult

QUESTION = "How many GRCh38 variants are on chromosome 7 with a gene symbol?"
SQL = (
    "SELECT COUNT(*) AS variant_count FROM variants_grch38 "
    "WHERE chromosome = '7' AND gene_symbol IS NOT NULL"
)


@pytest.fixture
def ollama_client(monkeypatch):
    monkeypatch.delenv("DATABASE_URL_QUERY_LOG", raising=False)
    client = Mock(spec=Client)
    monkeypatch.setattr(text_to_sql, "Client", lambda **kwargs: client)
    return client


def test_ask_prints_the_generated_query_and_result(monkeypatch, ollama_client):
    ollama_client.chat.return_value = ChatResponse(
        message=Message(role="assistant", content=f'{{"sql": "{SQL}"}}'),
    )
    run_query = Mock(return_value=QueryResult(("variant_count",), [(2,)]))
    monkeypatch.setattr(questions, "run_query", run_query)

    result = CliRunner().invoke(cli.app, ["ask", QUESTION])

    assert result.exit_code == 0, result.output
    assert SQL in " ".join(result.output.split())
    assert "│ 2" in result.output
    run_query.assert_called_once_with(
        SQL, parameters=None, include_provenance=True, expected_snapshot=None
    )
    assert ollama_client.chat.call_args.kwargs["messages"][-1]["content"] == QUESTION


@pytest.mark.parametrize(
    ("question", "parameters", "expected_rows"),
    [
        (
            "For WDR35, return the total variant count and the count with simplified "
            "clinical significance code 1, in that order.",
            ("WDR35",),
            [(4, 4)],
        ),
        ("Gene summary for HFE", ("HFE",), [(11, 8)]),
        (
            "Which genes have a variant labeled exactly Benign or Uncertain significance? "
            "Return distinct gene symbols in alphabetical order.",
            ("Benign", "Uncertain significance"),
            [("HFE",), ("ZNF592",)],
        ),
        (
            "How many HFE variants have a simplified clinical significance code of zero?",
            ("HFE", "0"),
            [(3,)],
        ),
        (
            "How many HFE variants have a simplified clinical significance code 1?",
            ("HFE", "1"),
            [(8,)],
        ),
        ("How many variants are associated with the HFE gene?", ("HFE",), [(11,)]),
        (
            "How many loaded variants are associated with either WDR35 or AP5Z1?",
            ("WDR35", "AP5Z1"),
            [(6,)],
        ),
        ("How many variants are associated with HFE or HFE?", ("HFE", "HFE"), [(11,)]),
        ("How many variants are on chromosome 2?", ("2",), [(4,)]),
        ("How many loaded variants are on chromosome x?", ("x",), [(0,)]),
    ],
)
def test_common_questions_use_bound_sql(
    fixture_database, ollama_client, question, parameters, expected_rows
):
    sql, result = questions.answer_question(question)

    assert "%s" in sql
    assert result.parameters == parameters
    assert result.rows == expected_rows
    ollama_client.chat.assert_not_called()


def test_exact_label_template_does_not_expand_an_abbreviation():
    assert match_query_template(
        "Which genes have a variant labeled exactly Benign or Uncertain?"
    ) is None


def test_ask_prints_the_sql_template_and_parameter(fixture_database, ollama_client):
    result = CliRunner().invoke(cli.app, ["ask", "Gene summary for WDR35"])

    assert result.exit_code == 0, result.output
    assert "SQL template" in result.output
    assert "Parameters: WDR35" in result.output
    assert "│ 4" in result.output
    ollama_client.chat.assert_not_called()


@pytest.mark.parametrize("content", ['{"sql": null}', 'unstructured response'])
def test_ask_stops_before_querying_when_ollama_has_no_sql(monkeypatch, ollama_client, content):
    ollama_client.chat.return_value = ChatResponse(
        message=Message(role="assistant", content=content),
    )
    run_query = Mock()
    monkeypatch.setattr(questions, "run_query", run_query)

    result = CliRunner().invoke(cli.app, ["ask", QUESTION])

    assert result.exit_code == 1, result.output
    run_query.assert_not_called()


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ReadTimeout("slow response"), "Ollama timed out while generating SQL"),
        (ConnectionError("connection refused"), "Could not reach Ollama"),
    ],
)
def test_ask_distinguishes_ollama_timeout_from_connection_error(ollama_client, error, message):
    ollama_client.chat.side_effect = error

    result = CliRunner().invoke(cli.app, ["ask", QUESTION])

    assert result.exit_code == 1, result.output
    assert message in result.output


def test_ask_rejects_sql_using_a_base_table(monkeypatch, ollama_client):
    ollama_client.chat.return_value = ChatResponse(
        message=Message(role="assistant", content='{"sql": "SELECT COUNT(*) FROM variants"}'),
    )
    monkeypatch.delenv("DATABASE_URL_READONLY", raising=False)

    result = CliRunner().invoke(cli.app, ["ask", QUESTION])

    assert result.exit_code == 1, result.output
    assert "Query rejected" in result.output


@pytest.fixture
def log_database(fixture_database):
    writer_url = os.getenv("CLINVAR_TEST_DATABASE_URL_QUERY_LOG")
    admin_url = os.getenv("CLINVAR_TEST_DATABASE_URL")
    if not writer_url or not admin_url:
        pytest.skip("Set the test database URLs for the query logger and admin roles.")
    return writer_url, admin_url


@pytest.mark.parametrize(
    ("sql", "status", "row_count", "exit_code"),
    [
        (SQL, "ok", 1, 0),
        ("SELECT variation_id FROM variants_grch38 WHERE chromosome = 'X'", "ok", 0, 0),
        ("SELECT COUNT(*) FROM variants", "rejected", None, 1),
        ("SELECT missing_column FROM variants_grch38", "error", None, 1),
        (None, "error", None, 1),
    ],
)
def test_ask_records_query_outcome(
    monkeypatch, ollama_client, log_database, sql, status, row_count, exit_code
):
    writer_url, admin_url = log_database
    monkeypatch.setenv("DATABASE_URL_QUERY_LOG", writer_url)
    model_name = f"test-{uuid4()}"
    monkeypatch.setattr(questions, "QA_MODEL_NAME", model_name)
    question = f"{QUESTION} '{uuid4()}'"
    ollama_client.chat.return_value = ChatResponse(
        message=Message(role="assistant", content=json.dumps({"sql": sql})),
    )

    result = CliRunner().invoke(cli.app, ["ask", question])

    with psycopg.connect(admin_url) as admin:
        active_run = admin.execute(
            "SELECT DISTINCT etl_run_id FROM public.variants"
        ).fetchall()
        logs = admin.execute(
            """
            DELETE FROM public.query_log WHERE model_name = %s
            RETURNING question, generated_sql, status, result_row_count, elapsed_ms >= 0, etl_run_id
            """,
            (model_name,),
        ).fetchall()
    assert result.exit_code == exit_code, result.output
    assert len(active_run) == 1 and active_run[0][0] is not None
    expected_run_id = active_run[0][0] if status == "ok" else None
    stored_sql = "[omitted]" if sql is not None else None
    assert logs == [("[omitted]", stored_sql, status, row_count, True, expected_run_id)]


def test_query_log_permissions(fixture_database, log_database):
    writer_url, _ = log_database
    with psycopg.connect(writer_url, autocommit=True) as writer:
        for statement in (
            "SELECT question FROM public.query_log",
            "SELECT gene_symbol FROM public.variants_grch38",
            "UPDATE public.query_log SET status = 'error' WHERE FALSE",
            "DELETE FROM public.query_log WHERE FALSE",
            "INSERT INTO public.query_log (logged_at) SELECT NOW() WHERE FALSE",
        ):
            with pytest.raises(InsufficientPrivilege):
                writer.execute(statement)

    with psycopg.connect(fixture_database, autocommit=True) as reader:
        with pytest.raises(InsufficientPrivilege):
            reader.execute("SELECT question FROM public.query_log")
        with pytest.raises(InsufficientPrivilege):
            reader.execute("INSERT INTO public.query_log (question) SELECT 'test' WHERE FALSE")


def test_ask_returns_its_answer_when_logging_fails(monkeypatch, ollama_client, caplog):
    ollama_client.chat.return_value = ChatResponse(
        message=Message(role="assistant", content=json.dumps({"sql": SQL})),
    )
    monkeypatch.setattr(questions, "run_query", Mock(return_value=QueryResult(("count",), [(2,)])))
    monkeypatch.setenv("DATABASE_URL_QUERY_LOG", "user=clinvar_query_logger")
    monkeypatch.setattr(questions.psycopg, "connect", Mock(side_effect=psycopg.OperationalError))

    result = CliRunner().invoke(cli.app, ["ask", QUESTION])

    assert result.exit_code == 0, result.output
    assert "│ 2" in result.output
    assert "Could not write the query log" in caplog.text
