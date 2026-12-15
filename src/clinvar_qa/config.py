"""Load settings for the ClinVar loader and query runner.

The source URL comes from config/settings.yaml. DATABASE_URL points to the
database the loader writes to.
"""

import os
import pathlib
from typing import TypedDict, cast

import yaml


class _DataSettings(TypedDict):
    source_url: str


class _IngestSettings(TypedDict):
    batch_size: int


class _QASettings(TypedDict):
    allowed_views: list[str]
    max_rows: int
    statement_timeout_ms: int
    model_name: str
    ollama_host: str


class _EvalSettings(TypedDict):
    questions_file: str


class _TeamSettings(TypedDict):
    question_max_chars: int
    request_max_bytes: int
    max_concurrent_queries: int
    history_retention_days: int


class _UpdateSettings(TypedDict):
    archive_dir: str
    max_archives: int
    max_download_bytes: int
    max_rejected_fraction: float


class _Settings(TypedDict):
    data: _DataSettings
    ingest: _IngestSettings
    qa: _QASettings
    eval: _EvalSettings
    team: _TeamSettings
    updates: _UpdateSettings


ROOT_DIR = pathlib.Path(__file__).parent.parent.parent

with (ROOT_DIR / "config" / "settings.yaml").open(encoding="utf-8") as config_file:
    _cfg = cast(_Settings, yaml.safe_load(config_file))

SOURCE_URL = _cfg["data"]["source_url"]
INGEST_BATCH_SIZE = _cfg["ingest"]["batch_size"]
DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://clinvar_admin:changeme@localhost:5432/clinvar",
)
QA_ALLOWED_VIEWS = tuple(_cfg["qa"]["allowed_views"])
QA_MAX_ROWS = _cfg["qa"]["max_rows"]
QA_STATEMENT_TIMEOUT_MS = _cfg["qa"]["statement_timeout_ms"]
QA_MODEL_NAME = _cfg["qa"]["model_name"]
QA_OLLAMA_HOST = _cfg["qa"]["ollama_host"]
EVAL_QUESTIONS_PATH = ROOT_DIR / _cfg["eval"]["questions_file"]
TEAM_SETTINGS = _cfg["team"]
UPDATE_SETTINGS = _cfg["updates"]


def snapshot_archive_dir() -> pathlib.Path:
    return ROOT_DIR / os.getenv("CLINVAR_SNAPSHOT_DIR", UPDATE_SETTINGS["archive_dir"])
