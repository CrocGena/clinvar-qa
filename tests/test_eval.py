import hashlib
from runpy import run_path
from unittest.mock import Mock

import pytest
import yaml

from clinvar_qa.config import EVAL_QUESTIONS_PATH, ROOT_DIR
from clinvar_qa.load import SAMPLE_PATH
from clinvar_qa.qa import questions, runner

SUITE = yaml.safe_load(EVAL_QUESTIONS_PATH.read_text(encoding="utf-8"))
QUESTIONS = SUITE["questions"]


def test_eval_requires_database_settings_before_calling_ollama(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL_READONLY", raising=False)
    generate_sql = Mock(side_effect=AssertionError("Evaluation called Ollama without a database"))
    monkeypatch.setattr(questions, "generate_sql", generate_sql)
    evaluate = run_path(str(ROOT_DIR / "eval" / "run_eval.py"))

    assert evaluate["main"]([]) == 1
    assert "Set DATABASE_URL_READONLY" in capsys.readouterr().err
    generate_sql.assert_not_called()


def test_eval_limit_sends_only_the_first_question_to_ollama(monkeypatch, capsys):
    first = QUESTIONS[0]
    query = "SELECT 2"
    generate_sql = Mock(return_value=query)
    run_query = Mock(return_value=runner.QueryResult(("count",), [(2,)]))
    monkeypatch.setattr(questions, "generate_sql", generate_sql)
    monkeypatch.setattr(questions, "run_query", run_query)
    monkeypatch.setenv("DATABASE_URL_READONLY", "user=clinvar_readonly")
    monkeypatch.delenv("DATABASE_URL_QUERY_LOG", raising=False)
    evaluate = run_path(str(ROOT_DIR / "eval" / "run_eval.py"))

    assert evaluate["main"](["--limit", "1"]) == 0
    assert "1/1 fixture questions passed" in capsys.readouterr().out
    generate_sql.assert_called_once_with(first["question"])
    run_query.assert_called_once_with(query, parameters=None, include_provenance=False)


def test_eval_case_selection_sends_only_the_selected_questions(monkeypatch, capsys):
    selected = [QUESTIONS[0], QUESTIONS[2]]
    generate_sql = Mock(return_value="SELECT 2")
    run_query = Mock(
        side_effect=[
            runner.QueryResult(("count",), [tuple(row) for row in case["expected_rows"]])
            for case in selected
        ]
    )
    monkeypatch.setattr(questions, "generate_sql", generate_sql)
    monkeypatch.setattr(questions, "run_query", run_query)
    monkeypatch.setenv("DATABASE_URL_READONLY", "user=clinvar_readonly")
    monkeypatch.delenv("DATABASE_URL_QUERY_LOG", raising=False)
    evaluate = run_path(str(ROOT_DIR / "eval" / "run_eval.py"))

    assert evaluate["main"](["--case", selected[0]["id"], "--case", selected[1]["id"]]) == 0
    assert "2/2 fixture questions passed" in capsys.readouterr().out
    assert [call.args[0] for call in generate_sql.call_args_list] == [
        case["question"] for case in selected
    ]


def test_evaluation_fixture_matches_pinned_checksum():
    assert hashlib.sha256(SAMPLE_PATH.read_bytes()).hexdigest() == SUITE["fixture_sha256"]


@pytest.mark.parametrize("case", QUESTIONS, ids=[case["id"] for case in QUESTIONS])
def test_reference_sql_matches_expected_fixture_rows(fixture_database, case):
    result = runner.run_query(case["reference_sql"])

    assert [list(row) for row in result.rows] == case["expected_rows"]
