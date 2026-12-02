"""Payments (Phase 4): PayHere's checkout hash and notification signature, checkout, every kind of notification
(first payment, renewal, failed renewal, stop, chargeback, repeats, tampering), cancelling, the student API's
billing endpoints and the admin side. Temporary SQLite only; nothing is sent to PayHere."""

from __future__ import annotations

import hashlib
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import jwt
from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api.app import create_app as admin_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.api import create_app as student_app
from campusyamu.api import plans as catalog
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.limits import DailyLimits
from campusyamu.api.service import AdvisorService
from campusyamu.api.site import SiteState
from campusyamu.billing import BillingService, PayHereConfig
from campusyamu.billing import payhere
from campusyamu.memory import ChatMemory

from tests.test_admin_plans import PLUS
from tests.test_admin_users import ANNA, BOSS, SECRET, TOKEN, URL, FakeSupabase, Store, admin_token

CFG = PayHereConfig(merchant_id="1211149", merchant_secret="MzQ0NTA5MzE4NzE5NjA0MTgxNjMxMzQ5MDQyNDEwMDM2NjM5NDQ4",
                    mode="sandbox", app_id="app", app_secret="appsecret",
                    public_api_url="https://api.example.lk", app_url="https://app.example.lk")
CUSTOMER = {"first_name": "Anna", "last_name": "Perera", "email": "anna@example.com", "phone": "0771234567",
            "address": "1 Main St", "city": "Colombo", "country": "Sri Lanka"}


def md5u(text):
    return hashlib.md5(text.encode()).hexdigest().upper()


def notification(order_id, amount="990.00", currency="LKR", status="2", cfg=CFG, **extra):
    """A notification as PayHere sends it, signed by its documented formula."""

    fields = {"merchant_id": cfg.merchant_id, "order_id": order_id, "payment_id": extra.pop("payment_id", "320025"),
              "payhere_amount": amount, "payhere_currency": currency, "status_code": status, **extra}
    fields["md5sig"] = md5u(cfg.merchant_id + order_id + amount + currency + status + md5u(cfg.merchant_secret))
    return fields


class FakeManager:
    def __init__(self, fail=False):
        self.cancelled, self.fail = [], fail

    def cancel(self, sub_id):
        if self.fail:
            raise RuntimeError("IP not allow-listed")
        self.cancelled.append(sub_id)
        return "cancelled"


class PayHereFormulaTests(unittest.TestCase):
    def test_checkout_hash_follows_the_documented_formula(self) -> None:
        expected = md5u("1211149" + "ORDER1" + "1000.00" + "LKR" + md5u(CFG.merchant_secret))
        self.assertEqual(payhere.checkout_hash(CFG, "ORDER1", 1000, "LKR"), expected)
        self.assertEqual(payhere.amount_text(1234567.5), "1234567.50")              # no thousands separator

    def test_notifications_are_verified(self) -> None:
        good = notification("ORDER1")
        self.assertTrue(payhere.verify(CFG, good))
        self.assertFalse(payhere.verify(CFG, {**good, "payhere_amount": "1.00"}))          # tampered amount
        self.assertFalse(payhere.verify(CFG, {**good, "merchant_id": "999"}))              # another merchant
        other = PayHereConfig(merchant_id=CFG.merchant_id, merchant_secret="another-secret")
        self.assertFalse(payhere.verify(other, good))                                     # signed with another secret
        self.assertTrue(payhere.verify(CFG, {**good, "md5sig": good["md5sig"].lower()}))

    def test_recurring_checkout_fields(self) -> None:
        f = payhere.checkout_fields(CFG, order_id="O1", items="CampusYamu Plus", amount=990, currency="LKR",
                                    interval="month", customer=CUSTOMER)
        self.assertEqual((f["recurrence"], f["duration"], f["amount"]), ("1 Month", "Forever", "990.00"))
        self.assertEqual(f["notify_url"], "https://api.example.lk/v1/billing/payhere/notify")
        self.assertEqual(CFG.checkout_url, "https://sandbox.payhere.lk/pay/checkout")
        self.assertNotIn(CFG.merchant_secret, str(f))                                     # never in the form

    def test_set_up_problems(self) -> None:
        self.assertEqual(CFG.problems(), [])
        local = PayHereConfig(merchant_id="1", merchant_secret="s", public_api_url="http://127.0.0.1:8780")
        problems = " ".join(local.problems())
        self.assertIn("must be https", problems)
        self.assertIn("PAYHERE_APP_ID", problems)
        self.assertIn("payments are off", " ".join(PayHereConfig().problems()))


class BillingFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "m.db")
        catalog.default_plan(self.store)
        self.store.save_plan({"id": "plus", "name": "Plus", "price_lkr": 990, "billing_interval": "month",
                              "limits": PLUS, "active": True, "is_default": False, "sort": 1})
        self.manager = FakeManager()
        self.billing = BillingService(self.store, CFG, self.manager)
        self.limits = DailyLimits(lambda: self.store)

    def order(self):
        return self.billing.checkout(ANNA, "plus", CUSTOMER)["order_id"]

    def test_checkout_makes_a_pending_order(self) -> None:
        out = self.billing.checkout(ANNA, "plus", CUSTOMER)
        self.assertEqual(out["action_url"], "https://sandbox.payhere.lk/pay/checkout")
        self.assertEqual(out["fields"]["custom_1"], ANNA)
        inv = self.store.invoice(out["order_id"])
        self.assertEqual((inv["status"], inv["amount"], inv["kind"]), ("pending", 990, "first"))
        self.assertEqual(self.limits.summary(ANNA)["id"], "free")        # nothing unlocked by starting to pay

    def test_checkout_guards(self) -> None:
        from campusyamu.billing import BillingError

        for args, status in (((ANNA, "free", CUSTOMER), 404), ((ANNA, "nope", CUSTOMER), 404),
                             ((ANNA, "plus", {**CUSTOMER, "phone": ""}), 400)):
            with self.assertRaises(BillingError) as caught:
                self.billing.checkout(*args)
            self.assertEqual(caught.exception.status, status)
        with self.assertRaises(BillingError) as caught:
            self.billing.checkout(ANNA, "plus", CUSTOMER, currency="USD")                  # no USD price
        self.assertIn("no USD price", caught.exception.message)
        off = BillingService(self.store, PayHereConfig(), self.manager)
        with self.assertRaises(BillingError) as caught:
            off.checkout(ANNA, "plus", CUSTOMER)
        self.assertEqual(caught.exception.status, 503)
        for _ in range(5):
            self.order()
        with self.assertRaises(BillingError) as caught:                                     # 5 unfinished an hour
            self.order()
        self.assertEqual(caught.exception.status, 429)

    def test_the_full_life_of_a_subscription(self) -> None:
        order = self.order()
        next_month = (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat()
        status, outcome = self.billing.notify(notification(order, message_type="AUTHORIZATION_SUCCESS",
                                                           subscription_id="420075032251",
                                                           item_rec_date_next=next_month))
        self.assertEqual(status, 200)
        self.assertTrue(outcome.startswith("paid: plus"), outcome)
        self.assertEqual(self.limits.summary(ANNA)["id"], "plus")
        sub = self.store.subscription_by_gateway("payhere", "420075032251")
        self.assertEqual((sub["status"], sub["current_period_end"][:10] >= next_month), ("active", True))
        self.assertEqual(self.store.invoice(order)["status"], "paid")

        # the same notification again: nothing changes
        self.assertEqual(self.billing.notify(notification(order, message_type="AUTHORIZATION_SUCCESS",
                                                          subscription_id="420075032251",
                                                          item_rec_date_next=next_month)), (200, "already handled"))

        # a renewal is paid
        later = (datetime.now(timezone.utc) + timedelta(days=61)).date().isoformat()
        _, outcome = self.billing.notify(notification(order, payment_id="320026",
                                                      message_type="RECURRING_INSTALLMENT_SUCCESS",
                                                      subscription_id="420075032251", item_rec_date_next=later))
        self.assertTrue(outcome.startswith("renewed"), outcome)
        self.assertEqual(self.store.invoice(f"{order}-320026")["kind"], "renewal")

        # a renewal fails: past due, the plan stays (grace)
        _, outcome = self.billing.notify(notification(order, status="-2", payment_id="320027",
                                                      message_type="RECURRING_INSTALLMENT_FAILED",
                                                      subscription_id="420075032251"))
        self.assertIn("past due", outcome)
        self.assertEqual(self.store.subscription_by_gateway("payhere", "420075032251")["status"], "past_due")
        self.assertEqual(self.limits.summary(ANNA)["id"], "plus")

        # PayHere stops it: the plan stays until the end paid for
        _, outcome = self.billing.notify(notification(order, status="-2", payment_id="320028",
                                                      message_type="RECURRING_STOPPED",
                                                      subscription_id="420075032251", item_rec_status="-1"))
        self.assertIn("the plan stays", outcome)
        self.assertEqual(self.limits.summary(ANNA)["id"], "plus")
        actions = [r["action"] for r in self.store.audit(action="billing.*")]
        self.assertEqual(actions, ["billing.recurring_stopped", "billing.renewal_failed", "billing.renewed",
                                   "billing.paid"])

    def test_tampered_mismatched_and_unknown_notifications(self) -> None:
        order = self.order()
        bad = notification(order, message_type="AUTHORIZATION_SUCCESS")
        bad["status_code"] = "2" if bad["status_code"] != "2" else "2"
        bad["md5sig"] = "0" * 32
        self.assertEqual(self.billing.notify(bad)[0], 400)
        _, outcome = self.billing.notify(notification(order, amount="1.00", message_type="AUTHORIZATION_SUCCESS"))
        self.assertIn("doesn't match the order", outcome)
        self.assertEqual(self.limits.summary(ANNA)["id"], "free")
        self.assertEqual(self.billing.notify(notification("NOPE", payment_id="9")), (200, "unknown order"))

    def test_a_first_payment_that_fails_or_is_canceled(self) -> None:
        order = self.order()
        _, outcome = self.billing.notify(notification(order, status="-2", message_type="AUTHORIZATION_FAILED"))
        self.assertEqual(outcome, "first payment failed")
        self.assertEqual(self.store.invoice(order)["status"], "failed")

    def test_a_chargeback_ends_it_at_once(self) -> None:
        order = self.order()
        self.billing.notify(notification(order, message_type="AUTHORIZATION_SUCCESS", subscription_id="77"))
        _, outcome = self.billing.notify(notification(order, status="-3", payment_id="320099"))
        self.assertIn("chargeback", outcome)
        self.assertEqual(self.limits.summary(ANNA)["id"], "free")
        self.assertEqual(self.store.invoice(order)["status"], "chargeback")

    def test_the_student_cancels(self) -> None:
        order = self.order()
        self.billing.notify(notification(order, message_type="AUTHORIZATION_SUCCESS", subscription_id="77"))
        self.assertTrue(self.billing.overview(ANNA)["can_cancel"])
        out = self.billing.cancel(ANNA)
        self.assertEqual(self.manager.cancelled, ["77"])
        self.assertIn("No more renewals", out["notes"][0])
        self.assertEqual(self.limits.summary(ANNA)["id"], "plus")                 # until the period ends
        self.assertFalse(self.billing.overview(ANNA)["can_cancel"])

    def test_revenue(self) -> None:
        order = self.order()
        self.billing.notify(notification(order, message_type="AUTHORIZATION_SUCCESS", subscription_id="77"))
        r = self.billing.revenue()
        self.assertEqual((r["this_month"], r["last_30_days"], r["mrr_estimate"]),
                         ({"LKR": 990.0}, {"LKR": 990.0}, {"LKR": 990.0}))


def student_token(sub=ANNA):
    claims = {"sub": sub, "aud": "authenticated", "role": "authenticated", "iss": f"{URL}/auth/v1",
              "exp": int(time.time()) + 600}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}


class BillingApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "m.db")
        catalog.default_plan(self.store)
        self.store.save_plan({"id": "plus", "name": "Plus", "price_lkr": 990, "billing_interval": "month",
                              "limits": PLUS, "active": True, "is_default": False, "sort": 1})
        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        svc.options = {"llm_available": False}
        svc.limits = DailyLimits(lambda: self.store)
        svc.site = SiteState(lambda: self.store, ttl=0)
        svc.close = lambda: None
        svc._billing = BillingService(self.store, CFG, FakeManager())
        self.app = student_app(lambda: svc, auth=SupabaseAuth(url=URL, jwt_secret=SECRET))

    def test_checkout_then_notification_then_billing_page(self) -> None:
        with TestClient(self.app) as client:
            self.assertEqual(client.post("/v1/billing/checkout", json={"plan_id": "plus", **CUSTOMER}).status_code,
                             401)                                                       # sign-in needed
            r = client.post("/v1/billing/checkout", json={"plan_id": "plus", **CUSTOMER}, headers=student_token())
            self.assertEqual(r.status_code, 200, r.text)
            order = r.json()["order_id"]
            self.assertEqual(client.get(f"/v1/me/billing/orders/{order}", headers=student_token()).json()["status"],
                             "pending")
            self.store.set_flag("maintenance", {"on": True, "message": "down"}, "a")    # payments still arrive
            n = client.post("/v1/billing/payhere/notify",
                            content=urlencode(notification(order, message_type="AUTHORIZATION_SUCCESS",
                                                           subscription_id="55")),
                            headers={"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(n.status_code, 200, n.text)
            self.assertTrue(n.text.startswith("paid"))
            self.store.set_flag("maintenance", {"on": False}, "a")
            page = client.get("/v1/me/billing", headers=student_token()).json()
            self.assertEqual((page["plan"]["id"], page["subscription"]["gateway"], page["can_cancel"]),
                             ("plus", "payhere", True))
            self.assertEqual(page["invoices"][0]["status"], "paid")
            self.assertEqual(client.get(f"/v1/me/billing/orders/{order}", headers=student_token(BOSS)).status_code,
                             404)                                                       # not someone else's order
            bad = client.post("/v1/billing/payhere/notify", content="order_id=x&md5sig=y",
                              headers={"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(bad.status_code, 400)


class BillingAdminTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "m.db")
        self.addCleanup(audit.configure, None)
        catalog.default_plan(self.store)
        self.store.save_plan({"id": "plus", "name": "Plus", "price_lkr": 990, "billing_interval": "month",
                              "limits": PLUS, "active": True, "is_default": False, "sort": 1})
        auth = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN)
        app = admin_app(auth=auth, store=self.store, user_admin=FakeSupabase(self.store))
        self.manager = FakeManager()
        app.state.plans._billing = BillingService(self.store, CFG, self.manager)
        self.billing = app.state.plans._billing
        self.client = TestClient(app, client=("10.0.0.5", 1))
        self.h = admin_token(BOSS)
        order = self.billing.checkout(ANNA, "plus", CUSTOMER)["order_id"]
        self.billing.notify(notification(order, message_type="AUTHORIZATION_SUCCESS", subscription_id="88"))
        self.order = order

    def test_invoices_events_revenue_and_refund(self) -> None:
        invoices = self.client.get("/admin/v1/billing/invoices", headers=self.h).json()
        self.assertEqual([(i["id"], i["status"]) for i in invoices], [(self.order, "paid")])
        events = self.client.get("/admin/v1/billing/events", params={"order_id": self.order}, headers=self.h).json()
        self.assertTrue(events[0]["outcome"].startswith("paid"))
        summary = self.client.get("/admin/v1/billing/summary", headers=self.h).json()
        self.assertEqual(summary["revenue"]["last_30_days"], {"LKR": 990.0})
        detail = self.client.get(f"/admin/v1/users/{ANNA}", headers=self.h).json()
        self.assertEqual(detail["invoices"][0]["id"], self.order)
        r = self.client.post(f"/admin/v1/billing/invoices/{self.order}/refund",
                             json={"reason": "asked within 7 days", "end_subscription": True}, headers=self.h).json()
        self.assertEqual(r["invoice"]["status"], "refunded")
        self.assertIn("PayHere dashboard", r["notes"][0])
        self.assertEqual(self.manager.cancelled, ["88"])                          # renewals stopped at PayHere too
        self.assertEqual(DailyLimits(lambda: self.store).summary(ANNA)["id"], "free")
        again = self.client.post(f"/admin/v1/billing/invoices/{self.order}/refund", json={"reason": "again"},
                                 headers=self.h)
        self.assertEqual(again.status_code, 409)

    def test_an_admin_cancel_that_payhere_refuses_says_so(self) -> None:
        self.manager.fail = True
        sub = self.store.subscription_by_gateway("payhere", "88")
        r = self.client.post(f"/admin/v1/users/{ANNA}/subscriptions/{sub['id']}/cancel", json={"reason": "abuse"},
                             headers=self.h).json()
        self.assertTrue(any("NOT cancelled" in n and "PayHere dashboard" in n for n in r["notes"]))

    def test_setup_reports_payments(self) -> None:
        r = self.client.get("/admin/v1/setup", headers=self.h).json()
        self.assertEqual(r["payments"]["gateway"], "payhere")
        self.assertIn("problems", r["payments"])


if __name__ == "__main__":
    unittest.main()
