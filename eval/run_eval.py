"""Compare live Ollama answers with known results from the sample fixture."""

import argparse
import hashlib
import platform
import re
import sys
from pathlib import Path

import psycopg
import yaml

from clinvar_qa.config import EVAL_QUESTIONS_PATH, QA_MODEL_NAME
from clinvar_qa.evaluation import describe_evaluation_database, describe_model
from clinvar_qa.qa.prompts import SYSTEM_PROMPT
from clinvar_qa.qa.questions import answer_question
from clinvar_qa.qa.runner import get_readonly_database_url
from clinvar_qa.snapshots import SnapshotMismatchError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--limit", type=int, help="Run only the first N questions.")
    selection.add_argument(
        "--case", action="append", metavar="ID", help="Run this case ID. Repeat to select more."
    )
    parser.add_argument("--suite", type=Path, default=EVAL_QUESTIONS_PATH, help="Pinned YAML suite")
    parser.add_argument("--model-digest", help="Require a specific Ollama model SHA-256 digest.")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be a positive integer.")

    try:
        database_url = get_readonly_database_url()
    except ValueError as error:
        print(f"Evaluation setup failed. {error}", file=sys.stderr)
        return 1

    try:
        suite = yaml.safe_load(args.suite.read_text(encoding="utf-8"))
        expected_hash = suite.get("dataset_sha256") or suite["fixture_sha256"]
        if not re.fullmatch(r"[a-f0-9]{64}", expected_hash) or not suite["questions"]:
            raise ValueError("A suite requires a SHA-256 and one or more questions.")
    except (OSError, KeyError, TypeError, ValueError, AttributeError, yaml.YAMLError) as error:
        print(f"Invalid evaluation suite. {error}", file=sys.stderr)
        return 1
    cases = suite["questions"]
    if args.case:
        selected = set(args.case)
        unknown = selected - {case["id"] for case in cases}
        if unknown:
            parser.error(f"Unknown case IDs: {', '.join(sorted(unknown))}.")
        cases = [case for case in cases if case["id"] in selected]
    else:
        cases = cases[:args.limit]
    try:
        snapshot, pg_version = describe_evaluation_database(database_url, expected_hash)
        model = describe_model()
        if args.model_digest and args.model_digest != model.digest:
            raise ValueError("The installed Ollama model differs from the requested digest.")
    except (ValueError, psycopg.Error) as error:
        detail = str(error) if isinstance(error, ValueError) else "Check the database migrations."
        print(f"Evaluation setup failed. {detail}", file=sys.stderr)
        return 1

    passed = 0
    print(f"Model: {QA_MODEL_NAME}", flush=True)
    print(f"Model digest: {model.digest}", flush=True)
    prompt_hash = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()
    print(f"System prompt SHA-256: {prompt_hash}", flush=True)
    print(f"Ollama: {model.version} · PostgreSQL: {pg_version}", flush=True)
    print(f"Python: {platform.python_version()} · Psycopg: {psycopg.__version__}", flush=True)
    print(f"Expected dataset SHA-256: {expected_hash}", flush=True)
    release = snapshot.release_id or "sample"
    print(f"Active ETL run: {snapshot.run_id} · Release: {release}", flush=True)
    for case in cases:
        try:
            sql, result = answer_question(
                case["question"], use_templates=False, expected_snapshot=expected_hash
            )
            rows = [list(row) for row in result.rows]
        except SnapshotMismatchError as error:
            print(f"Evaluation aborted. {error}", file=sys.stderr)
            return 1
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

    try:
        if describe_model().digest != model.digest:
            raise ValueError("The installed model digest changed during the evaluation.")
    except ValueError as error:
        print(f"Evaluation aborted. {error}", file=sys.stderr)
        return 1
    scope = "fixture" if "fixture_sha256" in suite else "dataset"
    print(f"{passed}/{len(cases)} {scope} questions passed")
    return int(passed != len(cases))


if __name__ == "__main__":
    raise SystemExit(main())
