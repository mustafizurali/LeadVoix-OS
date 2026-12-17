from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from unittest.mock import patch

from backend.app.models.agent_call import AgentCall
from backend.app.models.subscription import Subscription
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class BillingAndSubscriptionTests(P0TenantTestBase):
    @staticmethod
    def _sign_webhook(raw_body: bytes, secret: str) -> str:
        return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()

    def test_create_activate_charge_duplicate_fail_cancel_and_webhook_signatures(self):
        secret = "test_razorpay_webhook_secret"

        # Unauthorized member & unauthenticated rejected
        self.assertEqual(self.client.post("/subscriptions/create?plan=growth").status_code, 401)
        self.assertEqual(
            self.client.post("/subscriptions/create?plan=growth", headers=self.headers_a).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/subscriptions/cancel", headers=self.headers_a).status_code,
            403,
        )

        # Admin creates subscription with mocked Razorpay response
        with patch(
            "backend.app.api.subscription.create_razorpay_subscription",
            return_value={"id": "sub_rzp_1001", "status": "created"},
        ):
            create_res = self.client.post("/subscriptions/create?plan=growth", headers=self.headers_a_admin)
        self.assertEqual(create_res.status_code, 200)
        self.assertEqual(create_res.json()["razorpay_subscription_id"], "sub_rzp_1001")

        # Invalid webhook signature rejected (403)
        activation_payload = json.dumps(
            {
                "event": "subscription.activated",
                "payload": {
                    "subscription": {
                        "entity": {
                            "id": "sub_rzp_1001",
                            "current_start": int(datetime.now(timezone.utc).timestamp()),
                            "current_end": int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp()),
                        }
                    }
                },
            }
        ).encode("utf-8")

        with patch.dict(os.environ, {"RAZORPAY_WEBHOOK_SECRET": secret}, clear=False):
            bad_sig = self.client.post(
                "/subscriptions/webhook",
                content=activation_payload,
                headers={"X-Razorpay-Signature": "invalid-signature", "Content-Type": "application/json"},
            )
            self.assertEqual(bad_sig.status_code, 403)

            # Valid activation webhook
            good_sig = self._sign_webhook(activation_payload, secret)
            act_res = self.client.post(
                "/subscriptions/webhook",
                content=activation_payload,
                headers={"X-Razorpay-Signature": good_sig, "Content-Type": "application/json"},
            )
            self.assertEqual(act_res.status_code, 200)
            self.assertEqual(act_res.json()["subscription_status"], "active")

            # Duplicate activation webhook is safely idempotent
            dup_res = self.client.post(
                "/subscriptions/webhook",
                content=activation_payload,
                headers={"X-Razorpay-Signature": good_sig, "Content-Type": "application/json"},
            )
            self.assertEqual(dup_res.status_code, 200)
            self.assertEqual(dup_res.json()["status"], "duplicate")

            # Payment failure marks subscription past_due
            fail_payload = json.dumps(
                {
                    "event": "payment.failed",
                    "payload": {"payment": {"entity": {"subscription_id": "sub_rzp_1001"}}},
                }
            ).encode("utf-8")
            fail_res = self.client.post(
                "/subscriptions/webhook",
                content=fail_payload,
                headers={
                    "X-Razorpay-Signature": self._sign_webhook(fail_payload, secret),
                    "Content-Type": "application/json",
                },
            )
            self.assertEqual(fail_res.status_code, 200)
            self.assertEqual(fail_res.json()["subscription_status"], "past_due")

            # Payment captured restores active
            cap_payload = json.dumps(
                {
                    "event": "payment.captured",
                    "payload": {"payment": {"entity": {"subscription_id": "sub_rzp_1001"}}},
                }
            ).encode("utf-8")
            cap_res = self.client.post(
                "/subscriptions/webhook",
                content=cap_payload,
                headers={
                    "X-Razorpay-Signature": self._sign_webhook(cap_payload, secret),
                    "Content-Type": "application/json",
                },
            )
            self.assertEqual(cap_res.status_code, 200)
            self.assertEqual(cap_res.json()["subscription_status"], "active")

        # Cancel subscription (mocked Razorpay cancel)
        with patch(
            "backend.app.api.subscription.cancel_razorpay_subscription",
            return_value={"id": "sub_rzp_1001", "status": "active"},
        ):
            cancel_res = self.client.post(
                "/subscriptions/cancel",
                json={"cancel_at_period_end": True},
                headers=self.headers_a_admin,
            )
        self.assertEqual(cancel_res.status_code, 200)
        self.assertTrue(cancel_res.json()["cancel_at_period_end"])

    def test_cross_tenant_billing_isolation_and_unassigned_user_guard(self):
        sub_a = Subscription(
            organization_id=self.org_a.id,
            provider="razorpay",
            provider_subscription_id="sub_org_a_only",
            plan="scale",
            status="active",
        )
        self.db.add(sub_a)
        self.db.commit()

        res_a = self.client.get("/subscriptions/current", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual(res_a.json()["plan"], "scale")

        res_b = self.client.get("/subscriptions/current", headers=self.headers_b)
        self.assertEqual(res_b.status_code, 200)
        self.assertEqual(res_b.json()["plan"], "starter")
        self.assertIsNone(res_b.json()["subscription"])

        hist_b = self.client.get("/subscriptions/history", headers=self.headers_b)
        self.assertEqual(hist_b.status_code, 200)
        self.assertEqual(hist_b.json(), [])

        self.assertEqual(self.client.get("/subscriptions/current", headers=self.headers_no_org).status_code, 400)
        self.assertEqual(self.client.get("/subscriptions/history", headers=self.headers_no_org).status_code, 400)

    def test_usage_limits_and_expired_subscription_enforcement(self):
        # org_a starts on 'starter' (1 active agent, 300 min/month)
        agent_1 = self.create_agent(self.org_a.id, name="First Agent")

        # 2nd agent blocked by starter plan limit
        over_agent_res = self.client.post(
            "/agents",
            json={"name": "Second Agent", "voice": "alloy", "language": "en"},
            headers=self.headers_a,
        )
        self.assertEqual(over_agent_res.status_code, 403)

        # Exceeding 300 minutes (18000s) blocks call initiation
        call_1 = AgentCall(
            organization_id=self.org_a.id,
            agent_id=agent_1.id,
            caller_phone="+14155550111",
            status="completed",
            duration=18000,
        )
        call_2 = AgentCall(
            organization_id=self.org_a.id,
            agent_id=agent_1.id,
            caller_phone="+14155550111",
            status="pending",
        )
        self.db.add_all([call_1, call_2])
        self.db.commit()
        self.db.refresh(call_2)

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            over_min_res = self.client.post(
                f"/agents/{agent_1.id}/calls/{call_2.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(over_min_res.status_code, 403)

        # Expired subscription blocks call initiation
        expired_sub = Subscription(
            organization_id=self.org_a.id,
            provider="razorpay",
            provider_subscription_id="sub_expired_1",
            plan="scale",
            status="active",
            current_period_end=datetime.now(timezone.utc) - timedelta(days=1),
        )
        self.db.add(expired_sub)
        self.db.commit()

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            exp_res = self.client.post(
                f"/agents/{agent_1.id}/calls/{call_2.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(exp_res.status_code, 403)
