"""The database layer's round trips (memory/store.py): reads run without a transaction (one round trip each on
Postgres), every write keeps its all-or-nothing transaction, and the plan list is cached for a minute.

A fake Postgres connection records what is sent: nothing here touches Supabase. The SQL itself runs against a real
Postgres in test_chat_memory.PostgresStoreTests when CAMPUSYAMU_TEST_PG_URL is set."""

from __future__ import annotations

import ast
import contextlib
import inspect
import re
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from campusyamu.memory import store as store_module
from campusyamu.memory.store import MemoryStore, PostgresMemoryStore

WRITE_SQL = re.compile(r"\b(INSERT|UPDATE|DELETE|UPSERT|CREATE|DROP|ALTER|TRUNCATE)\b", re.I)
PLAN = {"id": "free", "name": "Free", "description": None, "price_lkr": None, "price_usd": None,
        "billing_interval": None, "limits": {"chat": {"day": 20, "month": None}}, "active": True, "is_default": True,
        "sort": 0}


class FakeCursor:
    def __init__(self, rows: list[dict], rowcount: int = 1) -> None:
        self.rows, self.rowcount = rows, rowcount

    def fetchall(self) -> list[dict]:
        return self.rows


class FakeConnection:
    """Records each statement with whether it ran inside a transaction; `answer(sql)` gives the rows."""

    def __init__(self, log: list, answer, fail_on: str | None = None) -> None:
        self.log, self.answer, self.fail_on = log, answer, fail_on
        self.in_tx = False

    @contextlib.contextmanager
    def transaction(self):
        self.in_tx = True
        self.log.append(("BEGIN", True))
        try:
            yield
        except BaseException:
            self.log.append(("ROLLBACK", True))
            raise
        else:
            self.log.append(("COMMIT", True))
        finally:
            self.in_tx = False

    def execute(self, sql: str, params=()):
        self.log.append((sql, self.in_tx))
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("database refused")
        return FakeCursor(self.answer(sql))


class FakePool:
    def __init__(self, answer=lambda sql: [], fail_on: str | None = None) -> None:
        self.log: list[tuple[str, bool]] = []
        self.answer, self.fail_on = answer, fail_on

    @contextlib.contextmanager
    def connection(self):
        yield FakeConnection(self.log, self.answer, self.fail_on)

    def statements(self) -> list[tuple[str, bool]]:
        return [(sql, tx) for sql, tx in self.log if sql not in ("BEGIN", "COMMIT", "ROLLBACK")]


def fake_store(answer=lambda sql: [], fail_on: str | None = None) -> PostgresMemoryStore:
    store = PostgresMemoryStore.__new__(PostgresMemoryStore)
    store._plans_cache = None
    store.pool = FakePool(answer, fail_on)
    return store


def plan_rows(sql: str) -> list[dict]:
    return [dict(PLAN, limits='{"chat": {"day": 20, "month": null}}', created_at="t", updated_at="t")] \
        if "FROM plans" in sql else []


class ReadsAndWritesTests(unittest.TestCase):
    def test_saved_results_bind_student_and_form_values_separately(self) -> None:
        store = fake_store()
        student, interest = "sample-student", "Children's literature"
        with mock.patch.object(FakeConnection, "execute", autospec=True,
                               side_effect=FakeConnection.execute) as execute:
            store.save_results(student, {"preferences": interest}, {}, False)
            store.results(student)

        self.assertEqual(execute.call_count, 2)
        for call in execute.call_args_list:
            _, sql, params = call.args
            self.assertNotIn(student, sql)
            self.assertNotIn(interest, sql)
            self.assertEqual(sql.count("%s"), len(params))
            self.assertEqual(params[0], student)
        self.assertIn(interest, execute.call_args_list[0].args[2][1])

    def test_read_methods_only_select(self) -> None:
        """Guard for later changes: a method using _read() must never write (it would lose all-or-nothing)."""

        tree = ast.parse(Path(inspect.getsourcefile(store_module)).read_text())
        readers = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and "self._read()" in ast.unparse(node) and node.name != "_read":
                readers.append(node.name)
                self.assertNotRegex(ast.unparse(node), WRITE_SQL, f"{node.name} uses _read() but writes")
        self.assertGreaterEqual(len(readers), 30)

    def test_the_pool_is_autocommit(self) -> None:
        with mock.patch("psycopg_pool.ConnectionPool") as pool:
            PostgresMemoryStore("postgresql://nowhere/db")
        self.assertIs(pool.call_args.kwargs["kwargs"]["autocommit"], True)

    def test_reads_run_without_a_transaction(self) -> None:
        store = fake_store(answer=lambda sql: [{"usd": 0.5}] if "SUM(cost_usd)" in sql else [])
        store.messages("c1")
        store.usage("u", "2026-12-02")
        store.flags()
        store.spend_total("2026-12-01", "2026-12-02")
        self.assertEqual(len(store.pool.statements()), 4)
        self.assertNotIn("BEGIN", [sql for sql, _ in store.pool.log])
        self.assertTrue(all(not tx for _, tx in store.pool.statements()))

    def test_every_write_runs_inside_one_transaction(self) -> None:
        store = fake_store(answer=lambda sql: [{"last_seq": 0, "used": 1}] if "SELECT" in sql else [])
        writes = [
            lambda: store.add_messages("c1", [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]),
            lambda: store.change_facts("u", add=[{"fact": "f", "category": "c"}], remove=["x"]),
            lambda: store.add_usage("u", "chat", "2026-12-02"),
            lambda: store.set_flag("maintenance", True, "admin"),
            lambda: store.delete_user("u"),
        ]
        for write in writes:
            store.pool.log.clear()
            write()
            log = store.pool.log
            self.assertEqual(log[0][0], "BEGIN")
            self.assertEqual(log[-1][0], "COMMIT")
            self.assertTrue(all(tx for _, tx in store.pool.statements()), log)

    def test_a_write_that_fails_halfway_is_rolled_back(self) -> None:
        store = fake_store(answer=lambda sql: [{"last_seq": 0}] if "SELECT" in sql else [],
                           fail_on="INSERT INTO chat_messages")
        with self.assertRaises(RuntimeError):
            store.add_messages("c1", [{"role": "user", "content": "q"}])
        steps = [sql for sql, _ in store.pool.log]
        self.assertEqual(steps[-1], "ROLLBACK")
        self.assertNotIn("COMMIT", steps)
        self.assertTrue(steps[1].startswith("UPDATE chat_conversations"))      # the first step ran, then was undone


