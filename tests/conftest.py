import os

import pytest


@pytest.fixture
def fixture_database(monkeypatch):
    database_url = os.getenv("CLINVAR_TEST_DATABASE_URL_READONLY")
    if not database_url:
        pytest.skip("Set CLINVAR_TEST_DATABASE_URL_READONLY to a database loaded with the fixture.")
    monkeypatch.setenv("DATABASE_URL_READONLY", database_url)
    return database_url
