"""Billing: checkouts, PayHere's payment notifications, a student's billing page, cancelling, and revenue.

The rules:
* A plan is unlocked or renewed **only** by a verified notification from PayHere (signature and merchant checked, the
  amount and currency matching the order), never by the student coming back to the app after paying.
* Each notification is handled once (payment_events): PayHere may send one again; the repeat changes nothing.
* A renewal that fails puts the subscription past due: the plan stays for the grace days (plans.grace_days), while
  PayHere retries. A subscription that is stopped or cancelled keeps its plan until the period paid for ends; then
  the student is back on the default plan. Nothing is deleted.
* A chargeback ends the subscription at once.

Every step is written to the audit log as "billing" (who: the gateway) so the admin panel shows it with the rest.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, time as day_time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from campusyamu.core import settings

from .payhere import PayHereConfig, SubscriptionManager, amount_text, checkout_fields, verify

log = logging.getLogger(__name__)
GATEWAY = "payhere"
MAX_PENDING_PER_HOUR = 5
CUSTOMER_FIELDS = ("first_name", "last_name", "email", "phone", "address", "city", "country")
TZ = ZoneInfo(settings.get("limits.timezone", "Asia/Colombo"))


class BillingError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        at = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _next_date(day: str | None) -> datetime | None:
    """PayHere's item_rec_date_next (YYYY-MM-DD, Sri Lanka) -> the end of that day, so the plan lasts until the
    charge on that day has had its chance."""

    if not day:
        return None
    try:
        d = datetime.strptime(day.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None
    return datetime.combine(d + timedelta(days=1), day_time(0), TZ).astimezone(timezone.utc)


def _period(interval: str | None) -> timedelta:
    return timedelta(days=366 if interval == "year" else 31)


class BillingService:
    def __init__(self, store: Any, cfg: PayHereConfig | None = None, manager: SubscriptionManager | None = None) -> None:
        self.store = store
        self.cfg = cfg or PayHereConfig.from_env()
        self.manager = manager or SubscriptionManager(self.cfg)

    # --- what a student does ---------------------------------------------------------------------------------------
    def checkout(self, user_id: str, plan_id: str, customer: dict[str, str], currency: str = "LKR") -> dict[str, Any]:
        """Start paying for a plan: an order (pending invoice) and the form for PayHere's checkout page."""

        if not self.cfg.enabled:
            raise BillingError(503, "Paid plans are coming soon.")
        plan = self.store.plan(plan_id)
        if plan is None or not plan["active"] or plan["is_default"]:
            raise BillingError(404, "This plan can't be bought")
        price = plan.get("price_lkr") if currency == "LKR" else plan.get("price_usd")
        if not price or not plan.get("billing_interval"):
            raise BillingError(400, f"This plan has no {currency} price")
        missing = [k for k in CUSTOMER_FIELDS if not str(customer.get(k) or "").strip()]
        if missing:
            raise BillingError(400, "PayHere needs: " + ", ".join(missing))
        hour_ago = (_now() - timedelta(hours=1)).isoformat()
        if len(self.store.invoices(user_id=user_id, status="pending", since=hour_ago)) >= MAX_PENDING_PER_HOUR:
            raise BillingError(429, "Too many unfinished payments in the last hour. Please try again later.")
        order_id = "CY" + uuid.uuid4().hex[:16].upper()
        self.store.add_invoice({"id": order_id, "user_id": user_id, "plan_id": plan_id, "amount": float(price),
                                "currency": currency, "status": "pending", "kind": "first", "gateway": GATEWAY})
        fields = checkout_fields(self.cfg, order_id=order_id, items=f"CampusYamu {plan['name']}", amount=price,
                                 currency=currency, interval=plan["billing_interval"],
                                 customer={k: str(customer[k]).strip() for k in CUSTOMER_FIELDS}, custom_1=user_id)
        return {"order_id": order_id, "action_url": self.cfg.checkout_url, "method": "POST", "fields": fields,
                "sandbox": self.cfg.mode == "sandbox"}

    def order(self, user_id: str, order_id: str) -> dict[str, Any]:
        """One of the student's orders (for the page PayHere sends them back to: poll until it isn't pending)."""

        inv = self.store.invoice(order_id)
        if inv is None or str(inv["user_id"]) != user_id:
            raise BillingError(404, "No such order")
        return inv

    def current(self, user_id: str) -> dict[str, Any] | None:
        from campusyamu.api import plans as catalog

        now, grace = catalog.windows()
        return self.store.current_subscription(user_id, now, grace)

    def overview(self, user_id: str, limits: Any = None) -> dict[str, Any]:
        sub = self.current(user_id)
        paid = bool(sub and sub["gateway"] == GATEWAY)
        return {"payments_enabled": self.cfg.enabled, "sandbox": self.cfg.mode == "sandbox",
                "plan": limits.summary(user_id) if limits is not None else None,
                "subscription": None if not sub else {
                    "id": sub["id"], "plan_id": sub["plan_id"], "status": sub["status"],
                    "ends_at": sub["current_period_end"], "gateway": sub["gateway"],
                    "renews": paid and sub["status"] in ("active", "trialing", "past_due")},
                "can_cancel": paid and sub["status"] in ("active", "trialing", "past_due"),
                "invoices": [{k: inv[k] for k in ("id", "plan_id", "amount", "currency", "status", "kind",
                                                  "created_at", "paid_at", "period_end")}
                             for inv in self.store.invoices(user_id=user_id, limit=50)]}

    def cancel(self, user_id: str, by: str = "student", reason: str = "") -> dict[str, Any]:
        """Stop the renewals of the student's paid subscription; the plan stays until the period paid for ends."""

        sub = self.current(user_id)
        if not sub or sub["gateway"] != GATEWAY or sub["status"] not in ("active", "trialing", "past_due"):
            raise BillingError(404, "No paid subscription to cancel")
        return self.cancel_subscription(sub, by, reason)

    def cancel_subscription(self, sub: dict[str, Any], by: str, reason: str = "") -> dict[str, Any]:
        if not self.cfg.can_cancel:
            raise BillingError(503, "Cancelling isn't available here yet: cancel it in the PayHere dashboard "
                                    "(admins) or contact support (students)")
        try:
            self.manager.cancel(sub["gateway_sub_id"])
        except RuntimeError as exc:
            raise BillingError(502, f"PayHere didn't cancel it: {exc}") from exc
        updated = self.store.update_subscription(sub["id"], {"status": "canceled", "canceled_at": _now().isoformat()})
        self._audit("billing.cancel", str(sub["user_id"]), {"subscription": sub["id"], "by": by,
                                                            "until": sub["current_period_end"]}, reason or by)
        return {"subscription": updated, "notes": [f"No more renewals. The plan stays until "
                                                   f"{str(sub['current_period_end'])[:10]}."]}

    # --- what PayHere sends ----------------------------------------------------------------------------------------
    def notify(self, fields: dict[str, str]) -> tuple[int, str]:
        """Handle one payment notification; returns (HTTP status, what was done). 200 unless it isn't PayHere's."""

        if not self.cfg.enabled:
            return 503, "payments are off"
        if not verify(self.cfg, fields):
            log.warning("PayHere notification refused: bad signature or merchant (order %s)", fields.get("order_id"))
            return 400, "signature does not match"
        payload_hash = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
        kind = fields.get("message_type") or "PAYMENT"
        event_id = (f"{GATEWAY}:{fields.get('payment_id')}:{kind}:{fields.get('status_code')}"
                    if fields.get("payment_id") else f"{GATEWAY}:{payload_hash}")
        if not self.store.claim_payment_event({"id": event_id, "gateway": GATEWAY, "order_id": fields.get("order_id"),
                                               "payment_id": fields.get("payment_id"), "message_type": kind,
                                               "status_code": fields.get("status_code"),
                                               "payload_hash": payload_hash}):
            return 200, "already handled"
        try:
            outcome = self._apply(kind, fields)
        except Exception as exc:                            # record it; PayHere gets 200 and we look into it
            log.exception("PayHere notification %s failed", event_id)
            outcome = f"error: {exc}"
        self.store.finish_payment_event(event_id, outcome)
        return 200, outcome

    def _apply(self, kind: str, f: dict[str, str]) -> str:
        invoice = self.store.invoice(f.get("order_id", ""))
        if invoice is None:
            return "unknown order"
        code = int(f.get("status_code") or 0)
        user_id = str(invoice["user_id"]) if invoice["user_id"] else None
        if code == -3:
            return self._chargeback(invoice, f)
        if kind in ("PAYMENT", "AUTHORIZATION_SUCCESS") and code == 2:
            return self._first_payment(invoice, f)
        if kind == "RECURRING_INSTALLMENT_SUCCESS" and code == 2:
            return self._renewal(invoice, f)
        if kind == "RECURRING_INSTALLMENT_FAILED":
            return self._renewal_failed(invoice, f)
        if kind in ("RECURRING_STOPPED", "RECURRING_COMPLETE"):
            sub = self._subscription_for(invoice, f)
            if sub is None:
                return "no subscription for it"
            self.store.update_subscription(sub["id"], {"status": "canceled", "canceled_at": _now().isoformat(),
                                                       "note": kind.lower()})
            self._audit("billing." + kind.lower(), user_id, {"subscription": sub["id"],
                                                             "until": sub["current_period_end"]}, kind)
            return f"subscription stops ({kind}); the plan stays until {str(sub['current_period_end'])[:10]}"
        if code == 0:
            return "pending: nothing to do yet"
        if invoice["status"] == "pending" and code in (-1, -2):          # the first payment didn't go through
            self.store.update_invoice(invoice["id"], {"status": "canceled" if code == -1 else "failed",
                                                      "note": f.get("status_message")})
            return "first payment " + ("canceled" if code == -1 else "failed")
        return f"nothing to do for {kind} {code}"

    def _matches(self, invoice: dict[str, Any], f: dict[str, str]) -> bool:
        return (amount_text(f.get("payhere_amount", "0")) == amount_text(invoice["amount"])
                and f.get("payhere_currency") == invoice["currency"])

    def _first_payment(self, invoice: dict[str, Any], f: dict[str, str]) -> str:
        if invoice["status"] == "paid":
            return "already paid"
        if not self._matches(invoice, f):
            self.store.update_invoice(invoice["id"], {"note": f"amount mismatch: paid {f.get('payhere_amount')} "
                                                              f"{f.get('payhere_currency')}"})
            self._audit("billing.mismatch", str(invoice["user_id"]), {"order": invoice["id"],
                                                                      "paid": f.get("payhere_amount")}, "check it")
            return "amount or currency doesn't match the order: not unlocked (check it in PayHere)"
        plan = self.store.plan(invoice["plan_id"]) or {}
        now = _now()
        end = _next_date(f.get("item_rec_date_next")) or now + _period(plan.get("billing_interval"))
        user_id = str(invoice["user_id"])
        for old in self._live(user_id):                    # the paid plan replaces what they had
            self.store.update_subscription(old["id"], {"status": "canceled", "canceled_at": now.isoformat(),
                                                       "current_period_end": now.isoformat(),
                                                       "note": f"replaced by order {invoice['id']}"})
            if old["gateway"] == GATEWAY and old.get("gateway_sub_id") and self.cfg.can_cancel:
                try:                                       # don't keep charging for the old one
                    self.manager.cancel(old["gateway_sub_id"])
                except RuntimeError as exc:
                    log.warning("old PayHere subscription %s not cancelled: %s", old["gateway_sub_id"], exc)
        sub = self.store.add_subscription({"user_id": user_id, "plan_id": invoice["plan_id"], "status": "active",
                                           "current_period_end": end.isoformat(), "gateway": GATEWAY,
                                           "gateway_sub_id": f.get("subscription_id"), "note": invoice["id"],
                                           "created_by": GATEWAY})
        self.store.update_invoice(invoice["id"], {"status": "paid", "paid_at": now.isoformat(),
                                                  "gateway_payment_id": f.get("payment_id"),
                                                  "gateway_sub_id": f.get("subscription_id"),
                                                  "period_end": end.isoformat()})
        self._audit("billing.paid", user_id, {"order": invoice["id"], "plan": invoice["plan_id"],
                                              "amount": invoice["amount"], "currency": invoice["currency"],
                                              "until": end.isoformat()}, "payment received")
        return f"paid: {invoice['plan_id']} until {end.isoformat()[:10]}"

    def _subscription_for(self, invoice: dict[str, Any], f: dict[str, str]) -> dict[str, Any] | None:
        if f.get("subscription_id"):
            sub = self.store.subscription_by_gateway(GATEWAY, f["subscription_id"])
            if sub is not None:
                return sub
        if invoice.get("user_id"):
            for sub in self.store.subscriptions(str(invoice["user_id"])):
                if sub["gateway"] == GATEWAY and sub.get("note") == invoice["id"]:
                    return sub
        return None

    def _renewal(self, invoice: dict[str, Any], f: dict[str, str]) -> str:
        sub = self._subscription_for(invoice, f)
        if sub is None:
            return "renewal for an unknown subscription: not applied"
        plan = self.store.plan(sub["plan_id"]) or {}
        now = _now()
        start = max(_utc(sub["current_period_end"]) or now, now)
        end = _next_date(f.get("item_rec_date_next")) or start + _period(plan.get("billing_interval"))
        self.store.update_subscription(sub["id"], {"status": "active", "current_period_end": end.isoformat()})
        renewal_id = f"{invoice['id']}-{f.get('payment_id')}"
        if self.store.invoice(renewal_id) is None:
            self.store.add_invoice({"id": renewal_id, "user_id": sub["user_id"], "plan_id": sub["plan_id"],
                                    "amount": float(f.get("payhere_amount") or 0),
                                    "currency": f.get("payhere_currency") or invoice["currency"], "status": "paid",
                                    "kind": "renewal", "gateway": GATEWAY, "gateway_payment_id": f.get("payment_id"),
                                    "gateway_sub_id": f.get("subscription_id"), "period_end": end.isoformat(),
                                    "paid_at": now.isoformat()})
        self._audit("billing.renewed", str(sub["user_id"]), {"subscription": sub["id"], "until": end.isoformat()},
                    "renewal paid")
        return f"renewed until {end.isoformat()[:10]}"

    def _renewal_failed(self, invoice: dict[str, Any], f: dict[str, str]) -> str:
        sub = self._subscription_for(invoice, f)
        if sub is None:
            return "failed renewal for an unknown subscription"
        self.store.update_subscription(sub["id"], {"status": "past_due"})
        failed_id = f"{invoice['id']}-{f.get('payment_id')}"
        if self.store.invoice(failed_id) is None:
            self.store.add_invoice({"id": failed_id, "user_id": sub["user_id"], "plan_id": sub["plan_id"],
                                    "amount": float(f.get("payhere_amount") or 0),
                                    "currency": f.get("payhere_currency") or invoice["currency"], "status": "failed",
                                    "kind": "renewal", "gateway": GATEWAY, "gateway_payment_id": f.get("payment_id"),
                                    "gateway_sub_id": f.get("subscription_id"), "note": f.get("status_message")})
        self._audit("billing.renewal_failed", str(sub["user_id"]), {"subscription": sub["id"]}, "renewal failed")
        return "renewal failed: past due (the plan stays for the grace days while PayHere retries)"

    def _chargeback(self, invoice: dict[str, Any], f: dict[str, str]) -> str:
        self.store.update_invoice(invoice["id"], {"status": "chargeback", "note": f.get("status_message")})
        sub = self._subscription_for(invoice, f)
        if sub is not None:
            now = _now().isoformat()
            self.store.update_subscription(sub["id"], {"status": "canceled", "canceled_at": now,
                                                       "current_period_end": now, "note": "chargeback"})
        self._audit("billing.chargeback", str(invoice["user_id"]), {"order": invoice["id"]}, "chargeback")
        return "chargeback: subscription ended"

    def _live(self, user_id: str) -> list[dict[str, Any]]:
        sub = self.current(user_id)
        return [sub] if sub else []

    def _audit(self, action: str, user_id: str | None, detail: dict[str, Any], reason: str) -> None:
        try:
            self.store.add_audit({"admin_id": GATEWAY, "via": "billing", "action": action, "target_user": user_id,
                                  "reason": reason, "detail": detail})
        except Exception as exc:
            log.warning("billing audit not written: %s", exc)

    # --- revenue (admin) ---------------------------------------------------------------------------------------------
    def revenue(self) -> dict[str, Any]:
        now = _now()
        month_start = now.astimezone(TZ).date().replace(day=1)
        since_month = datetime.combine(month_start, day_time(0), TZ).astimezone(timezone.utc).isoformat()
        since_30 = (now - timedelta(days=30)).isoformat()
        paid = [i for i in self.store.invoices(status="paid", since=since_30, limit=10000)]
        by_cur = lambda rows: {c: round(sum(float(i["amount"]) for i in rows if i["currency"] == c), 2)  # noqa: E731
                                for c in sorted({i["currency"] for i in rows})}
        from campusyamu.api import plans as catalog

        current, grace = catalog.windows(now)
        mrr: dict[str, float] = {}
        for sub in self.store.live_subscriptions(current, grace):
            if sub["gateway"] != GATEWAY or sub["status"] == "canceled":
                continue
            plan = self.store.plan(sub["plan_id"]) or {}
            if plan.get("price_lkr"):
                monthly = float(plan["price_lkr"]) / (12 if plan.get("billing_interval") == "year" else 1)
                mrr["LKR"] = round(mrr.get("LKR", 0) + monthly, 2)
        return {"gateway": GATEWAY, "mode": self.cfg.mode, "enabled": self.cfg.enabled,
                "this_month": by_cur([i for i in paid if str(i["paid_at"] or "") >= since_month]),
                "last_30_days": by_cur(paid),
                "mrr_estimate": mrr,
                "failed_last_30_days": len(self.store.invoices(status="failed", since=since_30, limit=10000)),
                "chargebacks_last_30_days": len(self.store.invoices(status="chargeback", since=since_30, limit=10000)),
                "notes": ["MRR: active paid subscriptions at their plan's LKR price per month (yearly ones / 12)."]}


__all__ = ["BillingError", "BillingService", "CUSTOMER_FIELDS", "GATEWAY"]