class SQLiteRollbackTests(unittest.TestCase):
    """The same promise on a real database: a change of several steps that fails leaves nothing behind."""

    def test_change_facts_fails_on_its_last_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            store.change_facts("u", add=[{"fact": "lives in Kandy", "category": "location"}])
            fact_id = store.facts("u")[0]["id"]
            with self.assertRaises(KeyError):     # the remove runs, then the update without "fact" fails
                store.change_facts("u", remove=[fact_id], update=[{"id": "x", "category": "c"}])
            self.assertEqual([f["fact"] for f in store.facts("u")], ["lives in Kandy"])


class FewerQueriesTests(unittest.TestCase):
    def test_missing_tables_is_one_query(self) -> None:
        store = fake_store(answer=lambda sql: [{"n": "plans"}] if "unnest" in sql else [])
        self.assertEqual(store.missing_tables(["admin_audit", "plans", "llm_spend"]), ["plans"])
        statements = store.pool.statements()
        self.assertEqual(len(statements), 1)
        self.assertIn("%s::text[]", statements[0][0])

    def test_user_list_and_its_total_in_one_query(self) -> None:
        rows = [{"id": "a", "email": "a@x.lk", "total_matches": 41}, {"id": "b", "email": "b@x.lk", "total_matches": 41}]
        store = fake_store(answer=lambda sql: rows if "OVER ()" in sql else [{"n": 0}])
        users, total = store.auth_users(limit=2)
        self.assertEqual((total, len(store.pool.statements())), (41, 1))
        self.assertNotIn("total_matches", users[0])
        empty = fake_store()
        self.assertEqual(empty.auth_users(limit=2), ([], 0))
        self.assertEqual(len(empty.pool.statements()), 1)
        past_end = fake_store(answer=lambda sql: [] if "OVER ()" in sql else [{"n": 41}])
        self.assertEqual(past_end.auth_users(limit=2, offset=60), ([], 41))           # counted separately

    def test_last_active_is_one_query_and_takes_the_latest(self) -> None:
        answer = [{"user_id": "u", "at": "2026-11-30"}, {"user_id": "u", "at": "2026-12-02 08:00:00+00"},
                  {"user_id": "v", "at": "2026-12-01T10:00:00"}]
        store = fake_store(answer=lambda sql: answer)
        self.assertEqual(store.last_active(["u", "v"]), {"u": "2026-12-02", "v": "2026-12-01"})
        self.assertEqual(len(store.pool.statements()), 1)

    def test_last_active_on_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            store.add_usage("u", "chat", "2026-11-30")
            store.save_results("v", {}, {}, False)
            active = store.last_active(["u", "v", "w"])
        self.assertEqual(active["u"], "2026-11-30")
        self.assertRegex(active["v"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertNotIn("w", active)


class PlanCacheTests(unittest.TestCase):
    def plan_reads(self, store: PostgresMemoryStore) -> int:
        return sum(1 for sql, _ in store.pool.log if "FROM plans" in sql)

    def test_read_once_a_minute(self) -> None:
        store = fake_store(plan_rows)
        with mock.patch.object(store_module.time, "monotonic", return_value=1000.0):
            self.assertEqual(store.plans()[0]["id"], "free")
            self.assertEqual(store.plan("free")["name"], "Free")
            self.assertIsNone(store.plan("pro"))
        self.assertEqual(self.plan_reads(store), 1)
        with mock.patch.object(store_module.time, "monotonic", return_value=1061.0):    # a minute later
            store.plans()
        self.assertEqual(self.plan_reads(store), 2)

    def test_callers_cannot_change_the_cache(self) -> None:
        store = fake_store(plan_rows)
        store.plans()[0]["limits"]["chat"]["day"] = 999
        self.assertEqual(store.plans()[0]["limits"]["chat"]["day"], 20)

    def test_saving_a_plan_clears_it(self) -> None:
        store = fake_store(plan_rows)
        store.plans()
        store.save_plan({**PLAN, "name": "Free (new)"})
        before = self.plan_reads(store)
        store.plans()
        self.assertEqual(self.plan_reads(store), before + 1)          # read fresh, not the old list

    def test_sqlite_is_not_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            store.save_plan(dict(PLAN))
            other = MemoryStore(Path(tmp) / "memory.db")
            other.plans()
            store.save_plan({**PLAN, "name": "Changed"})
            self.assertEqual(other.plans()[0]["name"], "Changed")


if __name__ == "__main__":
    unittest.main()
