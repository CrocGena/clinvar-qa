"""Compare live Ollama answers with known results from the sample fixture."""

import argparse
import sys

import psycopg
import yaml

from clinvar_qa.config import EVAL_QUESTIONS_PATH, QA_MODEL_NAME
from clinvar_qa.qa.questions import answer_question
from clinvar_qa.qa.runner import get_readonly_database_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--limit", type=int, help="Run only the first N questions.")
    selection.add_argument(
        "--case", action="append", metavar="ID", help="Run this case ID. Repeat to select more."
    )
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be a positive integer.")

    try:
        get_readonly_database_url()
    except ValueError as error:
        print(f"Evaluation setup failed. {error}", file=sys.stderr)
        return 1

    suite = yaml.safe_load(EVAL_QUESTIONS_PATH.read_text(encoding="utf-8"))
    cases = suite["questions"]
    if args.case:
        selected = set(args.case)
        unknown = selected - {case["id"] for case in cases}
        if unknown:
            parser.error(f"Unknown case IDs: {', '.join(sorted(unknown))}.")
        cases = [case for case in cases if case["id"] in selected]
    else:
        cases = cases[:args.limit]
    passed = 0
    print(f"Model: {QA_MODEL_NAME}", flush=True)
    print(f"Expected fixture SHA-256: {suite['fixture_sha256']}", flush=True)
    for case in cases:
        try:
            sql, result = answer_question(case["question"], use_templates=False)
            rows = [list(row) for row in result.rows]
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
