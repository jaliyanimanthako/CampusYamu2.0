"""The Deploy card: what the server runs, what is new on uat/all, and the Check for changes / Deploy now buttons.

The admin API runs in a container and must never control Docker or the server, so it deploys nothing itself. It leaves
one small file, outputs/deploy/request.json, and a watcher on the server (campusyamu-deploy-request.path) starts
deploy/request.py at once. What the server reports back is in deploy/state/, which the container sees read-only
(docs/DEPLOY.md): pending.json (what is new), running.json (the deploy going on), status.json (the last result) and
history.log. A deploy restarts this API too; the state is in those files, so nothing is lost.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from campusyamu.core import paths

from . import audit
from .auth import Admin

NIGHTLY = ZoneInfo("Asia/Colombo"), 23                # deploy/systemd/campusyamu-deploy.timer
PICKED_UP_WITHIN = timedelta(seconds=60)              # the watcher takes a request in under a second
LONGEST_DEPLOY = timedelta(minutes=50)                # systemd stops one after 45
STEPS = {"fetching": "Getting the new code", "building": "Building and restarting",
         "refilling": "Refilling the course data", "checking": "Checking that the site works",
         "rolling_back": "It failed: going back to the previous version"}
HISTORY = 10


class DeployRefused(Exception):
    """Not possible right now (409)."""


def _state_dir() -> Path:
    mounted = paths.PROJECT_ROOT / "deploy-state"     # in the container (docker-compose.yml)
    return mounted if mounted.is_dir() else paths.PROJECT_ROOT / "deploy" / "state"


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _age(at: Any) -> timedelta:
    """How long ago; very long when it isn't a time."""

    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(str(at))
    except (ValueError, TypeError):
        return timedelta.max


class Deploys:
    def __init__(self, state: Path | None = None, request: Path | None = None) -> None:
        self._state = state
        self.request = request or paths.OUTPUTS_DIR / "deploy" / "request.json"
        self._lock = threading.Lock()

    @property
    def state(self) -> Path:
        return self._state or _state_dir()

    # --- reads -------------------------------------------------------------------------------------------------
    def _history(self) -> list[dict[str, Any]]:
        try:
            lines = (self.state / "history.log").read_text(encoding="utf-8").splitlines()[-HISTORY:]
        except OSError:
            return []
        keys = ("at", "status", "from", "to", "message", "by")
        return [{**dict.fromkeys(keys), **{k: v or None for k, v in zip(keys, line.split("\t"))}}
                for line in reversed(lines) if line.strip()]

    @staticmethod
    def _next_nightly() -> str:
        tz, hour = NIGHTLY
        now = datetime.now(tz)
        at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        return (at if at > now else at + timedelta(days=1)).isoformat()

    def overview(self) -> dict[str, Any]:
        pending, last = _read(self.state / "pending.json"), _read(self.state / "status.json")
        running, asked = _read(self.state / "running.json"), _read(self.request)
        warnings = []
        if running and _age(running.get("started_at")) > LONGEST_DEPLOY:
            running = None
            warnings.append("The last deploy was cut off (the server went down?). The next one starts it over.")
        if asked and not running and _age(asked.get("at")) > PICKED_UP_WITHIN:
            asked = None
            warnings.append("The server did not pick up the last request: is campusyamu-deploy-request.path running "
                            "there? (docs/DEPLOY.md)")
        available = pending is not None
        state = ("unavailable" if not available else "running" if running else "requested" if asked else "idle")

        why_not = None
        if not available:
            why_not = "Deploying is not set up on this machine (docs/DEPLOY.md)"
        elif running:
            why_not = "A deploy is running"
        elif asked and asked.get("action") == "deploy":
            why_not = "A deploy was just asked for"
        elif pending.get("error"):
            why_not = f"The last check failed: {pending['error']}"
        elif pending.get("up_to_date"):
            why_not = "Nothing new: the server runs the newest version"
        elif last and last.get("status") == "rolled_back" and last.get("to") == pending["newest"]["commit"]:
            warnings.append("This version already failed to start once, and the server went back. Merge a fix first, "
                            "or deploy again if the cause was outside the code.")
        return {
            "state": state, "can_deploy": why_not is None, "why_not": why_not,
            "pending": pending,
            "running": running and {**running, "label": STEPS.get(running.get("step"), "Working")},
            "requested": asked and {k: asked.get(k) for k in ("action", "by", "at")},
            "last": last, "history": self._history(),
            "nightly": {"on": pending.get("nightly_on") if pending else None, "next": self._next_nightly()},
            "warnings": warnings,
        }

    # --- requests ----------------------------------------------------------------------------------------------
    def _ask(self, admin: Admin, action: str, **more: Any) -> None:
        body = {"action": action, "by": admin.email or admin.id,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **more}
        self.request.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.request.with_name(".request.tmp")
        tmp.write_text(json.dumps(body), encoding="utf-8")
        os.replace(tmp, self.request)                 # the watcher never sees half a file

    def check(self, admin: Admin) -> dict[str, Any]:
        """Ask the server to look for changes. While a deploy runs or waits there is nothing to ask: it checks
        itself when it is done."""

        with self._lock:
            now = self.overview()
            if now["state"] == "unavailable":
                raise DeployRefused(now["why_not"])
            if now["state"] == "idle":
                self._ask(admin, "check")
                audit.record(admin, "deploy.check")
            return self.overview()

    def deploy(self, admin: Admin, commit: str, migrations_run: bool) -> dict[str, Any]:
        """Ask the server to deploy `commit`: only the newest one, as this admin saw it."""

        with self._lock:
            now = self.overview()
            if not now["can_deploy"]:
                raise DeployRefused(now["why_not"])
            pending = now["pending"]
            if commit != pending["newest"]["commit"]:
                raise DeployRefused("There are newer changes than the ones you saw: look at the list again")
            migrations = pending["by_hand"]["migrations"]
            if migrations and not migrations_run:
                raise DeployRefused("Run the new migrations in Supabase first, then confirm it: "
                                    + ", ".join(Path(m).name for m in migrations))
            self._ask(admin, "deploy", commit=commit)
            audit.record(admin, "deploy.request", {"from": pending["server"]["commit"], "to": commit,
                                                   "commits": pending["commit_count"], "migrations": migrations})
            return self.overview()


__all__ = ["DeployRefused", "Deploys"]
