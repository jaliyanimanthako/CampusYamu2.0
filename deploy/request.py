#!/usr/bin/env python3
"""Carry out what an admin asked for in the panel. Started on the server by campusyamu-deploy-request.path as soon as
the admin API leaves outputs/deploy/request.json:

    {"action": "check"}                                        look for changes (check.py)
    {"action": "deploy", "commit": "<40 hex>", "by": "..."}    deploy that commit, if it is still the newest (deploy.sh)

The file comes from a container, so it is not trusted: only those two actions exist, the commit must be a full commit
id, and nothing in it reaches a shell. It is deleted before the work starts, so one press is one deploy. A deploy asked
for more than 15 minutes ago (the server was off) only checks: the admin is no longer there to watch it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REQUEST = Path("outputs/deploy/request.json")
MAX_AGE = timedelta(minutes=15)


def take() -> dict:
    """Read the request and delete it, whatever it holds."""

    raw = b""
    try:
        fd = os.open(REQUEST, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)      # never follow a link out of outputs/
        with os.fdopen(fd, "rb") as f:
            raw = f.read(4096)
    except OSError as exc:
        print(f"request: not readable: {exc}", file=sys.stderr)
    try:
        REQUEST.unlink(missing_ok=True)
    except OSError:                                          # left behind it would start this again and again
        sudo = os.environ.get("DEPLOY_SUDO", "sudo -n").split()
        subprocess.run([*sudo, "rm", "-rf", "--", str(REQUEST)], check=False)
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def fresh(at: object) -> bool:
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(str(at))
    except (ValueError, TypeError):                          # not a time, or one without a time zone
        return False
    return -MAX_AGE < age < MAX_AGE


def main() -> int:
    os.chdir(os.environ.get("DEPLOY_DIR") or Path.home() / "campusyamu")
    asked = take()
    action, commit = asked.get("action"), str(asked.get("commit") or "")
    if action == "deploy" and not re.fullmatch(r"[0-9a-f]{40}", commit):
        print("request: a deploy needs the full commit id; ignored", file=sys.stderr)
        return 1
    if action == "deploy" and fresh(asked.get("at")):
        by = re.sub(r"[^\w.@+ -]", "", str(asked.get("by") or ""))[:100] or "admin panel"
        print(f"request: deploy {commit[:9]} for {by}", flush=True)
        return subprocess.run(["bash", str(HERE / "deploy.sh")],
                              env={**os.environ, "DEPLOY_EXPECT": commit, "DEPLOY_BY": by}).returncode
    if action in ("check", "deploy"):
        if action == "deploy":
            print("request: the deploy was asked for too long ago; only checking", flush=True)
        return subprocess.run([sys.executable, str(HERE / "check.py")]).returncode
    print("request: unknown action; ignored", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
