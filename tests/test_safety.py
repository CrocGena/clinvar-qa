import pytest

from clinvar_qa.qa.safety import UnsafeSQLError, validate_and_limit

ALLOWED_VIEWS = {
    "variants_grch38",
    "gene_summary",
    "significance_summary",
    "chromosome_summary",
}


def test_allowed_select_gets_default_limit():
    result = validate_and_limit(
        "SELECT * FROM variants_grch38",
        allowed_views=ALLOWED_VIEWS,
    )

    assert result.upper().endswith("LIMIT 500")


def test_rejects_delete_statement():
    with pytest.raises(UnsafeSQLError):
        validate_and_limit(
            "DELETE FROM variants_grch38",
            allowed_views=ALLOWED_VIEWS,
        )


def test_rejects_multiple_statements():
    with pytest.raises(UnsafeSQLError):
        validate_and_limit(
            "SELECT * FROM variants_grch38; DELETE FROM variants_grch38",
            allowed_views=ALLOWED_VIEWS,
        )


def test_rejects_disallowed_view():
    with pytest.raises(UnsafeSQLError):
        validate_and_limit(
            "SELECT * FROM private_table",
            allowed_views=ALLOWED_VIEWS,
        )


def test_preserves_existing_limit_below_max():
    result = validate_and_limit(
        "SELECT * FROM variants_grch38 LIMIT 25",
        allowed_views=ALLOWED_VIEWS,
        max_rows=500,
    )

    assert result.upper().endswith("LIMIT 25")


def test_rejects_limit_above_max():
    with pytest.raises(UnsafeSQLError):
        validate_and_limit(
            "SELECT * FROM variants_grch38 LIMIT 1000",
            allowed_views=ALLOWED_VIEWS,
            max_rows=500,
        )


def test_rejects_select_into():
    with pytest.raises(UnsafeSQLError):
        validate_and_limit(
            "SELECT * INTO new_table FROM variants_grch38",
            allowed_views=ALLOWED_VIEWS,
        )


def test_rejects_empty_query():
    with pytest.raises(UnsafeSQLError):
        validate_and_limit(
            "   ",
            allowed_views=ALLOWED_VIEWS,
        )