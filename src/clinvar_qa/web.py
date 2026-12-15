"""Optional local research web service with a versioned JSON API."""

from collections.abc import Awaitable, Callable
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from clinvar_qa.adapter import LocalResearchAdapter, ResearchAdapter, ResearchAnswer
from clinvar_qa.config import TEAM_SETTINGS
from clinvar_qa.qa.questions import ResearchScopeError
from clinvar_qa.qa.runner import get_readonly_database_url
from clinvar_qa.qa.safety import UnsafeSQLError
from clinvar_qa.qa.text_to_sql import SQLGenerationError, UnanswerableQuestionError
from clinvar_qa.snapshots import (
    DatasetSnapshot,
    SnapshotMismatchError,
    archive_path,
    read_active_snapshot,
    read_catalogue,
)
from clinvar_qa.team import HistoryEntry, TeamUser, authenticate, query_history

ASSETS = Path(__file__).with_name("web_assets")
bearer = HTTPBearer(auto_error=False)


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=TEAM_SETTINGS["question_max_chars"])
    snapshot_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class SnapshotEntry(BaseModel):
    dataset: DatasetSnapshot
    archive_present: bool


class ErrorResponse(BaseModel):
    detail: str


def _error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {status: {"model": ErrorResponse} for status in statuses}


def _principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> TeamUser:
    try:
        user = authenticate(credentials.credentials) if credentials else None
    except (ValueError, psycopg.Error) as error:
        raise HTTPException(503, "Team authentication is unavailable.") from error
    if user is None:
        raise HTTPException(
            401, "A valid team token is required.", headers={"WWW-Authenticate": "Bearer"}
        )
    return user


def create_app(adapter: ResearchAdapter | None = None) -> FastAPI:
    service = adapter if adapter is not None else LocalResearchAdapter()
    query_slots = BoundedSemaphore(TEAM_SETTINGS["max_concurrent_queries"])
    app = FastAPI(
        title="ClinVar QA Research API",
        version="1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )

    @app.middleware("http")
    async def set_response_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if response.status_code == 413:
            response = JSONResponse({"detail": "The request is too large."}, 413)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        _request: Request, _error: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse({"detail": "The request does not match the API schema."}, 422)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(ASSETS / "index.html")

    @app.get("/api/v1/health", responses=_error_responses(503))
    def health() -> dict[str, str]:
        try:
            snapshot = read_active_snapshot(get_readonly_database_url())
        except (ValueError, psycopg.Error) as error:
            raise HTTPException(503, "The dataset database is unavailable.") from error
        if snapshot is None:
            raise HTTPException(503, "Load a dataset to make the query service ready.")
        return {"status": "ready", "assembly": "GRCh38"}

    @app.get("/api/v1/me", responses=_error_responses(401, 503))
    def me(user: Annotated[TeamUser, Depends(_principal)]) -> TeamUser:
        return user

    @app.post(
        "/api/v1/questions",
        max_body_size=TEAM_SETTINGS["request_max_bytes"],
        responses=_error_responses(400, 401, 409, 413, 422, 429, 502, 503, 504),
    )
    def ask(
        payload: QuestionRequest, user: Annotated[TeamUser, Depends(_principal)]
    ) -> ResearchAnswer:
        if not query_slots.acquire(blocking=False):
            raise HTTPException(429, "The query service is busy. Try again shortly.")
        try:
            return service.ask(
                payload.question, user_id=user.user_id, snapshot_sha256=payload.snapshot_sha256
            )
        except SnapshotMismatchError as error:
            raise HTTPException(409, "The selected snapshot is not active.") from error
        except (ResearchScopeError, UnsafeSQLError) as error:
            raise HTTPException(422, "Use a public ClinVar research question.") from error
        except UnanswerableQuestionError as error:
            raise HTTPException(
                422, "The available ClinVar views cannot answer this question."
            ) from error
        except SQLGenerationError as error:
            raise HTTPException(502, "The local model could not generate a query.") from error
        except psycopg.errors.QueryCanceled as error:
            raise HTTPException(504, "The database query exceeded its time limit.") from error
        except (ValueError, psycopg.Error) as error:
            raise HTTPException(503, "The query could not be completed.") from error
        finally:
            query_slots.release()

    @app.get("/api/v1/history", responses=_error_responses(401, 422, 503))
    def history(
        user: Annotated[TeamUser, Depends(_principal)],
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        before: Annotated[int | None, Query(ge=1, le=9223372036854775807)] = None,
    ) -> list[HistoryEntry]:
        try:
            return query_history(user, limit, before)
        except (ValueError, psycopg.Error) as error:
            raise HTTPException(503, "Query history is unavailable.") from error

    @app.get("/api/v1/snapshots", responses=_error_responses(401, 503))
    def snapshots(_user: Annotated[TeamUser, Depends(_principal)]) -> list[SnapshotEntry]:
        try:
            return [
                SnapshotEntry(
                    dataset=snapshot, archive_present=archive_path(snapshot.file_sha256).is_file()
                )
                for snapshot in read_catalogue(get_readonly_database_url())
            ]
        except (ValueError, psycopg.Error) as error:
            raise HTTPException(503, "The snapshot catalogue is unavailable.") from error

    app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")
    return app


app = create_app()
