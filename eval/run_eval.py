"""Compare live Ollama answers with known results from the sample fixture."""

import sys

import psycopg
import yaml

from clinvar_qa.config import EVAL_QUESTIONS_PATH, QA_MODEL_NAME
from clinvar_qa.qa.runner import get_readonly_database_url, run_query
from clinvar_qa.qa.text_to_sql import generate_sql


def main() -> int:
    try:
        get_readonly_database_url()
    except ValueError as error:
        print(f"Evaluation setup failed. {error}", file=sys.stderr)
        return 1

    cases = yaml.safe_load(EVAL_QUESTIONS_PATH.read_text(encoding="utf-8"))
    passed = 0
    print(f"Model: {QA_MODEL_NAME}", flush=True)
    for case in cases:
        try:
            sql = generate_sql(case["question"])
            rows = [list(row) for row in run_query(sql).rows]
        except ValueError as error:
            print(f"FAIL {case['id']}: {error}", flush=True)
            continue
        except psycopg.Error as error:
            detail = error.diag.message_primary or "Check PostgreSQL and DATABASE_URL_READONLY."
            print(f"FAIL {case['id']}: {detail}", flush=True)
            continue

        expected = case["expected_rows"]
        if rows == expected:
            passed += 1
            print(f"PASS {case['id']}: {rows}", flush=True)
        else:
            print(f"FAIL {case['id']}: expected {expected}, got {rows}", flush=True)
            print(f"  Generated SQL: {sql}", flush=True)

    print(f"{passed}/{len(cases)} fixture questions passed")
    return int(passed != len(cases))


if __name__ == "__main__":
    raise SystemExit(main())
