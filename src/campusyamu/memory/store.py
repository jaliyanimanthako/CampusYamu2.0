"""Where the course chat's memory lives.

Three tables (supabase/migrations/ has the Postgres version):

    chat_conversations  one per student per course offering (user_id, uni_code): running summary and
                        how far the summary / the fact extraction have read (message seq numbers)
    chat_messages       every question and answer, numbered 1, 2, 3 ... within its conversation
    student_facts       short lasting facts about the student, shared by all their course chats
    daily_usage         how many paid calls each student made per day (chat, AI search, research)
    student_results     each student's latest search: the form they sent and the report (one row each)
    student_lists       each student's saved list of courses (their final list, in order): one row each, versioned
    admin_audit         what admins did (admin API): who, what, to which user, why, details
    account_status      a student's account status set by an admin: active or suspended (and until when)
    quota_grants        extra daily calls an admin gave a student (support, testing), each with an expiry
    plans               the plan catalog (Free, Plus, ...): per-day and per-month limits per paid call, prices
    subscriptions       which student is on which plan until when (manual now; a payment gateway later)
    app_flags           site switches set in the admin panel: maintenance, sign-ups, languages, paused features, budget
    announcements       site-wide notices (in English, Sinhala, Tamil) with a start and an end
    notifications       messages to one student (the bell): from an admin, or about extra calls or their plan
    llm_spend           what the AI calls cost, per day, feature and model (tokens, calls, USD), for budgets
    search_prints       short fingerprints of the results each account searched with (api/account_sharing.py):
                        one row per account and profile, to spot one account searching for many students

MemoryStore keeps them in a SQLite file (development and tests). PostgresMemoryStore keeps them in
Supabase Postgres; open_store() picks it when SUPABASE_DB_URL is set. Both run the same SQL (only the
parameter marker differs), and every method opens its own connection or takes one from the pool, so the
store can be used from the API thread and the background memory thread at once.
"""

from __future__ import annotations

