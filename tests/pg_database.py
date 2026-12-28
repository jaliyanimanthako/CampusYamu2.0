"""Prepares a throwaway Postgres (CAMPUSYAMU_TEST_PG_URL) like a Supabase project: its roles, auth.users, our tables."""

from __future__ import annotations

from pathlib import Path
from typing import Any

MIGRATIONS = Path(__file__).resolve().parents[1] / "supabase/migrations"
ROLES = ("anon", "authenticated", "supabase_auth_admin")


def migrate(conn: Any) -> None:
    """Safe to run again; `conn` must be in autocommit mode."""

    for role in ROLES:
        conn.execute(f"do $$ begin create role {role}; exception when duplicate_object or unique_violation then null; "
                     "end $$")
    conn.execute("create schema if not exists auth")
    conn.execute("create table if not exists auth.users (id uuid primary key)")
    for migration in sorted(MIGRATIONS.glob("*.sql")):
        conn.execute(migration.read_text())
