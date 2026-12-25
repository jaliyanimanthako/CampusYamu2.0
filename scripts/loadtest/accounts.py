"""Test accounts for a load test of the live site: create, sign in (tokens for Locust), delete.

Only accounts named loadtest-01@example.com ... loadtest-60@example.com are ever touched (example.com is reserved:
no mail can reach anyone). They are created already confirmed, so Supabase sends no email. Deleting an account also
deletes everything the app keeps about it (saved search, list, chats, fingerprints: every table cascades).

    python scripts/loadtest/accounts.py check                 # how many test accounts exist (needs the secret key)
    python scripts/loadtest/accounts.py create --count 30     # needs SUPABASE_SECRET_KEY in the environment
    python scripts/loadtest/accounts.py tokens                # sign each in; no secret needed; tokens last ~1 hour
    python scripts/loadtest/accounts.py delete                # needs SUPABASE_SECRET_KEY

The Supabase address and the public (publishable) key are read from the site's /config.js (--site). Passwords and
tokens are kept in ~/.campusyamu-loadtest/ (only you can read it), never in the repo; nothing secret is printed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SITE = "https://campusyamu.indonesiacentral.cloudapp.azure.com"
HOME = Path.home() / ".campusyamu-loadtest"
ACCOUNTS = HOME / "accounts.json"
TOKENS = HOME / "tokens.json"
EMAIL = "loadtest-{:02d}@example.com"
EMAIL_RE = re.compile(r"^loadtest-\d{2}@example\.com$")
MAX_COUNT = 60
AGENT = "CampusYamu-LoadTest/0.1"


class Failed(Exception):
    pass


def request(method: str, url: str, headers: dict[str, str], body: dict | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", "User-Agent": AGENT, **headers})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")[:300]
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"msg": raw}


def message(payload: object) -> str:
    if isinstance(payload, dict):
        return str(payload.get("msg") or payload.get("message") or payload.get("error_description")
                   or payload.get("error") or payload)
    return str(payload)


def site_config(site: str) -> tuple[str, str]:
    """(Supabase URL, publishable key) from the site's public /config.js."""

    req = urllib.request.Request(site.rstrip("/") + "/config.js", headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        text = resp.read().decode("utf-8")
    config = json.loads(text.split("=", 1)[1].strip().rstrip(";"))
    if not config.get("supabaseUrl") or not config.get("supabaseKey"):
        raise Failed("The site's /config.js has no Supabase address or key")
    return config["supabaseUrl"].rstrip("/"), config["supabaseKey"]


def secret() -> str:
    key = (os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not key:
        raise Failed("Set SUPABASE_SECRET_KEY: run it as `uv run --env-file .env.admin python scripts/loadtest/accounts.py ...`")
    return key


def admin(url: str, key: str):
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}

    def call(method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        return request(method, f"{url}/auth/v1{path}", headers, body)
    return call


def save(path: Path, data: object) -> None:
    HOME.mkdir(mode=0o700, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_accounts(call) -> list[dict]:
    """Every loadtest-NN@example.com account (and nothing else)."""

    found, page = [], 1
    while True:
        status, payload = call("GET", f"/admin/users?page={page}&per_page=1000")
        if status != 200:
            raise Failed(f"Listing users failed ({status}): {message(payload)}")
        users = payload.get("users", []) if isinstance(payload, dict) else []
        found += [u for u in users if EMAIL_RE.match(u.get("email") or "")]
        if len(users) < 1000:
            return found
        page += 1


def cmd_check(args) -> None:
    url, _ = site_config(args.site)
    print(f"{len(test_accounts(admin(url, secret())))} test accounts exist on {url}")


def cmd_create(args) -> None:
    if not 1 <= args.count <= MAX_COUNT:
        raise Failed(f"--count must be 1..{MAX_COUNT}")
    url, _ = site_config(args.site)
    call = admin(url, secret())
    existing = {u["email"]: u["id"] for u in test_accounts(call)}
    accounts = []
    for n in range(1, args.count + 1):
        email, password = EMAIL.format(n), secrets.token_urlsafe(18) + "aA1!"        # lower, upper, digit, symbol: Supabase's rule
        fields = {"password": password, "email_confirm": True,
                  "user_metadata": {"full_name": f"Load test {n:02d}", "avatar": "fox", "avatar_locked": True}}
        if email in existing:
            status, payload = call("PUT", f"/admin/users/{existing[email]}", fields)
        else:
            status, payload = call("POST", "/admin/users", {"email": email, **fields})
        if status not in (200, 201):
            raise Failed(f"{email}: {status} {message(payload)} (created so far are kept: run delete to remove)")
        accounts.append({"email": email, "password": password, "id": payload.get("id")})
        save(ACCOUNTS, accounts)                                         # kept after each, for delete/tokens
    print(f"{len(accounts)} test accounts ready ({len(existing)} already existed); passwords in {ACCOUNTS}")


def cmd_tokens(args) -> None:
    if not ACCOUNTS.is_file():
        raise Failed("No accounts file: run create first")
    url, public_key = site_config(args.site)
    accounts = json.loads(ACCOUNTS.read_text(encoding="utf-8"))
    tokens, waited = [], 0
    for account in accounts:
        while True:
            status, payload = request("POST", f"{url}/auth/v1/token?grant_type=password", {"apikey": public_key},
                                      {"email": account["email"], "password": account["password"]})
            if status == 200 and isinstance(payload, dict) and payload.get("access_token"):
                tokens.append(payload["access_token"])
                break
            if status == 429 and waited < 600:                           # Supabase's sign-in limit per IP
                print(f"  Supabase sign-in limit reached after {len(tokens)}: waiting 60 s ...", flush=True)
                time.sleep(60)
                waited += 60
                continue
            raise Failed(f"{account['email']}: sign-in failed ({status}): {message(payload)}")
    save(TOKENS, tokens)
    print(f"{len(tokens)} sign-in tokens in {TOKENS} (valid about an hour: start the test soon)")


def cmd_delete(args) -> None:
    url, _ = site_config(args.site)
    call = admin(url, secret())
    found = test_accounts(call)
    for user in found:
        assert EMAIL_RE.match(user["email"])                             # never anything else
        status, payload = call("DELETE", f"/admin/users/{user['id']}")
        if status not in (200, 204):
            raise Failed(f"{user['email']}: delete failed ({status}): {message(payload)}")
    for path in (ACCOUNTS, TOKENS):
        path.unlink(missing_ok=True)
    left = len(test_accounts(call))
    print(f"Deleted {len(found)} test accounts; {left} left")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["check", "create", "tokens", "delete"])
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--site", default=os.getenv("LOADTEST_SITE", SITE))
    args = parser.parse_args(argv)
    try:
        {"check": cmd_check, "create": cmd_create, "tokens": cmd_tokens, "delete": cmd_delete}[args.command](args)
    except Failed as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
