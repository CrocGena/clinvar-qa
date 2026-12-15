.PHONY: test ingest lint setup

PYTHON ?= .venv/bin/python
RUFF ?= .venv/bin/ruff

test:
	PYTHONPATH=src $(PYTHON) -m pytest

lint:
	$(RUFF) check src/ tests/ eval/

ingest:
	PYTHONPATH=src $(PYTHON) -m clinvar_qa.load

setup:
	python -m venv .venv && .venv/bin/pip install -e ".[dev]"
