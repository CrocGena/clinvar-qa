"""Versioned research answer types and the boundary for application integrations."""

import math
from typing import Literal, Protocol

from pydantic import BaseModel, JsonValue

from clinvar_qa.config import QA_MODEL_NAME
from clinvar_qa.qa.questions import answer_question
from clinvar_qa.qa.runner import get_readonly_database_url
from clinvar_qa.snapshots import DatasetSnapshot, SnapshotMismatchError, read_active_snapshot


class ResearchAnswer(BaseModel):
    answer: str
    columns: list[str]
    rows: list[list[JsonValue]]
    row_count: int
    sql: str
    parameters: list[str]
    source: Literal["template", "model"]
    model: str | None
    dataset: DatasetSnapshot | None


class ResearchAdapter(Protocol):
    def ask(
        self, question: str, *, user_id: int, snapshot_sha256: str | None = None
    ) -> ResearchAnswer: ...


def _json_value(value: object) -> JsonValue:
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, list | tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    # Dates, precise decimals, and other PostgreSQL types retain their text representation.
    return str(value)


class LocalResearchAdapter:
    def ask(
        self, question: str, *, user_id: int, snapshot_sha256: str | None = None
    ) -> ResearchAnswer:
        snapshot = read_active_snapshot(get_readonly_database_url())
        if snapshot_sha256 is not None and (
            snapshot is None or snapshot.file_sha256 != snapshot_sha256
        ):
            raise SnapshotMismatchError("The selected dataset is not active.")
        if snapshot is None:
            raise ValueError("Load a dataset before asking a research question.")
        sql, result = answer_question(
            question, app_user_id=user_id, expected_snapshot=snapshot.file_sha256
        )
        rows = [[_json_value(value) for value in row] for row in result.rows]
        count = len(rows)
        answer = f"Returned {count} {'row' if count == 1 else 'rows'} from ClinVar."
        if count == 1 and len(result.columns) == 1:
            label = result.columns[0].replace("_", " ").capitalize()
            value = rows[0][0]
            answer = f"{label} is {'NULL' if value is None else value}."
        return ResearchAnswer(
            answer=answer,
            columns=list(result.columns),
            rows=rows,
            row_count=count,
            sql=result.executed_sql or sql,
            parameters=list(result.parameters),
            source="template" if result.parameters else "model",
            model=None if result.parameters else QA_MODEL_NAME,
            dataset=result.snapshot,
        )
