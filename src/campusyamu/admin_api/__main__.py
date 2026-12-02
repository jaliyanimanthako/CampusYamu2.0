"""Run the admin API:  uv run python -m campusyamu.admin_api [--port 8790] [--env-file .env]   (make admin-api)

Without admin sign-in (ADMIN_TOKEN or SUPABASE_URL, see auth.py) it listens only on this machine (127.0.0.1); any
other --host is refused. With sign-in it may listen elsewhere, but keep it off the public internet (private network,
VPN or SSH tunnel): it is the admin's tool, not a public service.

It loads .env, then .env.admin (secrets only the admin API may have: SUPABASE_SECRET_KEY), and opens the same
database as the student API (Supabase Postgres with SUPABASE_DB_URL, else data/memory/chat_memory.db) for the
audit log and, later, users and plans. With CAMPUSYAMU_ENV=production it also refuses to start without admin
sign-in or without SUPABASE_DB_URL.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from campusyamu.core import settings

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CampusYamu admin API server (FastAPI + Uvicorn).")
    parser.add_argument("--host", default=settings.get("admin_api.host", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=settings.get("admin_api.port", 8790))
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args(argv)
    from campusyamu.knowledge_graph.handbook_prose import _load_env

    try:
        _load_env(args.env_file)      # sign-in settings, Langfuse keys (read here, never sent to a page)
        admin_env = (args.env_file.parent if args.env_file else Path.cwd()) / ".env.admin"
        if admin_env.is_file():
            _load_env(admin_env)      # SUPABASE_SECRET_KEY: the admin API's only
    except Exception as exc:
        print(f"warning: could not load env file: {exc}", file=sys.stderr)

    from .auth import AdminAuth

    auth = AdminAuth()
    for problem in auth.problems():
        print(f"refused: {problem}", file=sys.stderr)
        return 2
    if args.host not in LOOPBACK and not auth.configured:
        print(f"refused: --host {args.host}. Admin sign-in is not set up (ADMIN_TOKEN or SUPABASE_URL in .env), so "
              "the admin API listens only on this machine (127.0.0.1).", file=sys.stderr)
        return 2

    import os

    if settings.production():
        if not auth.configured:
            print("refused: CAMPUSYAMU_ENV=production needs admin sign-in (SUPABASE_URL or ADMIN_TOKEN)",
                  file=sys.stderr)
            return 2
        if not os.getenv("SUPABASE_DB_URL"):
            print("refused: CAMPUSYAMU_ENV=production needs SUPABASE_DB_URL (the database the student API uses)",
                  file=sys.stderr)
            return 2

    import uvicorn

    from campusyamu.memory.store import open_store

    from .app import create_app
    from .supabase_admin import SupabaseAdmin

    store = open_store()
    user_admin = SupabaseAdmin()

    where = "this machine only" if args.host in LOOPBACK else "keep it off the public internet"
    print(f"CampusYamu admin API docs on http://{args.host}:{args.port}/docs  ({where})")
    print(f"Admin sign-in: {auth.mode}" + ("  (no sign-in: requests from this machine only)" if not auth.configured else ""))
    print(f"Database: {store.kind}" + ("" if store.kind == "postgres" else f" ({store.path})")
          + f"  |  user admin (SUPABASE_SECRET_KEY): {'set' if user_admin.enabled else 'not set'}")
    uvicorn.run(create_app(auth=auth, store=store, user_admin=user_admin), host=args.host, port=args.port,
                log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
