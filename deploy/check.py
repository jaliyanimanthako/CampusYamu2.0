#!/usr/bin/env python3
"""What is new on uat/all, for the admin panel's Deploy card. Runs on the server (not in a container), changes nothing:
it fetches, compares the server's commit with the newest one, and writes deploy/state/pending.json.

Run after every deploy (deploy.sh), when an admin presses "Check for changes" (request.py), or by hand:
    python3 deploy/check.py && cat deploy/state/pending.json

Besides the new commits it lists what the deploy does NOT do (docs/DEPLOY.md), so nobody finds out afterwards:
new Supabase migrations, new settings and environment variables, changed systemd units. Standard library only.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

MAX_COMMITS = 50
SETTINGS = ("config/settings.example.yaml", ".env.example", ".env.admin.example")
DEPENDENCIES = ("pyproject.toml", "uv.lock", "docker/", "frontend/package.json", "frontend/package-lock.json")
COURSE_DATA = ("data/processed/", "data/raw/", "data/reference/", "src/campusyamu/neo4j_seed")   # as in deploy.sh


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, timeout=120).stdout


def commits(*args: str) -> list[dict[str, str]]:
    out = git("log", "-z", "--format=%H%x1f%an%x1f%cI%x1f%s", *args)
    return [dict(zip(("commit", "author", "date", "title"), row.split("\x1f"))) for row in out.split("\0") if row]


def nightly_on() -> bool | None:
    """Is the 23:00 timer running? None when this machine has no such timer (a Mac)."""

    try:
        run = subprocess.run(["systemctl", "is-active", "campusyamu-deploy.timer"], capture_output=True, text=True,
                             timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return run.stdout.strip() == "active"


def compare(branch: str) -> dict:
    git("fetch", "--quiet", "origin", branch)
    cut_off = Path("deploy/state/unfinished")                    # a deploy cut off halfway: this one still runs
    running = cut_off.read_text().strip() if cut_off.exists() else "HEAD"
    current, target = git("rev-parse", running).strip(), git("rev-parse", f"origin/{branch}").strip()
    out = {"server": commits("-1", current)[0], "newest": commits("-1", target)[0], "up_to_date": current == target}
    diff = git("diff", "--name-status", "--no-renames", "-z", current, target).split("\0")
    changed = dict(zip(diff[1::2], diff[0::2]))                  # path -> A(dded), M(odified), D(eleted)
    new = commits("--no-merges", f"{current}..{target}")

    def touched(*prefixes: str) -> list[str]:
        return sorted(path for path, kind in changed.items() if kind != "D" and path.startswith(prefixes))

    return {**out, "commits": new[:MAX_COMMITS], "commit_count": len(new), "files_changed": len(changed),
            "by_hand": {"migrations": [p for p in touched("supabase/migrations/") if p.endswith(".sql")],
                        "settings": touched(*SETTINGS), "systemd": touched("deploy/systemd/")},
            "refills_neo4j": any(p.startswith(COURSE_DATA) for p in changed),
            "longer_build": any(p.startswith(DEPENDENCIES) for p in changed)}


def main() -> int:
    os.chdir(os.environ.get("DEPLOY_DIR") or Path.home() / "campusyamu")
    branch = os.environ.get("DEPLOY_BRANCH") or "uat/all"
    state = Path("deploy/state")
    state.mkdir(parents=True, exist_ok=True)
    with open(state / ".lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("check: a deploy is running; it checks again when it is done")
            return 0
        out = {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "branch": branch, "error": None,
               "nightly_on": nightly_on()}
        try:
            out |= compare(branch)
        except (subprocess.SubprocessError, OSError) as exc:
            detail = (getattr(exc, "stderr", None) or str(exc)).strip()
            print(f"check: failed: {detail}", file=sys.stderr)
            out["error"] = f"could not compare with {branch} on GitHub (network?)"
        tmp = state / "pending.json.tmp"
        tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False))
        tmp.replace(state / "pending.json")
    print("check:", out["error"] or ("nothing new" if out["up_to_date"] else f"{out['commit_count']} new commits"))
    return 1 if out["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
