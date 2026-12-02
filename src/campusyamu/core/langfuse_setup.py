"""One-time set-up of the bundled Langfuse (docker/langfuse.yml):  make langfuse-secrets [EMAIL=you@x.lk]

1. Writes .env.langfuse (git-ignored, readable by you only): every secret Langfuse needs (database, ClickHouse,
   Redis and MinIO passwords, encryption key, salt, NextAuth secret) and its headless initialization: the CampusYamu
   organization and project, the project's API keys, and the first login (your email and a new password).
2. Puts the same API keys in .env (LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST=http://localhost:3000,
   LANGFUSE_HOST_DOCKER=http://langfuse-web:3000), after a backup (.env.bak-langfuse-<time>), so CampusYamu sends its
   traces to this Langfuse the moment it starts. Nothing to copy from Langfuse's page.

It refuses to replace an existing .env.langfuse: Langfuse's data is locked to those passwords. --force makes new
ones, which is only right with fresh, empty Langfuse volumes (`docker volume rm` them first).
"""

from __future__ import annotations

import argparse
import secrets
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Sequence

from .paths import PROJECT_ROOT

APP_KEYS = ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST", "LANGFUSE_HOST_DOCKER")


def generate(email: str, name: str = "CampusYamu admin") -> dict[str, str]:
    """Every value of .env.langfuse (fresh random secrets)."""

    pg, ch, redis, minio = (secrets.token_hex(16) for _ in range(4))
    return {
        # the project's API keys (CampusYamu sends traces with these)
        "LANGFUSE_INIT_PROJECT_PUBLIC_KEY": f"pk-lf-{uuid.uuid4()}",
        "LANGFUSE_INIT_PROJECT_SECRET_KEY": f"sk-lf-{uuid.uuid4()}",
        # headless initialization: made on Langfuse's first start
        "LANGFUSE_INIT_ORG_ID": "campusyamu",
        "LANGFUSE_INIT_ORG_NAME": "CampusYamu",
        "LANGFUSE_INIT_PROJECT_ID": "campusyamu",
        "LANGFUSE_INIT_PROJECT_NAME": "CampusYamu",
        "LANGFUSE_INIT_USER_EMAIL": email,
        "LANGFUSE_INIT_USER_NAME": name,
        "LANGFUSE_INIT_USER_PASSWORD": secrets.token_urlsafe(14),
        # Langfuse's own secrets
        "NEXTAUTH_SECRET": secrets.token_urlsafe(32),
        "SALT": secrets.token_hex(16),
        "ENCRYPTION_KEY": secrets.token_hex(32),             # 64 hex characters, as Langfuse requires
        # its databases (each service reads its own name)
        "POSTGRES_PASSWORD": pg,
        "DATABASE_URL": f"postgresql://postgres:{pg}@langfuse-postgres:5432/postgres",
        "CLICKHOUSE_PASSWORD": ch,
        "REDIS_AUTH": redis,
        "MINIO_ROOT_PASSWORD": minio,
        "LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY": minio,
        "LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY": minio,
    }


def render(values: dict[str, str]) -> str:
    lines = ["# Langfuse's secrets for docker/langfuse.yml, made by `make langfuse-secrets`. Git-ignored: never commit.",
             "# The LANGFUSE_INIT_* values are used on Langfuse's first start only (headless initialization).",
             "# Don't change the passwords: Langfuse's data is locked to them.", ""]
    lines += [f"{k}={v}" for k, v in values.items()]            # unquoted, as Langfuse's docs ask
    return "\n".join(lines) + "\n"


def update_env(env_path: Path, values: dict[str, str]) -> Path | None:
    """Set these keys in .env (replacing their lines, else adding them); returns the backup made, if any."""

    backup = None
    text = env_path.read_text(encoding="utf-8") if env_path.is_file() else ""
    if text:
        backup = env_path.with_name(f".env.bak-langfuse-{datetime.now():%Y%m%d-%H%M%S}")
        backup.write_text(text, encoding="utf-8")
        backup.chmod(0o600)
    lines = text.splitlines()
    done = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip().removeprefix("export ").strip()
        if "=" in line and not line.lstrip().startswith("#") and key in values:
            lines[i] = f"{key}={values[key]}"
            done.add(key)
    missing = [k for k in values if k not in done]
    if missing:
        lines += ["", "# Langfuse (bundled, docker/langfuse.yml): written by make langfuse-secrets"]
        lines += [f"{k}={values[k]}" for k in missing]
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return backup


def main(argv: Sequence[str] | None = None, root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="make langfuse-secrets", description=__doc__.split("\n\n")[0])
    parser.add_argument("--email", default="admin@campusyamu.local", help="your login for Langfuse's page")
    parser.add_argument("--force", action="store_true", help="replace .env.langfuse (only with empty Langfuse volumes)")
    args = parser.parse_args(argv)
    root = root or PROJECT_ROOT
    target = root / ".env.langfuse"
    if target.exists() and not args.force:
        print(f"{target.name} exists already: Langfuse's data is locked to its passwords, so it is kept.\n"
              "Only for a fresh, empty Langfuse: remove its volumes, then run again with FORCE=1.", file=sys.stderr)
        return 2
    values = generate(args.email)
    target.write_text(render(values), encoding="utf-8")
    target.chmod(0o600)
    backup = update_env(root / ".env", {
        "LANGFUSE_PUBLIC_KEY": values["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"],
        "LANGFUSE_SECRET_KEY": values["LANGFUSE_INIT_PROJECT_SECRET_KEY"],
        "LANGFUSE_HOST": "http://localhost:3000",
        "LANGFUSE_HOST_DOCKER": "http://langfuse-web:3000",
    })
    print(f"Wrote {target.name} (Langfuse's secrets; git-ignored, readable by you only).")
    print("Set LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST, LANGFUSE_HOST_DOCKER in .env"
          + (f" (backup: {backup.name})." if backup else "."))
    print("\nLangfuse login (also in .env.langfuse):")
    print(f"  page:     http://localhost:3000   (after make docker-up or make langfuse-up)")
    print(f"  email:    {values['LANGFUSE_INIT_USER_EMAIL']}")
    print(f"  password: {values['LANGFUSE_INIT_USER_PASSWORD']}")
    print("\nNext: stop any other Langfuse on port 3000, then `make docker-up`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
