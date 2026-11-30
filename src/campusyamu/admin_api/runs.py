"""Handbook jobs started from the admin API: each one is its own process running the same command as the
Makefile (`python -m campusyamu.admin_panel update ...` / `rollback ...`), so a long update never blocks the API
and a crash cannot take it down. One at a time: the API's own check, plus the file lock that the command itself
takes (admin_panel/lock.py), shared with `make handbook-update` & co.

Each run's output is kept in memory for streaming and in data/staging/runs/<id>.log, with its details in
<id>.json, so it can still be read after an API restart.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from campusyamu.admin_panel import lock
from campusyamu.core import paths

MAX_LINES = 20_000


def runs_dir() -> Path:
    return paths.STAGING_DIR / "runs"


@dataclass
class Run:
    id: str
    kind: str                         # "update" | "switch"
    args: list[str]
    started: str
    started_by: str
    state: str = "running"            # running | finished | failed | interrupted
    code: int | None = None
    finished: str | None = None
    lines: list[str] = field(default_factory=list, repr=False)

    def public(self, since: int | None = None) -> dict[str, Any]:
        out = {k: v for k, v in asdict(self).items() if k != "lines"}
        out["total_lines"] = len(self.lines)
        if since is not None:
            out["lines"] = self.lines[since:]
        return out


class Runs:
    def __init__(self, command_prefix: list[str] | None = None) -> None:
        self.prefix = command_prefix or [sys.executable, "-m", "campusyamu.admin_panel"]
        self._lock = threading.Lock()
        self._runs: dict[str, Run] = {}
        self._current: Run | None = None

    # --- starting -----------------------------------------------------------------------------------------
    def busy(self) -> str | None:
        """Why a new run cannot start now (None when it can)."""

        if self._current and self._current.state == "running":
            return f"A run is already going: {' '.join(self._current.args)} (started {self._current.started})"
        held = lock.holder()
        if held:
            return f"A handbook job is already running: {held.get('job', '?')} (pid {held.get('pid', '?')}, " \
                   f"since {held.get('since', '?')})"
        return None

    def start(self, kind: str, args: list[str], started_by: str) -> Run:
        with self._lock:
            reason = self.busy()
            if reason:
                raise lock.Busy(reason)
            run = Run(id=time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2), kind=kind, args=args,
                      started=time.strftime("%Y-%m-%d %H:%M:%S"), started_by=started_by)
            # the live project as this API sees it (never a build folder; in Docker the image sets /app)
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "CAMPUSYAMU_HOME": str(paths.PROJECT_ROOT)}
            # no keyboard: the workflow then stops at the review and at questions ("waiting ...") instead of
            # prompting in the API's terminal
            process = subprocess.Popen([*self.prefix, *args], cwd=paths.PROJECT_ROOT, env=env, text=True,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       bufsize=1)
            self._runs[run.id] = self._current = run
            self._save(run)
        threading.Thread(target=self._follow, args=(run, process), daemon=True).start()
        return run

    def _follow(self, run: Run, process: subprocess.Popen) -> None:
        log = self._path(run.id, ".log")
        with log.open("a", encoding="utf-8") as fh:
            for raw in process.stdout:                    # type: ignore[union-attr]
                line = raw.rstrip("\n")
                run.lines.append(line)
                if len(run.lines) > MAX_LINES:
                    del run.lines[: len(run.lines) - MAX_LINES]
                fh.write(line + "\n")
                fh.flush()
        process.stdout.close()                            # type: ignore[union-attr]
        code = process.wait()
        run.code, run.finished = code, time.strftime("%Y-%m-%d %H:%M:%S")
        run.state = "finished" if code == 0 else "failed"
        self._save(run)

    # --- reading ------------------------------------------------------------------------------------------
    def get(self, run_id: str) -> Run | None:
        if run_id in self._runs:
            return self._runs[run_id]
        return self._load(run_id)

    def latest(self) -> Run | None:
        if self._current:
            return self._current
        folder = runs_dir()
        found = sorted(folder.glob("*.json")) if folder.is_dir() else []
        return self._load(found[-1].stem) if found else None

    # --- files --------------------------------------------------------------------------------------------
    def _path(self, run_id: str, suffix: str) -> Path:
        folder = runs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{run_id}{suffix}"

    def _save(self, run: Run) -> None:
        self._path(run.id, ".json").write_text(json.dumps(run.public(), indent=1), encoding="utf-8")

    def _load(self, run_id: str) -> Run | None:
        if not run_id.replace("-", "").isalnum():
            return None
        meta, log = runs_dir() / f"{run_id}.json", runs_dir() / f"{run_id}.log"
        if not meta.is_file():
            return None
        data = json.loads(meta.read_text(encoding="utf-8"))
        run = Run(**{k: data[k] for k in ("id", "kind", "args", "started", "started_by", "state", "code", "finished")})
        run.lines = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
        if run.state == "running" and not lock.holder():  # its process has gone (e.g. the API was restarted)
            run.state = "interrupted"
        return run


__all__ = ["Run", "Runs", "runs_dir"]