import copy
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from decimal import Decimal
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from campusyamu.core import settings
from campusyamu.core.paths import PROJECT_ROOT

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    uni_code TEXT NOT NULL,
    course_code TEXT NOT NULL DEFAULT '',
    course_name TEXT NOT NULL DEFAULT '',
    university TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    summarized_through INTEGER NOT NULL DEFAULT 0,
    facts_through INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, uni_code)
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    sources TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    UNIQUE (conversation_id, seq)
);
CREATE TABLE IF NOT EXISTS student_facts (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    fact TEXT NOT NULL,
    category TEXT NOT NULL,
    source_uni_code TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS student_facts_user ON student_facts (user_id);
CREATE TABLE IF NOT EXISTS student_results (
    user_id TEXT PRIMARY KEY,
    form TEXT NOT NULL,
    report TEXT NOT NULL,
    used_llm INTEGER NOT NULL DEFAULT 0,
    saved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS student_lists (
    user_id TEXT PRIMARY KEY,
    uni_codes TEXT NOT NULL,
    version INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_audit (
    id TEXT PRIMARY KEY,
    at TEXT NOT NULL,
    admin_id TEXT NOT NULL,
    via TEXT NOT NULL,
    email TEXT,
    action TEXT NOT NULL,
    target_user TEXT,
    reason TEXT,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS admin_audit_at ON admin_audit (at);
CREATE INDEX IF NOT EXISTS admin_audit_target ON admin_audit (target_user);
CREATE TABLE IF NOT EXISTS account_status (
    user_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    reason TEXT,
    until TEXT,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quota_grants (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    action TEXT NOT NULL,
    extra INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    reason TEXT NOT NULL,
    granted_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS quota_grants_user ON quota_grants (user_id);
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    price_lkr INTEGER,
    price_usd REAL,
    billing_interval TEXT,
    limits TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    sort INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    status TEXT NOT NULL,
    current_period_end TEXT NOT NULL,
    gateway TEXT NOT NULL DEFAULT 'manual',
    gateway_sub_id TEXT,
    note TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    canceled_at TEXT
);
CREATE INDEX IF NOT EXISTS subscriptions_user ON subscriptions (user_id);
CREATE TABLE IF NOT EXISTS app_flags (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS announcements (
    id TEXT PRIMARY KEY,
    text_en TEXT NOT NULL,
    text_si TEXT,
    text_ta TEXT,
    level TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    ends_at TEXT,
    dismissible INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_spend (
    day TEXT NOT NULL,
    feature TEXT NOT NULL,
    model TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    unpriced_calls INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, feature, model)
);
CREATE TABLE IF NOT EXISTS daily_usage (
    user_id TEXT NOT NULL,
    day TEXT NOT NULL,
    action TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day, action)
);
CREATE TABLE IF NOT EXISTS search_prints (
    user_id TEXT NOT NULL,
    profile TEXT NOT NULL,
    core TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    searches INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, profile)
);
CREATE INDEX IF NOT EXISTS search_prints_last_seen ON search_prints (last_seen);
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    title_en TEXT NOT NULL,
    title_si TEXT,
    title_ta TEXT,
    body_en TEXT NOT NULL,
    body_si TEXT,
    body_ta TEXT,
    detail TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications (user_id, created_at DESC);
"""

JSON_COLUMNS = ("sources", "form", "report", "detail", "limits", "value", "uni_codes")             # JSON text in SQLite, jsonb in Postgres
CONVERSATION_COLUMNS = ("id, user_id, uni_code, course_code, course_name, university, summary, "
                        "summarized_through, facts_through, created_at, updated_at")


def _now(step: int = 0) -> str:
    """UTC now as ISO text; `step` microseconds later keeps rows written in one batch in order."""

    return (datetime.now(timezone.utc) + timedelta(microseconds=step)).isoformat()


def report_codes(report: dict[str, Any]) -> set[str]:
    """Every UNI code in a saved report: its bands and the three suggested orders."""

    codes: set[str] = set()
    for band in (report.get("bands") or {}).values():
        codes |= {r.get("uni_code") for r in band or [] if isinstance(r, dict)}
    for order in (report.get("rankings") or {}).values():
        if isinstance(order, dict):
            codes |= {x.get("uni_code") for x in order.get("suggestions") or [] if isinstance(x, dict)}
    return {c for c in codes if c}


def default_db_path() -> Path:
    path = Path(settings.get("memory.db", "data/memory/chat_memory.db"))
    return path if path.is_absolute() else PROJECT_ROOT / path


class MemoryStore:
    """SQLite version (one file). Methods take plain strings and return plain dicts."""

    marker = "?"

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._tx() as conn:
            conn.executescript(SQLITE_SCHEMA)

    # --- plumbing -----------------------------------------------------------------------
    @contextmanager
    def _tx(self) -> Iterator[Any]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _read(self) -> Iterator[Any]:
        """For methods that only SELECT. SQLite: the same as _tx (a local file, nothing to save). Postgres overrides
        it: no transaction around the query, so each SELECT is one round trip instead of three (begin, query,
        commit). Every method that writes keeps _tx: all its statements happen together or not at all."""

        with self._tx() as conn:
            yield conn

    def ping(self) -> None:
        with self._read() as conn:
            conn.execute("SELECT 1")

    def _sql(self, sql: str) -> str:
        return sql if self.marker == "?" else sql.replace("?", self.marker)

    def _all(self, conn: Any, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        return [self._row(r) for r in conn.execute(self._sql(sql), params).fetchall()]

    def _one(self, conn: Any, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        rows = self._all(conn, sql, params)
        return rows[0] if rows else None

    def _run(self, conn: Any, sql: str, params: tuple = ()) -> int:
        return conn.execute(self._sql(sql), params).rowcount

    @staticmethod
    def _row(row: Any) -> dict[str, Any]:
        out = {}
        for key, value in dict(row).items():
            if isinstance(value, uuid.UUID):
                value = str(value)
            elif isinstance(value, (datetime, date)):          # Postgres date/timestamptz -> text, as in SQLite
                value = value.isoformat()
            elif isinstance(value, Decimal):                   # Postgres numeric -> a number JSON can carry
                value = float(value)
            elif key in JSON_COLUMNS and isinstance(value, str):
                value = json.loads(value or "null")
            out[key] = value
        return out

    # --- conversations ------------------------------------------------------------------
    def conversation(self, user_id: str, uni_code: str) -> dict[str, Any] | None:
        with self._read() as conn:
            return self._one(conn, f"SELECT {CONVERSATION_COLUMNS} FROM chat_conversations "
                                   "WHERE user_id = ? AND uni_code = ?", (user_id, uni_code))

    def ensure_conversation(self, user_id: str, course: dict[str, Any]) -> dict[str, Any]:
        uni_code = str(course["uni_code"])
        now = _now()
        with self._tx() as conn:
            self._run(conn, "INSERT INTO chat_conversations (id, user_id, uni_code, course_code, course_name, "
                            "university, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT (user_id, uni_code) DO NOTHING",
                      (str(uuid.uuid4()), user_id, uni_code, str(course.get("course_code") or ""),
                       str(course.get("course_name") or ""), str(course.get("university") or ""), now, now))
            return self._one(conn, f"SELECT {CONVERSATION_COLUMNS} FROM chat_conversations "
                                   "WHERE user_id = ? AND uni_code = ?", (user_id, uni_code))

    def conversations(self, user_id: str) -> list[dict[str, Any]]:
        """The student's course chats, most recent first, with the message count."""

        with self._read() as conn:
            return self._all(conn, f"SELECT {', '.join('c.' + c.strip() for c in CONVERSATION_COLUMNS.split(','))}, "
                                   "(SELECT COUNT(*) FROM chat_messages m WHERE m.conversation_id = c.id) AS messages "
                                   "FROM chat_conversations c WHERE c.user_id = ? ORDER BY c.updated_at DESC",
                             (user_id,))

    def chat_page(self, user_id: str, uni_code: str, limit: int,
                  before: int | None = None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """(the conversation or None, its newest `limit` messages before seq `before`, oldest first) in one query:
        the course page reads both, and every query is a round trip to the database."""

        sql = ("SELECT c.id, c.uni_code, c.course_code, c.course_name, c.university, m.seq, m.role, m.content, "
               "m.sources, m.created_at FROM chat_conversations c LEFT JOIN chat_messages m "
               "ON m.conversation_id = c.id" + (" AND m.seq < ?" if before is not None else "") +
               " WHERE c.user_id = ? AND c.uni_code = ? ORDER BY m.seq DESC LIMIT ?")
        params = ((before,) if before is not None else ()) + (user_id, uni_code, int(limit))
        with self._read() as conn:
            rows = self._all(conn, sql, params)
        if not rows:
            return None, []
        first = rows[0]
        conversation = {k: first[k] for k in ("id", "uni_code", "course_code", "course_name", "university")}
        messages = [{k: r[k] for k in ("seq", "role", "content", "sources", "created_at")}
                    for r in rows if r["seq"] is not None]
        return conversation, list(reversed(messages))

    def delete_conversation(self, user_id: str, uni_code: str) -> bool:
        with self._tx() as conn:
            return self._run(conn, "DELETE FROM chat_conversations WHERE user_id = ? AND uni_code = ?",
                             (user_id, uni_code)) > 0

    def set_summary(self, conversation_id: str, summary: str, through: int) -> None:
        with self._tx() as conn:
            self._run(conn, "UPDATE chat_conversations SET summary = ?, summarized_through = ? WHERE id = ?",
                      (summary, through, conversation_id))

    def set_facts_through(self, conversation_id: str, through: int) -> None:
        with self._tx() as conn:
            self._run(conn, "UPDATE chat_conversations SET facts_through = ? WHERE id = ?", (through, conversation_id))

    # --- messages -----------------------------------------------------------------------
    def add_messages(self, conversation_id: str, messages: list[dict[str, Any]]) -> list[int]:
        """Append messages ({role, content, sources?}) in order; returns their seq numbers."""

        now = _now()
        with self._tx() as conn:
            # touching the conversation first locks it, so two writers cannot take the same seq
            self._run(conn, "UPDATE chat_conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
            last = self._one(conn, "SELECT COALESCE(MAX(seq), 0) AS last_seq FROM chat_messages "
                                   "WHERE conversation_id = ?", (conversation_id,))["last_seq"]
            seqs = []
            for i, message in enumerate(messages, 1):
                self._run(conn, "INSERT INTO chat_messages (id, conversation_id, seq, role, content, sources, "
                                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (str(uuid.uuid4()), conversation_id, last + i, message["role"], message["content"],
                           json.dumps(message.get("sources") or [], ensure_ascii=False), now))
                seqs.append(last + i)
            return seqs

    def messages(self, conversation_id: str, after: int = 0, limit: int | None = None,
                 before: int | None = None) -> list[dict[str, Any]]:
        """Messages with after < seq (< before), oldest first; with limit, the newest `limit` of them."""

        sql = "SELECT seq, role, content, sources, created_at FROM chat_messages WHERE conversation_id = ? AND seq > ?"
        params: tuple = (conversation_id, after)
        if before is not None:
            sql += " AND seq < ?"
            params += (before,)
        sql += " ORDER BY seq DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params += (int(limit),)
        with self._read() as conn:
            return list(reversed(self._all(conn, sql, params)))

    # --- student facts ------------------------------------------------------------------
    def facts(self, user_id: str) -> list[dict[str, Any]]:
        """The student's facts, oldest first."""

        with self._read() as conn:
            return self._all(conn, "SELECT id, fact, category, source_uni_code, created_at, updated_at "
                                   "FROM student_facts WHERE user_id = ? ORDER BY created_at, id", (user_id,))

    def change_facts(self, user_id: str, add: list[dict[str, str]] = (), update: list[dict[str, str]] = (),
                     remove: list[str] = (), keep: int | None = None) -> None:
        """Apply one set of changes; with keep, drop the oldest facts beyond that many."""

        now = _now()
        with self._tx() as conn:
            for fact_id in remove:
                self._run(conn, "DELETE FROM student_facts WHERE id = ? AND user_id = ?", (fact_id, user_id))
            for item in update:
                self._run(conn, "UPDATE student_facts SET fact = ?, category = ?, updated_at = ? "
                                "WHERE id = ? AND user_id = ?",
                          (item["fact"], item["category"], now, item["id"], user_id))
            for i, item in enumerate(add, 1):
                stamp = _now(i)
                self._run(conn, "INSERT INTO student_facts (id, user_id, fact, category, source_uni_code, "
                                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (str(uuid.uuid4()), user_id, item["fact"], item["category"],
                           str(item.get("source_uni_code") or ""), stamp, stamp))
            if keep is not None:
                rows = self._all(conn, "SELECT id FROM student_facts WHERE user_id = ? "
                                       "ORDER BY updated_at DESC, created_at DESC, id", (user_id,))
                for row in rows[keep:]:
                    self._run(conn, "DELETE FROM student_facts WHERE id = ?", (row["id"],))

    def delete_fact(self, user_id: str, fact_id: str) -> bool:
        with self._tx() as conn:
            return self._run(conn, "DELETE FROM student_facts WHERE id = ? AND user_id = ?", (fact_id, user_id)) > 0

    # --- the student's latest search ------------------------------------------------------
    def save_results(self, user_id: str, form: dict[str, Any], report: dict[str, Any], used_llm: bool) -> str:
        """Keep this search as the student's latest (replacing the one before); returns saved_at."""

        now = _now()
        with self._tx() as conn:
            self._run(conn, "INSERT INTO student_results (user_id, form, report, used_llm, saved_at) "
                            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET form = excluded.form, "
                            "report = excluded.report, used_llm = excluded.used_llm, saved_at = excluded.saved_at",
                      (user_id, json.dumps(form, ensure_ascii=False, default=str),
                       json.dumps(report, ensure_ascii=False, default=str), 1 if used_llm else 0, now))
        return now

    def results(self, user_id: str) -> dict[str, Any] | None:
        """{form, report, used_llm, saved_at} of the student's latest search, or None."""

        with self._read() as conn:
            row = self._one(conn, "SELECT form, report, used_llm, saved_at FROM student_results WHERE user_id = ?",
                            (user_id,))
        if row is not None:
            row["used_llm"] = bool(row["used_llm"])
        return row

    # --- fingerprints of the results each account searched with (account sharing, stage 1: measure only) -----
    def note_search_print(self, user_id: str, profile: str, core: str) -> None:
        """Count one more search with this profile (api/account_sharing.prints) for the account."""

        now = _now()
        with self._tx() as conn:
            self._run(conn, "INSERT INTO search_prints (user_id, profile, core, first_seen, last_seen, searches) "
                            "VALUES (?, ?, ?, ?, ?, 1) ON CONFLICT (user_id, profile) DO UPDATE SET "
                            "last_seen = excluded.last_seen, searches = search_prints.searches + 1",
                      (user_id, profile, core, now, now))

    def shared_accounts(self, since: str, min_profiles: int = 3, limit: int = 50) -> list[dict[str, Any]]:
        """Accounts that searched with at least `min_profiles` different profiles seen since `since` (ISO time):
        {user_id, profiles, cores, searches, first_seen, last_seen}, most different students (cores) first."""

        with self._read() as conn:
            return self._all(conn, "SELECT user_id, COUNT(*) AS profiles, COUNT(DISTINCT core) AS cores, "
                                   "SUM(searches) AS searches, MIN(first_seen) AS first_seen, MAX(last_seen) AS last_seen "
                                   "FROM search_prints WHERE last_seen >= ? GROUP BY user_id HAVING COUNT(*) >= ? "
                                   "ORDER BY cores DESC, profiles DESC, last_seen DESC LIMIT ?",
                             (since, int(min_profiles), int(limit)))

    def result_codes(self, user_id: str) -> set[str] | None:
        """The UNI codes in the student's latest search (report_codes), or None before the first search. Postgres
        picks them out inside the database, so the ~250 KB report doesn't travel for a handful of codes."""

        saved = self.results(user_id)
        return None if saved is None else report_codes(saved["report"])

    # --- the student's saved list of courses (their final list) ---------------------------
    def course_list(self, user_id: str) -> dict[str, Any] | None:
        """{uni_codes, version, updated_at} of the student's saved list, or None before the first save."""

        with self._read() as conn:
            return self._one(conn, "SELECT uni_codes, version, updated_at FROM student_lists WHERE user_id = ?",
                             (user_id,))

    def save_course_list(self, user_id: str, uni_codes: list[str], base_version: int) -> dict[str, Any] | None:
        """Replace the whole list. `base_version` is the version the caller last saw (0 = nothing saved yet). The
        write happens only if that is still the stored version, in one statement, so two saves that start from
        the same version can never both win: the second gets None (the caller reloads). Returns the new row."""

        now = _now()
        with self._tx() as conn:
            if base_version == 0:
                changed = self._run(conn, "INSERT INTO student_lists (user_id, uni_codes, version, updated_at) "
                                          "VALUES (?, ?, 1, ?) ON CONFLICT (user_id) DO NOTHING",
                                    (user_id, json.dumps(list(uni_codes)), now))
            else:
                changed = self._run(conn, "UPDATE student_lists SET uni_codes = ?, version = version + 1, "
                                          "updated_at = ? WHERE user_id = ? AND version = ?",
                                    (json.dumps(list(uni_codes)), now, user_id, base_version))
            if not changed:
                return None
            return self._one(conn, "SELECT uni_codes, version, updated_at FROM student_lists WHERE user_id = ?",
                             (user_id,))

    def delete_course_list(self, user_id: str) -> bool:
        with self._tx() as conn:
            return self._run(conn, "DELETE FROM student_lists WHERE user_id = ?", (user_id,)) > 0

    # --- daily usage (limits) ----------------------------------------------------------
    def usage(self, user_id: str, day: str) -> dict[str, int]:
        """{action: count} for one student on one day (YYYY-MM-DD)."""

        with self._read() as conn:
            rows = self._all(conn, "SELECT action, used FROM daily_usage WHERE user_id = ? AND day = ?", (user_id, day))
        return {r["action"]: int(r["used"]) for r in rows}

    def usage_overview(self, user_id: str, today: str, month_start: str, at: str) -> dict[str, dict[str, int]]:
        """{today: {action: used}, month: {action: used from month_start to today}, bonus: {action: extra a day from
        the grants running at `at`}} in one query (usage, usage_between and bonus together: one round trip)."""

        sql = ("SELECT 'today' AS kind, action, used AS n FROM daily_usage WHERE user_id = ? AND day = ? "
               "UNION ALL SELECT 'month' AS kind, action, SUM(used) AS n FROM daily_usage "
               "WHERE user_id = ? AND day >= ? AND day <= ? GROUP BY action "
               "UNION ALL SELECT 'bonus' AS kind, action, SUM(extra) AS n FROM quota_grants "
               "WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ? GROUP BY action")
        out: dict[str, dict[str, int]] = {"today": {}, "month": {}, "bonus": {}}
        with self._read() as conn:
            for r in self._all(conn, sql, (user_id, today, user_id, month_start, today, user_id, at)):
                out[r["kind"]][r["action"]] = int(r["n"] or 0)
        return out

    def add_usage(self, user_id: str, action: str, day: str) -> int:
        """Count one more; returns the new count for that day."""

        with self._tx() as conn:
            self._run(conn, "INSERT INTO daily_usage (user_id, day, action, used) VALUES (?, ?, ?, 1) "
                            "ON CONFLICT (user_id, day, action) DO UPDATE SET used = daily_usage.used + 1",
                      (user_id, day, action))
            return int(self._one(conn, "SELECT used FROM daily_usage WHERE user_id = ? AND day = ? AND action = ?",
                                 (user_id, day, action))["used"])

    # --- admin: audit log and account status (admin API, student API sign-in check) -----------------
    def add_audit(self, entry: dict[str, Any]) -> str:
        """Record one admin action: {admin_id, via, email, action, target_user, reason, detail}; returns its id."""

        entry_id = str(uuid.uuid4())
        with self._tx() as conn:
            self._run(conn, "INSERT INTO admin_audit (id, at, admin_id, via, email, action, target_user, reason, detail) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (entry_id, entry.get("at") or _now(), entry["admin_id"], entry["via"], entry.get("email"),
                       entry["action"], entry.get("target_user"), entry.get("reason"),
                       json.dumps(entry.get("detail") or {}, ensure_ascii=False, default=str)))
        return entry_id

    def audit(self, limit: int = 100, action: str | None = None, admin_id: str | None = None,
              target_user: str | None = None, since: str | None = None) -> list[dict[str, Any]]:
        """Admin actions, newest first, optionally filtered (action may end with '*': a prefix)."""

        where, params = [], []
        if action:
            where.append("action LIKE ?" if action.endswith("*") else "action = ?")
            params.append(action[:-1] + "%" if action.endswith("*") else action)
        for column, value in (("admin_id", admin_id), ("target_user", target_user)):
            if value:
                where.append(f"{column} = ?")
                params.append(value)
        if since:
            where.append("at >= ?")
            params.append(since)
        sql = ("SELECT id, at, admin_id, via, email, action, target_user, reason, detail FROM admin_audit"
               + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY at DESC LIMIT ?")
        with self._read() as conn:
            return self._all(conn, sql, (*params, int(limit)))

    def account_status(self, user_id: str) -> dict[str, Any] | None:
        """{status, reason, until, updated_by, updated_at} set by an admin, or None (active, never changed)."""

        with self._read() as conn:
            return self._one(conn, "SELECT status, reason, until, updated_by, updated_at FROM account_status "
                                   "WHERE user_id = ?", (user_id,))

    def set_account_status(self, user_id: str, status: str, updated_by: str, reason: str | None = None,
                           until: str | None = None) -> None:
        with self._tx() as conn:
            self._run(conn, "INSERT INTO account_status (user_id, status, reason, until, updated_by, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET status = excluded.status, "
                            "reason = excluded.reason, until = excluded.until, updated_by = excluded.updated_by, "
                            "updated_at = excluded.updated_at",
                      (user_id, status, reason, until, updated_by, _now()))

    def missing_tables(self, names: list[str]) -> list[str]:
        """Which of these tables don't exist (a Supabase migration not run yet); SQLite creates them itself."""

        with self._read() as conn:
            if self.marker == "?":
                have = {r["name"] for r in self._all(conn, "SELECT name FROM sqlite_master WHERE type = 'table'")}
                return [n for n in names if n not in have]
            missing = {r["n"] for r in self._all(conn, "SELECT n FROM unnest(?::text[]) AS n "     # one query
                                                       "WHERE to_regclass('public.' || n) IS NULL", (list(names),))}
            return [n for n in names if n in missing]

    # --- admin: a student's usage, quota grants, last activity -----------------------------------------
    def usage_since(self, user_id: str, first_day: str) -> list[dict[str, Any]]:
        """[{day, action, used}] from first_day (YYYY-MM-DD) on, newest first."""

        with self._read() as conn:
            return self._all(conn, "SELECT day, action, used FROM daily_usage WHERE user_id = ? AND day >= ? "
                                   "ORDER BY day DESC, action", (user_id, first_day))

    def reset_usage(self, user_id: str, action: str, day: str) -> int:
        """Forget one day's count of one action; returns what it was (0 if none)."""

        with self._tx() as conn:
            row = self._one(conn, "SELECT used FROM daily_usage WHERE user_id = ? AND day = ? AND action = ?",
                            (user_id, day, action))
            self._run(conn, "DELETE FROM daily_usage WHERE user_id = ? AND day = ? AND action = ?",
                      (user_id, day, action))
        return int(row["used"]) if row else 0

    def add_quota_grant(self, user_id: str, action: str, extra: int, expires_at: str, reason: str,
                        granted_by: str) -> dict[str, Any]:
        grant = {"id": str(uuid.uuid4()), "user_id": user_id, "action": action, "extra": int(extra),
                 "expires_at": expires_at, "reason": reason, "granted_by": granted_by, "created_at": _now(),
                 "revoked_at": None}
        with self._tx() as conn:
            self._run(conn, "INSERT INTO quota_grants (id, user_id, action, extra, expires_at, reason, granted_by, "
                            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      tuple(grant[k] for k in ("id", "user_id", "action", "extra", "expires_at", "reason",
                                               "granted_by", "created_at")))
        return grant

    def quota_grants(self, user_id: str, active_at: str | None = None) -> list[dict[str, Any]]:
        """A student's grants, newest first; with active_at (an ISO time) only those still running then."""

        sql = ("SELECT id, user_id, action, extra, expires_at, reason, granted_by, created_at, revoked_at "
               "FROM quota_grants WHERE user_id = ?")
        params: tuple = (user_id,)
        if active_at:
            sql += " AND revoked_at IS NULL AND expires_at > ?"
            params += (active_at,)
        with self._read() as conn:
            return self._all(conn, sql + " ORDER BY created_at DESC", params)

    def revoke_quota_grant(self, user_id: str, grant_id: str) -> bool:
        with self._tx() as conn:
            return self._run(conn, "UPDATE quota_grants SET revoked_at = ? WHERE id = ? AND user_id = ? "
                                   "AND revoked_at IS NULL", (_now(), grant_id, user_id)) > 0

    def bonus(self, user_id: str, at: str) -> dict[str, int]:
        """{action: extra calls a day} from the grants running at `at` (an ISO time)."""

        with self._read() as conn:
            rows = self._all(conn, "SELECT action, SUM(extra) AS extra FROM quota_grants WHERE user_id = ? "
                                   "AND revoked_at IS NULL AND expires_at > ? GROUP BY action", (user_id, at))
        return {r["action"]: int(r["extra"]) for r in rows}

    def last_active(self, user_ids: list[str]) -> dict[str, str]:
        """{user_id: YYYY-MM-DD} of each student's latest use: a paid call, a chat or a saved search."""

        if not user_ids:
            return {}
        marks = ", ".join("?" for _ in user_ids)
        out: dict[str, str] = {}
        sql = " UNION ALL ".join((                       # one query (one round trip), not three
            f"SELECT user_id, CAST(MAX(day) AS TEXT) AS at FROM daily_usage WHERE user_id IN ({marks}) GROUP BY user_id",
            f"SELECT user_id, CAST(MAX(updated_at) AS TEXT) AS at FROM chat_conversations WHERE user_id IN ({marks}) "
            "GROUP BY user_id",
            f"SELECT user_id, CAST(saved_at AS TEXT) AS at FROM student_results WHERE user_id IN ({marks})"))
        with self._read() as conn:
            for row in self._all(conn, sql, tuple(user_ids) * 3):
                day = str(row["at"])[:10] if row["at"] else ""
                if day and day > out.get(str(row["user_id"]), ""):
                    out[str(row["user_id"])] = day
        return out

    def usage_between(self, user_id: str, first_day: str, last_day: str) -> dict[str, int]:
        """{action: calls} from first_day to last_day (YYYY-MM-DD, both included)."""

        with self._read() as conn:
            rows = self._all(conn, "SELECT action, SUM(used) AS used FROM daily_usage WHERE user_id = ? AND day >= ? "
                                   "AND day <= ? GROUP BY action", (user_id, first_day, last_day))
        return {r["action"]: int(r["used"]) for r in rows}

    # --- plans and subscriptions --------------------------------------------------------------------------------
    PLAN_COLUMNS = ("id", "name", "description", "price_lkr", "price_usd", "billing_interval", "limits", "active", "is_default",
                    "sort", "created_at", "updated_at")
    SUB_COLUMNS = ("id", "user_id", "plan_id", "status", "current_period_end", "gateway", "gateway_sub_id", "note",
                   "created_by", "created_at", "updated_at", "canceled_at")

    @staticmethod
    def _plan(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "active": bool(row["active"]), "is_default": bool(row["is_default"])}

    def plans(self) -> list[dict[str, Any]]:
        with self._read() as conn:
            rows = self._all(conn, f"SELECT {', '.join(self.PLAN_COLUMNS)} FROM plans ORDER BY sort, id")
        return [self._plan(r) for r in rows]

    def plan(self, plan_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            row = self._one(conn, f"SELECT {', '.join(self.PLAN_COLUMNS)} FROM plans WHERE id = ?", (plan_id,))
        return self._plan(row) if row else None

    def save_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        """Create or replace one plan (all its fields); making it the default unsets the others."""

        now = _now()
        values = {**plan, "limits": json.dumps(plan["limits"]), "active": bool(plan.get("active", True)),
                  "is_default": bool(plan.get("is_default", False)), "sort": int(plan.get("sort") or 0),
                  "updated_at": now, "created_at": plan.get("created_at") or now}
        cols = self.PLAN_COLUMNS
        with self._tx() as conn:
            if values["is_default"]:
                self._run(conn, "UPDATE plans SET is_default = ? WHERE id <> ?", (False, values["id"]))
            self._run(conn, f"INSERT INTO plans ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) "
                            "ON CONFLICT (id) DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in cols
                                                                          if c not in ("id", "created_at")),
                      tuple(values.get(c) for c in cols))
        return self.plan(values["id"])

    def add_subscription(self, sub: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        values = {"id": str(uuid.uuid4()), "gateway": "manual", "gateway_sub_id": None, "note": None,
                  "canceled_at": None, **sub, "created_at": now, "updated_at": now}
        cols = self.SUB_COLUMNS
        with self._tx() as conn:
            self._run(conn, f"INSERT INTO subscriptions ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                      tuple(values.get(c) for c in cols))
        return self.subscription(values["id"])

    def subscription(self, sub_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            return self._one(conn, f"SELECT {', '.join(self.SUB_COLUMNS)} FROM subscriptions WHERE id = ?", (sub_id,))

    def subscriptions(self, user_id: str) -> list[dict[str, Any]]:
        """A student's subscriptions, newest first."""

        with self._read() as conn:
            return self._all(conn, f"SELECT {', '.join(self.SUB_COLUMNS)} FROM subscriptions WHERE user_id = ? "
                                   "ORDER BY created_at DESC", (user_id,))

    def update_subscription(self, sub_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        fields = {k: v for k, v in fields.items() if k in ("status", "current_period_end", "note", "canceled_at",
                                                           "plan_id", "gateway_sub_id")}
        with self._tx() as conn:
            self._run(conn, "UPDATE subscriptions SET " + ", ".join(f"{k} = ?" for k in fields) + ", updated_at = ? "
                            "WHERE id = ?", (*fields.values(), _now(), sub_id))
        return self.subscription(sub_id)

    LIVE_SQL = ("((status IN ('active', 'trialing') AND current_period_end > ?) OR "
                "(status = 'past_due' AND current_period_end > ?))")

    def current_subscription(self, user_id: str, now: str, grace_start: str) -> dict[str, Any] | None:
        """The subscription that counts now: active or trialing until its period end, or past due within the grace
        period (grace_start = now minus the grace days). The latest-ending one if several."""

        with self._read() as conn:
            return self._one(conn, f"SELECT {', '.join(self.SUB_COLUMNS)} FROM subscriptions WHERE user_id = ? AND "
                                   f"{self.LIVE_SQL} ORDER BY current_period_end DESC LIMIT 1",
                             (user_id, now, grace_start))

    def current_plans(self, user_ids: list[str], now: str, grace_start: str) -> dict[str, str]:
        """{user_id: plan_id} of the students with a subscription that counts now (the rest are on the default)."""

        if not user_ids:
            return {}
        marks = ", ".join("?" for _ in user_ids)
        with self._read() as conn:
            rows = self._all(conn, f"SELECT user_id, plan_id, current_period_end FROM subscriptions WHERE user_id IN "
                                   f"({marks}) AND {self.LIVE_SQL} ORDER BY current_period_end",
                             (*user_ids, now, grace_start))
        return {str(r["user_id"]): r["plan_id"] for r in rows}          # the latest-ending wins

    def live_subscriptions(self, now: str, grace_start: str) -> list[dict[str, Any]]:
        """Every subscription that counts now (for the billing summary)."""

        with self._read() as conn:
            return self._all(conn, f"SELECT {', '.join(self.SUB_COLUMNS)} FROM subscriptions WHERE {self.LIVE_SQL} "
                                   "ORDER BY current_period_end", (now, grace_start))

    def ended_subscriptions(self, since: str, now: str) -> list[dict[str, Any]]:
        """Subscriptions whose period ended (or that were canceled) between since and now."""

        with self._read() as conn:
            return self._all(conn, f"SELECT {', '.join(self.SUB_COLUMNS)} FROM subscriptions WHERE "
                                   "(current_period_end > ? AND current_period_end <= ?) OR "
                                   "(canceled_at > ? AND canceled_at <= ?) ORDER BY current_period_end DESC",
                             (since, now, since, now))

    # --- site switches, announcements, AI spend ------------------------------------------------------------------
    def flags(self) -> dict[str, Any]:
        """{key: value} of every site switch."""

        with self._read() as conn:
            return {r["key"]: r["value"] for r in self._all(conn, "SELECT key, value FROM app_flags")}

    def flag_rows(self) -> list[dict[str, Any]]:
        with self._read() as conn:
            return self._all(conn, "SELECT key, value, updated_by, updated_at FROM app_flags ORDER BY key")

    def set_flag(self, key: str, value: Any, updated_by: str) -> None:
        with self._tx() as conn:
            self._run(conn, "INSERT INTO app_flags (key, value, updated_by, updated_at) VALUES (?, ?, ?, ?) "
                            "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by, "
                            "updated_at = excluded.updated_at",
                      (key, json.dumps(value, ensure_ascii=False, default=str), updated_by, _now()))

    ANNOUNCEMENT_COLUMNS = ("id", "text_en", "text_si", "text_ta", "level", "starts_at", "ends_at", "dismissible",
                            "created_by", "created_at", "updated_at")

    def announcements(self, live_at: str | None = None) -> list[dict[str, Any]]:
        """Every announcement newest first; with live_at (an ISO time) only those showing then."""

        sql = f"SELECT {', '.join(self.ANNOUNCEMENT_COLUMNS)} FROM announcements"
        params: tuple = ()
        if live_at:
            sql += " WHERE starts_at <= ? AND (ends_at IS NULL OR ends_at > ?)"
            params = (live_at, live_at)
        with self._read() as conn:
            rows = self._all(conn, sql + " ORDER BY starts_at DESC", params)
        return [{**r, "dismissible": bool(r["dismissible"])} for r in rows]

    def save_announcement(self, item: dict[str, Any]) -> dict[str, Any]:
        """Create (no id) or replace one announcement; returns it."""

        now = _now()
        values = {"text_si": None, "text_ta": None, "ends_at": None, "dismissible": True, **item,
                  "id": item.get("id") or str(uuid.uuid4()), "created_at": item.get("created_at") or now,
                  "updated_at": now}
        values["dismissible"] = bool(values["dismissible"])
        cols = self.ANNOUNCEMENT_COLUMNS
        with self._tx() as conn:
            self._run(conn, f"INSERT INTO announcements ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) "
                            "ON CONFLICT (id) DO UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in cols
                                                                          if c not in ("id", "created_at", "created_by")),
                      tuple(values[c] for c in cols))
            row = self._one(conn, f"SELECT {', '.join(cols)} FROM announcements WHERE id = ?", (values["id"],))
        return {**row, "dismissible": bool(row["dismissible"])}

    def recent_announcements(self, now: str, since: str, limit: int = 50) -> list[dict[str, Any]]:
        """Those showing at `now` and those that ended after `since`, newest first. One stopped before it started was
        never shown, so it is left out."""

        with self._read() as conn:
            rows = self._all(conn, f"SELECT {', '.join(self.ANNOUNCEMENT_COLUMNS)} FROM announcements WHERE starts_at <= ? "
                                   "AND (ends_at IS NULL OR (ends_at > ? AND ends_at > starts_at)) "
                                   "ORDER BY starts_at DESC LIMIT ?", (now, since, int(limit)))
        return [{**r, "dismissible": bool(r["dismissible"])} for r in rows]

    # --- notifications: messages to one student --------------------------------------------------------------------
    NOTIFICATION_COLUMNS = ("id", "user_id", "kind", "level", "title_en", "title_si", "title_ta", "body_en", "body_si",
                            "body_ta", "detail", "created_by", "created_at", "read_at")

    def add_notification(self, item: dict[str, Any]) -> dict[str, Any]:
        """{user_id, kind, title_en, body_en, created_by} and optionally level, the si / ta texts and detail."""

        cols = self.NOTIFICATION_COLUMNS
        values = {**dict.fromkeys(cols), "level": "info", **item, "id": str(uuid.uuid4()), "created_at": _now(),
                  "read_at": None}
        detail = values["detail"]
        stored = {**values, "detail": None if detail is None else json.dumps(detail, ensure_ascii=False)}
        with self._tx() as conn:
            self._run(conn, f"INSERT INTO notifications ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                      tuple(stored[c] for c in cols))
        return {c: values[c] for c in cols}

    def notifications(self, user_id: str, limit: int = 50) -> tuple[list[dict[str, Any]], int]:
        """(the student's newest `limit`, how many are unread in all): one query."""

        with self._read() as conn:
            rows = self._all(conn, f"SELECT {', '.join(self.NOTIFICATION_COLUMNS)}, (SELECT COUNT(*) FROM notifications u "
                                   "WHERE u.user_id = ? AND u.read_at IS NULL) AS unread FROM notifications "
                                   "WHERE user_id = ? ORDER BY created_at DESC, id LIMIT ?",
                             (user_id, user_id, int(limit)))
        return [{k: v for k, v in r.items() if k != "unread"} for r in rows], int(rows[0]["unread"]) if rows else 0

    def read_notifications(self, user_id: str, notification_id: str | None = None) -> int | None:
        """Mark one (or, without an id, all) of the student's notifications read; returns how many are still unread,
        or None when they have no such notification. One already read keeps its first read_at."""

        with self._tx() as conn:
            if notification_id is not None:
                if not self._one(conn, "SELECT id FROM notifications WHERE id = ? AND user_id = ?",
                                 (notification_id, user_id)):
                    return None
                self._run(conn, "UPDATE notifications SET read_at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL",
                          (_now(), notification_id, user_id))
            else:
                self._run(conn, "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL",
                          (_now(), user_id))
            return int(self._one(conn, "SELECT COUNT(*) AS n FROM notifications WHERE user_id = ? AND read_at IS NULL",
                                 (user_id,))["n"])

    def add_spend(self, day: str, feature: str, model: str, input_tokens: int, output_tokens: int,
                  cost_usd: float | None) -> None:
        """Count one AI call (cost None: the model has no price, so only its tokens count)."""

        with self._tx() as conn:
            self._run(conn, "INSERT INTO llm_spend (day, feature, model, calls, input_tokens, output_tokens, cost_usd, "
                            "unpriced_calls) VALUES (?, ?, ?, 1, ?, ?, ?, ?) ON CONFLICT (day, feature, model) DO UPDATE "
                            "SET calls = llm_spend.calls + 1, input_tokens = llm_spend.input_tokens + excluded.input_tokens, "
                            "output_tokens = llm_spend.output_tokens + excluded.output_tokens, "
                            "cost_usd = llm_spend.cost_usd + excluded.cost_usd, "
                            "unpriced_calls = llm_spend.unpriced_calls + excluded.unpriced_calls",
                      (day, feature, model, int(input_tokens or 0), int(output_tokens or 0), float(cost_usd or 0),
                       0 if cost_usd is not None else 1))

    def spend(self, first_day: str, last_day: str) -> list[dict[str, Any]]:
        """[{day, feature, model, calls, input_tokens, output_tokens, cost_usd, unpriced_calls}], newest first."""

        with self._read() as conn:
            return self._all(conn, "SELECT day, feature, model, calls, input_tokens, output_tokens, cost_usd, "
                                   "unpriced_calls FROM llm_spend WHERE day >= ? AND day <= ? ORDER BY day DESC, "
                                   "feature, model", (first_day, last_day))

    def spend_total(self, first_day: str, last_day: str) -> float:
        with self._read() as conn:
            row = self._one(conn, "SELECT COALESCE(SUM(cost_usd), 0) AS usd FROM llm_spend WHERE day >= ? AND day <= ?",
                            (first_day, last_day))
        return float(row["usd"] or 0)

    # --- admin: Supabase's own user table (auth.users): Postgres only ----------------------------------------
    def auth_users(self, q: str | None = None, role: str | None = None, status: str | None = None,
                   limit: int = 50, offset: int = 0, **plan_filter: Any) -> tuple[list[dict[str, Any]], int]:
        raise NotImplementedError("The user directory needs Supabase Postgres (SUPABASE_DB_URL)")

    def auth_user(self, user_id: str) -> dict[str, Any] | None:
        raise NotImplementedError("The user directory needs Supabase Postgres (SUPABASE_DB_URL)")

    def count_admins(self) -> int:
        raise NotImplementedError("The user directory needs Supabase Postgres (SUPABASE_DB_URL)")

    def delete_sessions(self, user_id: str) -> int:
        raise NotImplementedError("Signing a user out needs Supabase Postgres (SUPABASE_DB_URL)")

    def delete_account(self, user_id: str) -> str:
        raise NotImplementedError("Deleting an account needs Supabase Postgres (SUPABASE_DB_URL)")

    @property
    def kind(self) -> str:
        return "sqlite" if self.marker == "?" else "postgres"

    def delete_user(self, user_id: str) -> None:
        """Everything this store keeps about one student (account deletion)."""

        with self._tx() as conn:
            self._run(conn, "DELETE FROM chat_conversations WHERE user_id = ?", (user_id,))   # messages cascade
            self._run(conn, "DELETE FROM student_facts WHERE user_id = ?", (user_id,))
            self._run(conn, "DELETE FROM daily_usage WHERE user_id = ?", (user_id,))
            self._run(conn, "DELETE FROM student_results WHERE user_id = ?", (user_id,))
        try:                     # its own step: a Supabase project without the admin migration still deletes the rest
            with self._tx() as conn:
                self._run(conn, "DELETE FROM account_status WHERE user_id = ?", (user_id,))
                self._run(conn, "DELETE FROM quota_grants WHERE user_id = ?", (user_id,))
                self._run(conn, "DELETE FROM subscriptions WHERE user_id = ?", (user_id,))
                self._run(conn, "DELETE FROM student_lists WHERE user_id = ?", (user_id,))
        except Exception:        # pragma: no cover - table missing; the auth.users cascade covers it once it exists
            pass
        for table in ("search_prints", "notifications"):        # own steps too: their migrations may not be run yet
            try:
                with self._tx() as conn:
                    self._run(conn, f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
            except Exception:    # pragma: no cover - table missing; the auth.users cascade covers it once it exists
                pass

    def close(self) -> None:
        pass


class PostgresMemoryStore(MemoryStore):
    """Supabase Postgres. The tables come from supabase/migrations/ (not created here). Connects as the
    server (SUPABASE_DB_URL), so Row Level Security does not apply; the API checks who may see what."""

    marker = "%s"
    MAX_LIFETIME = 1800.0                                                    # seconds before a connection is replaced
    KEEPALIVES = {"keepalives": 1, "keepalives_idle": 30, "keepalives_interval": 10, "keepalives_count": 3}
    PLANS_TTL = 60.0      # seconds the plan list is kept (read on most requests, changed only by an admin)

    def __init__(self, url: str, min_size: int = 1, max_size: int = 10) -> None:
        self._plans_cache: tuple[float, list[dict[str, Any]]] | None = None
        try:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
        except ImportError as exc:                      # pragma: no cover - dependency is in pyproject
            raise RuntimeError("SUPABASE_DB_URL is set but psycopg is not installed (uv sync)") from exc
        # prepare_threshold=None: the Supabase pooler (transaction mode) does not keep prepared statements.
        # autocommit: a lone SELECT (_read) is one round trip; writes open their transaction explicitly (_tx).
        # TCP keep-alives: a router or the pooler silently drops a connection that sits idle; the keep-alive packets
        # stop that. max_lifetime: every connection is replaced after 30 minutes (psycopg_pool's default is an hour).
        self.pool = ConnectionPool(url, min_size=min_size, max_size=max_size, open=True, max_lifetime=self.MAX_LIFETIME,
                                   kwargs={"row_factory": dict_row, "prepare_threshold": None, "autocommit": True,
                                           **self.KEEPALIVES})

    RESULT_CODES_SQL = (
        "SELECT EXISTS (SELECT 1 FROM student_results WHERE user_id = ?) AS found, ARRAY("
        "SELECT DISTINCT code FROM ("
        " SELECT r->>'uni_code' AS code FROM student_results s"
        "  CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(s.report->'bands') = 'object'"
        "   THEN s.report->'bands' ELSE '{}'::jsonb END) b"
        "  CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(b.value) = 'array'"
        "   THEN b.value ELSE '[]'::jsonb END) r WHERE s.user_id = ?"
        " UNION"
        " SELECT x->>'uni_code' FROM student_results s"
        "  CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(s.report->'rankings') = 'object'"
        "   THEN s.report->'rankings' ELSE '{}'::jsonb END) o"
        "  CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(o.value->'suggestions') = 'array'"
        "   THEN o.value->'suggestions' ELSE '[]'::jsonb END) x WHERE s.user_id = ?"
        ") t WHERE code IS NOT NULL AND code <> '') AS codes")

    def result_codes(self, user_id: str) -> set[str] | None:
        with self._read() as conn:
            row = self._one(conn, self.RESULT_CODES_SQL, (user_id, user_id, user_id))
        return set(row["codes"] or []) if row and row["found"] else None

    def ping(self) -> None:
        """One trivial query: opens the first connection now instead of at the first student's question."""

        with self._read() as conn:
            conn.execute("SELECT 1")

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        """A transaction: commits on success, rolls back every statement in it on error."""

        with self.pool.connection() as conn, conn.transaction():
            yield conn

    @contextmanager
    def _read(self) -> Iterator[Any]:
        """No transaction (autocommit): for methods that only SELECT."""

        with self.pool.connection() as conn:
            yield conn

    # --- the plan list, kept PLANS_TTL seconds: saving a plan here clears it at once; another process (the student
    # API when the admin API saves) sees the change within PLANS_TTL seconds -----------------------------------
    def plans(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        cached = self._plans_cache
        if cached is None or cached[0] <= now:
            cached = (now + self.PLANS_TTL, super().plans())
            self._plans_cache = cached
        return copy.deepcopy(cached[1])                 # callers may change what they get; the cache stays as read

    def plan(self, plan_id: str) -> dict[str, Any] | None:
        return next((p for p in self.plans() if p["id"] == plan_id), None)

    def save_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        self._plans_cache = None                        # the plan returned after saving is read fresh
        try:
            return super().save_plan(plan)
        finally:
            self._plans_cache = None

    def close(self) -> None:
        self.pool.close()

    # --- Supabase's own user table, read with the server connection (never from a browser) -----------------
    ADMIN_SQL = ("(COALESCE(u.raw_app_meta_data->>'role', '') = 'admin' OR "    # never NULL: NOT (...) must work
                 "COALESCE(u.raw_app_meta_data->'roles', '[]'::jsonb) @> '[\"admin\"]'::jsonb)")
    SUSPENDED_SQL = "COALESCE(s.status = 'suspended' AND (s.until IS NULL OR s.until > now()), false)"
    USER_COLUMNS = ("u.id, u.email, u.raw_user_meta_data AS user_meta, u.raw_app_meta_data AS app_meta, u.created_at, "
                    "u.last_sign_in_at, u.banned_until, s.status, s.until AS suspended_until, s.reason AS status_reason")
    USER_FROM = "FROM auth.users u LEFT JOIN public.account_status s ON s.user_id = u.id"

    def auth_users(self, q: str | None = None, role: str | None = None, status: str | None = None,
                   limit: int = 50, offset: int = 0, plan: str | None = None, default_plan: str | None = None,
                   now: str | None = None, grace_start: str | None = None) -> tuple[list[dict[str, Any]], int]:
        """Users newest first, with search (email or name) and filters; and how many match in all. `plan` keeps
        those on that plan now (the default plan: those without a subscription that counts)."""

        where, params = [], []
        if q:
            where.append("(u.email ILIKE ? OR u.raw_user_meta_data->>'full_name' ILIKE ? "
                         "OR u.raw_user_meta_data->>'name' ILIKE ?)")
            params += [f"%{q}%"] * 3
        if role == "admin":
            where.append(self.ADMIN_SQL)
        elif role == "student":
            where.append(f"NOT {self.ADMIN_SQL}")
        if status == "suspended":
            where.append(self.SUSPENDED_SQL)
        elif status == "active":
            where.append(f"NOT {self.SUSPENDED_SQL}")
        if plan:
            live = ("SELECT 1 FROM public.subscriptions sub WHERE sub.user_id = u.id AND "
                    + self.LIVE_SQL.replace("status", "sub.status").replace("current_period_end",
                                                                             "sub.current_period_end"))
            if plan == default_plan:
                where.append(f"NOT EXISTS ({live})")
                params += [now, grace_start]
            else:
                where.append(f"EXISTS ({live} AND sub.plan_id = ?)")
                params += [now, grace_start, plan]
        rest = self.USER_FROM + (" WHERE " + " AND ".join(where) if where else "")
        with self._read() as conn:
            # the page and the number of matches in one query; a page past the end has no rows to carry it
            rows = self._all(conn, f"SELECT {self.USER_COLUMNS}, count(*) OVER () AS total_matches {rest} "
                                   "ORDER BY u.created_at DESC LIMIT ? OFFSET ?", (*params, int(limit), int(offset)))
            if rows:
                total = rows[0]["total_matches"]
            elif offset:
                total = self._one(conn, f"SELECT count(*) AS n {rest}", tuple(params))["n"]
            else:
                total = 0
        for row in rows:
            row.pop("total_matches", None)
        return rows, int(total)

    def auth_user(self, user_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            return self._one(conn, f"SELECT {self.USER_COLUMNS} {self.USER_FROM} WHERE u.id = ?", (user_id,))

    def count_admins(self) -> int:
        with self._read() as conn:
            return int(self._one(conn, f"SELECT count(*) AS n FROM auth.users u WHERE {self.ADMIN_SQL}")["n"])

    def delete_sessions(self, user_id: str) -> int:
        """Revoke every session (refresh tokens go with them): the user must sign in again once their current
        access token runs out (at most an hour; a suspension stops them at once)."""

        with self._tx() as conn:
            return self._run(conn, "DELETE FROM auth.sessions WHERE user_id = ?", (user_id,))

    def delete_account(self, user_id: str) -> str:
        """Delete the Supabase account itself, for good. Every table with student data points at auth.users with ON
        DELETE CASCADE (as do Supabase's sessions and identities), so one statement removes everything or nothing,
        and a save still under way fails afterwards instead of writing data back. "deleted", "missing" (no such
        account any more), or "admin" / "suspended": those are refused and nothing changes."""

        with self._tx() as conn:
            row = self._one(conn, f"SELECT {self.ADMIN_SQL} AS admin, {self.SUSPENDED_SQL} AS suspended "
                                  f"{self.USER_FROM} WHERE u.id = ? FOR UPDATE OF u", (user_id,))
            if row is None:
                return "missing"
            if row["admin"] or row["suspended"]:
                return "admin" if row["admin"] else "suspended"
            self._run(conn, "DELETE FROM auth.users WHERE id = ?", (user_id,))
            return "deleted"


def open_store() -> MemoryStore:
    """Supabase Postgres when SUPABASE_DB_URL is set, otherwise the SQLite file (memory.db in settings)."""

    url = os.getenv("SUPABASE_DB_URL")
    # pool: one connection per API thread that may query at once (the account and chat lanes, api/app.py)
    return PostgresMemoryStore(url, max_size=int(settings.get("memory.pool_size", 20))) if url else MemoryStore()
