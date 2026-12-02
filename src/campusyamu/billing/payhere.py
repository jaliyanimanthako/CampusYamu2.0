"""PayHere (Sri Lanka): hosted checkout, recurring payments, payment notifications, and cancelling a subscription.

From PayHere's documentation (support.payhere.lk -> API & Mobile SDK: Checkout API, Recurring API, Subscription
Manager API):

* Checkout is PayHere's own page: the app posts a form (fields from `checkout_fields`) to `checkout_url`; card details
  never reach CampusYamu. The form carries `hash` = upper(md5(merchant_id + order_id + amount + currency +
  upper(md5(merchant_secret)))), made on the server only (it would expose the secret in a browser). Amount: two
  decimals, no thousands separator ("990.00").
* Recurring: the same form plus `recurrence` ("1 Month", "1 Year") and `duration` ("Forever").
* PayHere then posts each payment's result to `notify_url` (form-encoded, server to server; it can't reach
  localhost). `md5sig` = upper(md5(merchant_id + order_id + payhere_amount + payhere_currency + status_code +
  upper(md5(merchant_secret)))); a notification counts only when it matches. status_code: 2 success, 0 pending,
  -1 canceled, -2 failed, -3 chargeback. Recurring ones add subscription_id, message_type (AUTHORIZATION_SUCCESS,
  AUTHORIZATION_FAILED, RECURRING_INSTALLMENT_SUCCESS, RECURRING_INSTALLMENT_FAILED, RECURRING_COMPLETE,
  RECURRING_STOPPED), item_rec_status (0 active, -1 cancelled, 1 completed) and item_rec_date_next (YYYY-MM-DD).
* Cancelling a subscription: the Subscription Manager API (`/merchant/v1/oauth/token` with Basic App ID:App Secret
  and grant_type client_credentials, then POST `/merchant/v1/subscription/cancel` {"subscription_id": ...}). Live use
  needs PayHere to allow-list the server's IP address.

Settings (.env, the server only):
    PAYHERE_MERCHANT_ID, PAYHERE_MERCHANT_SECRET      payments are off until both are set
    PAYHERE_MODE=sandbox | live                       default sandbox
    PAYHERE_APP_ID, PAYHERE_APP_SECRET                 for cancelling subscriptions (Subscription Manager API)
    CAMPUSYAMU_PUBLIC_API_URL                          https address of this API, for notify_url
    CAMPUSYAMU_APP_URL                                 the app's address, for return_url and cancel_url
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

URLS = {"sandbox": "https://sandbox.payhere.lk", "live": "https://www.payhere.lk"}   # live needs the www
NOTIFY_PATH = "/v1/billing/payhere/notify"
STATUS = {2: "success", 0: "pending", -1: "canceled", -2: "failed", -3: "chargeback"}
RECURRENCE = {"month": "1 Month", "year": "1 Year"}


def md5_upper(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest().upper()


def amount_text(amount: float | int | str) -> str:
    """PayHere's amount format: two decimals, no thousands separator."""

    return f"{float(amount):.2f}"


@dataclass
class PayHereConfig:
    merchant_id: str = ""
    merchant_secret: str = field(default="", repr=False)
    mode: str = "sandbox"
    app_id: str = ""
    app_secret: str = field(default="", repr=False)
    public_api_url: str = ""
    app_url: str = ""

    @classmethod
    def from_env(cls) -> "PayHereConfig":
        env = lambda k: os.getenv(k, "").strip()                      # noqa: E731
        mode = env("PAYHERE_MODE").lower() or "sandbox"
        return cls(merchant_id=env("PAYHERE_MERCHANT_ID"), merchant_secret=env("PAYHERE_MERCHANT_SECRET"),
                   mode=mode if mode in URLS else "sandbox", app_id=env("PAYHERE_APP_ID"),
                   app_secret=env("PAYHERE_APP_SECRET"), public_api_url=env("CAMPUSYAMU_PUBLIC_API_URL").rstrip("/"),
                   app_url=env("CAMPUSYAMU_APP_URL").rstrip("/"))

    @property
    def enabled(self) -> bool:
        return bool(self.merchant_id and self.merchant_secret)

    @property
    def can_cancel(self) -> bool:
        return bool(self.app_id and self.app_secret)

    @property
    def base_url(self) -> str:
        return URLS[self.mode]

    @property
    def checkout_url(self) -> str:
        return f"{self.base_url}/pay/checkout"

    @property
    def notify_url(self) -> str:
        return f"{self.public_api_url}{NOTIFY_PATH}" if self.public_api_url else ""

    def problems(self) -> list[str]:
        """What stops payments working, in words ([] when ready)."""

        out = []
        if not self.enabled:
            out.append("PAYHERE_MERCHANT_ID and PAYHERE_MERCHANT_SECRET are not set: payments are off")
        if not self.public_api_url:
            out.append("CAMPUSYAMU_PUBLIC_API_URL is not set: PayHere can't send payment results (notify_url)")
        elif not self.public_api_url.startswith("https://"):
            out.append("CAMPUSYAMU_PUBLIC_API_URL must be https:// (PayHere posts payment results there)")
        elif any(h in self.public_api_url for h in ("localhost", "127.0.0.1")):
            out.append("CAMPUSYAMU_PUBLIC_API_URL is this machine: PayHere can't reach localhost (use a tunnel or a "
                       "public server)")
        if not self.app_url:
            out.append("CAMPUSYAMU_APP_URL is not set: where PayHere sends the student back after paying")
        if not self.can_cancel:
            out.append("PAYHERE_APP_ID / PAYHERE_APP_SECRET are not set: subscriptions can't be cancelled from here "
                       "(cancel them in the PayHere dashboard)")
        return out


