import os
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import InsufficientPrivilege

from clinvar_qa.config import TEAM_SETTINGS
from clinvar_qa.qa import questions
from clinvar_qa.qa.text_to_sql import SQLGenerationError, UnanswerableQuestionError
from clinvar_qa.team import issue_token


@pytest.fixture
def client():
    testclient = pytest.importorskip("fastapi.testclient")
    from clinvar_qa.web import create_app

    return testclient.TestClient(create_app())


@pytest.fixture
def accounts(fixture_database, monkeypatch):
    admin = os.getenv("CLINVAR_TEST_DATABASE_URL")
    team = os.getenv("CLINVAR_TEST_DATABASE_URL_TEAM")
    writer = os.getenv("CLINVAR_TEST_DATABASE_URL_QUERY_LOG")
    if not (admin and team and writer):
        pytest.skip("Set the team, admin, and query log test database URLs.")
    monkeypatch.setenv("DATABASE_URL_TEAM", team)
    monkeypatch.setenv("DATABASE_URL_QUERY_LOG", writer)
    identifiers = [f"test-{uuid4().hex}" for _ in range(3)]
    try:
        tokens = [issue_token(admin, name, "researcher") for name in identifiers[:2]]
        tokens.append(issue_token(admin, identifiers[2], "administrator"))
        yield admin, team, identifiers, [{"Authorization": f"Bearer {token}"} for token in tokens]
    finally:
        with psycopg.connect(admin) as conn:
            conn.execute(
                "DELETE FROM public.query_log WHERE app_user_id IN "
                "(SELECT user_id FROM public.app_users WHERE username = ANY(%s))",
                (identifiers,),
            )
            conn.execute("DELETE FROM public.app_users WHERE username = ANY(%s)", (identifiers,))


@pytest.mark.parametrize("path", ["me", "snapshots", "history"])
def test_team_endpoints_require_a_token(client, path):
    response = client.get(f"/api/v1/{path}")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_api_serves_local_workspace_and_contract(client):
    page = client.get("/")
    contract = client.get("/api/v1/openapi.json").json()

    assert page.status_code == 200
    assert "Explore ClinVar records" in page.text
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    assert set(contract["paths"]) >= {"/api/v1/health", "/api/v1/questions"}
    responses = contract["paths"]["/api/v1/questions"]["post"]["responses"]
    assert responses["422"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
    assert contract["components"]["schemas"]["ErrorResponse"]["properties"]["detail"]["type"] == (
        "string"
    )


def test_query_requires_a_token_and_limits_request_bytes(client):
    endpoint = "/api/v1/questions"
    missing_token = client.post(endpoint, json={"question": "Gene summary for WDR35"})
    assert missing_token.status_code == 401
    assert missing_token.headers["WWW-Authenticate"] == "Bearer"

    oversized = client.post(endpoint, json={"question": "x" * TEAM_SETTINGS["request_max_bytes"]})
    assert oversized.status_code == 413
    assert isinstance(oversized.json()["detail"], str)
    assert oversized.headers["Cache-Control"] == "no-store"


def test_api_template_provenance_and_scoped_history(client, accounts, monkeypatch):
    admin, _, names, (first, second, supervisor) = accounts
    generate = Mock(side_effect=AssertionError("Template questions should use reviewed SQL"))
    monkeypatch.setattr(questions, "generate_sql", generate)
    assert client.get("/api/v1/health").json()["status"] == "ready"
    catalogue = client.get("/api/v1/snapshots", headers=first).json()
    snapshot = catalogue[0]["dataset"]
    assert snapshot["active"] and snapshot["row_count"] == 25

    response = client.post(
        "/api/v1/questions",
        headers=first,
        json={"question": "Gene summary for WDR35", "snapshot_sha256": snapshot["file_sha256"]},
    )
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["rows"] == [[4, 4]] and answer["source"] == "template"
    assert "WHERE gene_symbol = %s" in answer["sql"]
    assert answer["sql"].endswith("LIMIT 500")
    assert answer["parameters"] == ["WDR35"] and answer["dataset"] == snapshot
    response = client.post(
        "/api/v1/questions",
        headers=second,
        json={"question": "How many variants are on chromosome 2?"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "Variant count is 4."
    assert response.json()["dataset"] == snapshot

    own = client.get("/api/v1/history", headers=first).json()
    team_history = client.get("/api/v1/history", headers=supervisor).json()
    assert [entry["asked_by"] for entry in own] == names[:1]
    assert own[0]["etl_run_id"] == snapshot["run_id"]
    assert "question" not in own[0] and "sql" not in own[0]
    assert set(names[:2]) <= {entry["asked_by"] for entry in team_history}
    generate.assert_not_called()
    with psycopg.connect(admin) as conn:
        row = conn.execute(
            "SELECT question, generated_sql FROM public.query_log JOIN public.app_users "
            "ON query_log.app_user_id = app_users.user_id WHERE username = %s",
            (names[0],),
        ).fetchone()
    assert row == ("[omitted]", "[omitted]")


def test_api_rejects_stale_snapshot_and_restricted_requests(client, accounts, monkeypatch):
    _, _, _, (headers, _, _) = accounts
    generate = Mock()
    monkeypatch.setattr(questions, "generate_sql", generate)
    assert client.post(
        "/api/v1/questions", headers=headers,
        json={"question": "How many variants are loaded?", "snapshot_sha256": "0" * 64},
    ).status_code == 409
    generate.assert_not_called()
    assert client.post(
        "/api/v1/questions", headers=headers, json={"question": "Diagnose my patient."},
    ).status_code == 422
    assert client.post(
        "/api/v1/questions", headers=headers,
        json={"question": "Gene summary for WDR35", "sql": "SELECT 1"},
    ).status_code == 422
    monkeypatch.setattr(
        questions, "generate_sql", Mock(return_value="SELECT COUNT(*) FROM variants")
    )
    assert client.post(
        "/api/v1/questions", headers=headers, json={"question": "How many variants are loaded?"},
    ).status_code == 422


@pytest.mark.parametrize(
    ("model_error", "status", "detail"),
    [
        (
            UnanswerableQuestionError(),
            422,
            "The available ClinVar views cannot answer this question.",
        ),
        (SQLGenerationError(), 502, "The local model could not generate a query."),
    ],
)
def test_api_distinguishes_unsupported_questions_from_model_errors(
    client, accounts, monkeypatch, model_error, status, detail
):
    _, _, _, (headers, _, _) = accounts
    monkeypatch.setattr(questions, "generate_sql", Mock(side_effect=model_error))
    response = client.post(
        "/api/v1/questions", headers=headers, json={"question": "How many variants are loaded?"},
    )

    assert response.status_code == status
    assert response.json() == {"detail": detail}


def test_rotation_revokes_old_credentials_and_team_role_has_no_variants(client, accounts):
    admin, team, names, (headers, _, _) = accounts
    new_token = issue_token(admin, names[0])

    assert client.get("/api/v1/me", headers=headers).status_code == 401
    assert client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {new_token}"}
    ).status_code == 200
    with psycopg.connect(team, autocommit=True) as conn:
        with pytest.raises(InsufficientPrivilege):
            conn.execute("SELECT COUNT(*) FROM public.variants_grch38")
        with pytest.raises(InsufficientPrivilege):
            conn.execute("SELECT COUNT(*) FROM public.query_log")
