from unittest.mock import Mock

import pytest
from httpx import ReadTimeout
from ollama import ChatResponse, Client, Message
from typer.testing import CliRunner

from clinvar_qa import cli
from clinvar_qa.qa import text_to_sql
from clinvar_qa.qa.runner import QueryResult

QUESTION = "How many GRCh38 variants are on chromosome 7?"
SQL = "SELECT variant_count FROM chromosome_summary WHERE chromosome = '7'"


@pytest.fixture
def ollama_client(monkeypatch):
    client = Mock(spec=Client)
    monkeypatch.setattr(text_to_sql, "Client", lambda **kwargs: client)
    return client


def test_ask_prints_the_generated_query_and_result(monkeypatch, ollama_client):
    ollama_client.chat.return_value = ChatResponse(
        message=Message(role="assistant", content=f'{{"sql": "{SQL}"}}'),
    )
    run_query = Mock(return_value=QueryResult(("variant_count",), [(2,)]))
    monkeypatch.setattr(cli, "run_query", run_query)

    result = CliRunner().invoke(cli.app, ["ask", QUESTION])

    assert result.exit_code == 0, result.output
    assert SQL in result.output
    assert "│ 2" in result.output
    run_query.assert_called_once_with(SQL)
    assert ollama_client.chat.call_args.kwargs["messages"][-1]["content"] == QUESTION


@pytest.mark.parametrize("content", ['{"sql": null}', 'unstructured response'])
def test_ask_stops_before_querying_when_ollama_has_no_sql(monkeypatch, ollama_client, content):
    ollama_client.chat.return_value = ChatResponse(
        message=Message(role="assistant", content=content),
    )
    run_query = Mock()
    monkeypatch.setattr(cli, "run_query", run_query)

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
