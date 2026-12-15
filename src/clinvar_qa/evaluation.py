"""Metadata and snapshot checks for reproducible model evaluations."""

import os
import re
from dataclasses import dataclass

import httpx
import psycopg

from clinvar_qa.config import QA_MODEL_NAME, QA_OLLAMA_HOST
from clinvar_qa.snapshots import DatasetSnapshot, SnapshotMismatchError, active_snapshot


@dataclass(frozen=True)
class ModelInfo:
    digest: str
    version: str


def describe_model() -> ModelInfo:
    host = os.getenv("OLLAMA_HOST") or QA_OLLAMA_HOST
    if "://" not in host:
        host = f"http://{host}"
    try:
        with httpx.Client(base_url=host, timeout=5) as client:
            tags = client.get("/api/tags").raise_for_status().json()["models"]
            version = client.get("/api/version").raise_for_status().json()["version"]
        digest = next(
            tag["digest"] for tag in tags if (tag.get("model") or tag.get("name")) == QA_MODEL_NAME
        )
    except (httpx.HTTPError, KeyError, TypeError, ValueError, StopIteration) as error:
        raise ValueError(f"Ollama metadata for {QA_MODEL_NAME} is unavailable.") from error
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Ollama did not report a model SHA-256 digest.")
    return ModelInfo(digest, str(version))


def describe_evaluation_database(
    database_url: str, expected_hash: str
) -> tuple[DatasetSnapshot, str]:
    with psycopg.connect(
        database_url, connect_timeout=3, options="-c statement_timeout=5000"
    ) as conn:
        conn.read_only = True
        snapshot = active_snapshot(conn)
        version = conn.execute("SHOW server_version").fetchone()
    if snapshot is None or snapshot.file_sha256 != expected_hash:
        raise SnapshotMismatchError("The suite checksum differs from the active dataset.")
    return snapshot, str(version[0]) if version is not None else "unknown"
