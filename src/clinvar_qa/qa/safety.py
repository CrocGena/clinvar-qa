"""Validate and bound SQL generated for the QA layer."""

from collections.abc import Collection

import sqlparse
from sqlparse.exceptions import SQLParseError
from sqlparse.sql import Identifier, IdentifierList, Statement
from sqlparse.tokens import DML, Comment, Keyword, Number, Punctuation, Whitespace

FORBIDDEN_KEYWORDS = frozenset(
    {
        "INSERT",
        "UPDATE",
        "DELETE",
        "DROP",
        "ALTER",
        "TRUNCATE",
        "CREATE",
        "GRANT",
        "REVOKE",
        "COPY",
        "EXECUTE",
        "INTO",
        "WITH",
        "UNION",
        "INTERSECT",
        "EXCEPT",
    }
)


class UnsafeSQLError(ValueError):
    """Raised when a generated SQL query fails safety checks."""


def _extract_view_names(statement: Statement) -> list[str]:
    select_count = sum(
        1
        for token in statement.flatten()
        if token.ttype in DML and token.value.upper() == "SELECT"
    )
    if select_count != 1:
        raise UnsafeSQLError(
            "Nested SELECTs, CTEs, and set operations are not supported."
        )

    view_names: list[str] = []
    waiting_for_source = False

    for token in statement.tokens:
        if token.ttype in Keyword:
            words = token.value.upper().split()
            if words == ["FROM"] or words[-1:] == ["JOIN"]:
                waiting_for_source = True
                continue

        if not waiting_for_source:
            continue

        if token.ttype in Whitespace or token.ttype in Comment:
            continue

        if isinstance(token, Identifier):
            identifiers = [token]
        elif isinstance(token, IdentifierList):
            identifiers = list(token.get_identifiers())
        else:
            raise UnsafeSQLError("Unsupported FROM/JOIN source syntax.")

        for identifier in identifiers:
            schema = identifier.get_parent_name()
            name = identifier.get_real_name()

            if not name or (
                schema is not None and schema.casefold() != "public"
            ):
                raise UnsafeSQLError("Unsupported schema or view name.")

            view_names.append(name.casefold())

        waiting_for_source = False

    if waiting_for_source:
        raise UnsafeSQLError("Missing view after FROM/JOIN.")

    return view_names


def _validate_existing_limit(
    statement: Statement,
    max_rows: int,
) -> bool:
    tokens = list(statement.flatten())
    limit_indexes = [
        index
        for index, token in enumerate(tokens)
        if token.ttype in Keyword and token.value.upper() == "LIMIT"
    ]

    if not limit_indexes:
        return False

    if len(limit_indexes) != 1:
        raise UnsafeSQLError("Only one LIMIT clause is allowed.")

    limit_index = limit_indexes[0]
    limit_value_token = None

    for token in tokens[limit_index + 1 :]:
        if token.ttype in Whitespace or token.ttype in Comment:
            continue
        limit_value_token = token
        break

    if limit_value_token is None or limit_value_token.ttype not in Number.Integer:
        raise UnsafeSQLError("LIMIT must use an integer literal.")

    limit_value = int(limit_value_token.value)
    if limit_value > max_rows:
        raise UnsafeSQLError(f"LIMIT cannot exceed {max_rows}.")

    return True


def _append_limit(statement: Statement, max_rows: int) -> str:
    tokens = statement.tokens
    semicolon_index = next(
        (
            index
            for index, token in enumerate(tokens)
            if token.ttype in Punctuation and token.value == ";"
        ),
        None,
    )

    if semicolon_index is None:
        return f"{str(statement).rstrip()}\nLIMIT {max_rows}"

    trailing_tokens = tokens[semicolon_index + 1 :]
    if any(
        token.ttype not in Whitespace and token.ttype not in Comment
        for token in trailing_tokens
    ):
        raise UnsafeSQLError("Unexpected content after statement terminator.")

    query_body = "".join(str(token) for token in tokens[:semicolon_index]).rstrip()
    trailing_text = "".join(str(token) for token in trailing_tokens)

    return f"{query_body}\nLIMIT {max_rows};{trailing_text}"


def validate_and_limit(
    query: str,
    *,
    allowed_views: Collection[str],
    max_rows: int = 500,
) -> str:
    """Return one safe SELECT, adding a LIMIT when needed."""
    if not query.strip():
        raise UnsafeSQLError("SQL query is empty.")

    if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows <= 0:
        raise ValueError("max_rows must be a positive integer.")

    try:
        statements = sqlparse.split(query)
        if len(statements) != 1:
            raise UnsafeSQLError("Exactly one SQL statement is allowed.")

        parsed = sqlparse.parse(statements[0])
    except (SQLParseError, RecursionError) as exc:
        raise UnsafeSQLError("SQL could not be parsed.") from exc

    if len(parsed) != 1 or parsed[0].get_type() != "SELECT":
        raise UnsafeSQLError("Only SELECT statements are allowed.")

    statement = parsed[0]

    for token in statement.flatten():
        if token.ttype in Keyword and token.value.upper() in FORBIDDEN_KEYWORDS:
            raise UnsafeSQLError(
                f"Forbidden SQL keyword: {token.value.upper()}"
            )

    view_names = _extract_view_names(statement)
    if not view_names:
        raise UnsafeSQLError("Query must read from an allowed view.")

    normalized_allowed_views = {
        view.casefold() for view in allowed_views
    }
    for view_name in view_names:
        if view_name not in normalized_allowed_views:
            raise UnsafeSQLError(f"View is not allowed: {view_name}")

    if _validate_existing_limit(statement, max_rows):
        return statements[0]

    return _append_limit(statement, max_rows)