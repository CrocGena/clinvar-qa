.PHONY: test ingest lint setup

test:
	PYTHONPATH=src .venv/bin/pytest

lint:
	.venv/bin/ruff check src/ tests/

ingest:
	PYTHONPATH=src .venv/bin/python -m clinvar_qa.load

setup:
	python -m venv .venv && .venv/bin/pip install -e ".[dev]"