"""Run the admin API:  uv run python -m campusyamu.admin_api [--port 8790] [--env-file .env]   (make admin-api)

Without admin sign-in (ADMIN_TOKEN or SUPABASE_URL, see auth.py) it listens only on this machine (127.0.0.1); any
other --host is refused. With sign-in it may listen elsewhere, but keep it off the public internet (private network,
VPN or SSH tunnel): it is the admin's tool, not a public service.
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

    import uvicorn

    from .app import create_app

    where = "this machine only" if args.host in LOOPBACK else "keep it off the public internet"
    print(f"CampusYamu admin API docs on http://{args.host}:{args.port}/docs  ({where})")
    print(f"Admin sign-in: {auth.mode}" + ("  (no sign-in: requests from this machine only)" if not auth.configured else ""))
    uvicorn.run(create_app(auth=auth), host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
