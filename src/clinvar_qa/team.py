"""Authenticate research team members and administer their access from the terminal."""

import argparse
import hashlib
import os
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import TupleRow

from clinvar_qa.config import TEAM_SETTINGS

Role = Literal["administrator", "researcher"]
_TOKEN = re.compile(r"cvqa_[A-Za-z0-9_-]{43}")
_USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{1,39}")


@dataclass(frozen=True)
class TeamUser:
    user_id: int
    username: str
    role: Role


@dataclass(frozen=True)
class HistoryEntry:
    query_id: int
    logged_at: datetime
    asked_by: str
    model_name: str
    status: str
    elapsed_ms: int
    result_row_count: int | None
    etl_run_id: int | None
    release_id: str | None
    file_sha256: str | None


def _read_connection() -> psycopg.Connection[TupleRow]:
    url = os.getenv("DATABASE_URL_TEAM", "")
    if conninfo_to_dict(url).get("user") != "clinvar_team":
        raise ValueError("Set DATABASE_URL_TEAM to a connection for clinvar_team.")
    conn = psycopg.connect(url, connect_timeout=3, options="-c statement_timeout=5000")
    conn.read_only = True
    return conn


def authenticate(token: str) -> TeamUser | None:
    if not _TOKEN.fullmatch(token):
        return None
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    with _read_connection() as conn:
        row = conn.execute(
            "SELECT user_id, username, role FROM public.app_users "
            "WHERE token_digest = %s AND revoked_at IS NULL",
            (digest,),
        ).fetchone()
    return TeamUser(*row) if row is not None else None


def query_history(user: TeamUser, limit: int, before: int | None = None) -> list[HistoryEntry]:
    with _read_connection() as conn:
        rows = conn.execute(
            """
            SELECT query_id, logged_at, asked_by, model_name, status, elapsed_ms,
                   result_row_count, etl_run_id, release_id, file_sha256
            FROM public.team_query_history
            WHERE (%s OR app_user_id = %s) AND (%s::bigint IS NULL OR query_id < %s)
            ORDER BY query_id DESC LIMIT %s
            """,
            (user.role == "administrator", user.user_id, before, before, limit),
        ).fetchall()
    return [HistoryEntry(*row) for row in rows]


def issue_token(database_url: str, username: str, role: Role | None = None) -> str:
    """Create a user when a role is supplied, or rotate an existing user's token."""
    if not _USERNAME.fullmatch(username):
        raise ValueError("Use a lowercase username of 2 to 40 letters, digits, or ._- characters.")
    token = f"cvqa_{secrets.token_urlsafe(32)}"
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    with psycopg.connect(database_url, connect_timeout=3) as conn:
        if role is not None:
            conn.execute(
                "INSERT INTO public.app_users (username, role, token_digest) VALUES (%s, %s, %s)",
                (username, role, digest),
            )
        elif conn.execute(
            "UPDATE public.app_users SET token_digest = %s, revoked_at = NULL WHERE username = %s",
            (digest, username),
        ).rowcount != 1:
            raise ValueError("Team user not found.")
    return token


def prune_history(database_url: str, *, days: int, apply: bool = False) -> int:
    if days < 1:
        raise ValueError("Retention days must be positive.")
    with psycopg.connect(database_url, connect_timeout=3) as conn:
        if apply:
            return conn.execute(
                "DELETE FROM public.query_log WHERE logged_at < NOW() - make_interval(days => %s)",
                (days,),
            ).rowcount
        row = conn.execute(
            "SELECT COUNT(*) FROM public.query_log "
            "WHERE logged_at < NOW() - make_interval(days => %s)",
            (days,),
        ).fetchone()
        return row[0] if row is not None else 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-user")
    create.add_argument("username")
    create.add_argument("--role", choices=("researcher", "administrator"), default="researcher")
    commands.add_parser("rotate-token").add_argument("username")
    commands.add_parser("revoke-token").add_argument("username")
    prune = commands.add_parser("prune-history")
    prune.add_argument("--days", type=int, default=TEAM_SETTINGS["history_retention_days"])
    prune.add_argument("--apply", action="store_true", help="Delete eligible log entries.")
    args = parser.parse_args(argv)
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        parser.error("Set DATABASE_URL to a database administrator connection.")
    try:
        if args.command == "create-user":
            print(issue_token(database_url, args.username, args.role))
        elif args.command == "rotate-token":
            print(issue_token(database_url, args.username))
        elif args.command == "revoke-token":
            with psycopg.connect(database_url, connect_timeout=3) as conn:
                updated = conn.execute(
                    "UPDATE public.app_users SET revoked_at = NOW() WHERE username = %s",
                    (args.username,),
                ).rowcount
                if updated != 1:
                    raise ValueError("Team user not found.")
            print("Token revoked.")
        else:
            count = prune_history(database_url, days=args.days, apply=args.apply)
            print(f"{count} log entries {'removed' if args.apply else 'eligible for removal'}.")
    except psycopg.errors.UniqueViolation:
        parser.error("That team username is already in use.")
    except ValueError as error:
        parser.error(str(error))
    except psycopg.Error:
        parser.exit(1, "Team operation failed. Check DATABASE_URL and the migrations.\n")


if __name__ == "__main__":
    main()