def checkout_hash(cfg: PayHereConfig, order_id: str, amount: float, currency: str) -> str:
    return md5_upper(f"{cfg.merchant_id}{order_id}{amount_text(amount)}{currency}{md5_upper(cfg.merchant_secret)}")


def notify_signature(cfg: PayHereConfig, fields: dict[str, str]) -> str:
    return md5_upper(f"{cfg.merchant_id}{fields.get('order_id', '')}{fields.get('payhere_amount', '')}"
                     f"{fields.get('payhere_currency', '')}{fields.get('status_code', '')}"
                     f"{md5_upper(cfg.merchant_secret)}")


def verify(cfg: PayHereConfig, fields: dict[str, str]) -> bool:
    """True only when the notification is from PayHere for this merchant (md5sig matches)."""

    if not cfg.enabled or fields.get("merchant_id") != cfg.merchant_id:
        return False
    return hmac.compare_digest(notify_signature(cfg, fields), str(fields.get("md5sig", "")).upper())


def checkout_fields(cfg: PayHereConfig, *, order_id: str, items: str, amount: float, currency: str,
                    interval: str | None, customer: dict[str, str], custom_1: str = "",
                    return_url: str = "", cancel_url: str = "") -> dict[str, str]:
    """The form the app posts to `cfg.checkout_url` (recurring when `interval` is month or year)."""

    fields = {
        "merchant_id": cfg.merchant_id,
        "return_url": return_url or f"{cfg.app_url}/#/billing?order={order_id}",
        "cancel_url": cancel_url or f"{cfg.app_url}/#/billing?order={order_id}&canceled=1",
        "notify_url": cfg.notify_url,
        "order_id": order_id,
        "items": items,
        "currency": currency,
        "amount": amount_text(amount),
        **{k: str(customer.get(k) or "") for k in ("first_name", "last_name", "email", "phone", "address", "city",
                                                    "country")},
        "custom_1": custom_1,
        "hash": checkout_hash(cfg, order_id, amount, currency),
    }
    if interval:
        fields["recurrence"] = RECURRENCE[interval]
        fields["duration"] = "Forever"
    return fields


class SubscriptionManager:
    """PayHere's Subscription Manager API: cancel (and read) a recurring subscription. Live calls work only from an IP
    address PayHere has allow-listed; at most 20 requests in 10 seconds."""

    def __init__(self, cfg: PayHereConfig, timeout: int = 20) -> None:
        self.cfg = cfg
        self.timeout = timeout
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    def _post(self, path: str, data: bytes, headers: dict[str, str]) -> dict[str, Any]:
        req = urllib.request.Request(f"{self.cfg.base_url}/merchant/v1{path}", data=data, method="POST",
                                     headers={**headers, "User-Agent": "CampusYamu-Billing/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"PayHere answered {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"PayHere could not be reached: {exc.reason}") from exc

    def token(self) -> str:
        with self._lock:
            if self._token and self._token[1] > time.monotonic():
                return self._token[0]
        if not self.cfg.can_cancel:
            raise RuntimeError("PAYHERE_APP_ID and PAYHERE_APP_SECRET are not set")
        basic = base64.b64encode(f"{self.cfg.app_id}:{self.cfg.app_secret}".encode()).decode()
        body = self._post("/oauth/token", urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
                          {"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"})
        token = body.get("access_token")
        if not token:
            raise RuntimeError(f"PayHere gave no access token: {str(body)[:200]}")
        with self._lock:                                  # renew a little before it runs out
            self._token = (token, time.monotonic() + max(30, int(body.get("expires_in") or 600) - 60))
        return token

    def cancel(self, subscription_id: str) -> str:
        """'cancelled' (or already cancelled / completed: the same for us), else RuntimeError."""

        sub: Any = int(subscription_id) if str(subscription_id).isdigit() else subscription_id
        body = self._post("/subscription/cancel", json.dumps({"subscription_id": sub}).encode(),
                          {"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"})
        message = str(body.get("msg") or body.get("message") or "")
        if body.get("status") == 1 or "already" in message.lower():
            return "cancelled"
        raise RuntimeError(f"PayHere did not cancel it: {message or body}")


__all__ = ["NOTIFY_PATH", "PayHereConfig", "STATUS", "SubscriptionManager", "amount_text", "checkout_fields",
           "checkout_hash", "md5_upper", "notify_signature", "verify"]
