from runpy import run_path
from unittest.mock import Mock

from clinvar_qa.config import ROOT_DIR
from clinvar_qa.qa import text_to_sql


def test_eval_requires_database_settings_before_calling_ollama(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL_READONLY", raising=False)
    generate_sql = Mock(side_effect=AssertionError("Evaluation called Ollama without a database"))
    monkeypatch.setattr(text_to_sql, "generate_sql", generate_sql)
    evaluate = run_path(str(ROOT_DIR / "eval" / "run_eval.py"))

    assert evaluate["main"]() == 1
    assert "Set DATABASE_URL_READONLY" in capsys.readouterr().err
    generate_sql.assert_not_called()
