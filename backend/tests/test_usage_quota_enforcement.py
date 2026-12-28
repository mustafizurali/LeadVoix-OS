from datetime import datetime, timedelta, timezone
import os
from unittest.mock import MagicMock, patch

from backend.app.api.voice import verify_twilio_signature
from backend.app.main import app
from backend.app.models.agent_call import AgentCall
from backend.app.models.organization import Organization
from backend.app.models.subscription import Subscription
from backend.app.services.subscription import (
    enforce_call_minute_limit,
    get_organization_usage,
    lock_organization_for_quota,
)
from backend.app.services.twilio_voice_provider import TwilioVoiceProvider
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class UsageQuotaEnforcementTests(P0TenantTestBase):
    def setUp(self):
        super().setUp()
        app.dependency_overrides[verify_twilio_signature] = lambda: True

    def tearDown(self):
        app.dependency_overrides.pop(verify_twilio_signature, None)
        super().tearDown()

    def _set_org_plan(
        self,
        org: Organization,
        plan: str,
        *,
        trial_started_at=None,
        trial_ends_at=None,
    ):
        org.plan = plan
        org.trial_started_at = trial_started_at
        org.trial_ends_at = trial_ends_at
        self.db.commit()
        self.db.refresh(org)

    def _add_call(
        self,
        org_id: int,
        agent_id: int,
        *,
        status: str = "completed",
        duration=60,
        created_at=None,
        started_at=None,
        provider_call_id=None,
        direction: str = "outbound",
    ) -> AgentCall:
        call = AgentCall(
            organization_id=org_id,
            agent_id=agent_id,
            caller_phone="+14155550199",
            direction=direction,
            status=status,
            duration=duration,
            started_at=started_at,
            provider_call_id=provider_call_id,
        )
        if created_at is not None:
            call.created_at = created_at
        self.db.add(call)
        self.db.commit()
        self.db.refresh(call)
        return call

    def test_free_trial_7_day_expiry_blocks_outbound_and_inbound(self):
        now = datetime.now(timezone.utc)
        self._set_org_plan(
            self.org_a,
            "free",
            trial_started_at=now - timedelta(days=8),
            trial_ends_at=now - timedelta(days=1),
        )
        agent_a = self.create_agent(self.org_a.id, name="Trial Agent")
        agent_a.is_active = True
        agent_a.twilio_phone_number = "+14155550100"
        agent_a.twilio_phone_number_normalized = "+14155550100"
        self.db.commit()

        pending_call = self._add_call(self.org_a.id, agent_a.id, status="pending", duration=None)
        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            out_res = self.client.post(
                f"/agents/{agent_a.id}/calls/{pending_call.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(out_res.status_code, 403)
        self.assertIn("trial has expired", out_res.json()["detail"].lower())

        in_res = self.client.post(
            "/voice/twilio/answer",
            data={"CallSid": "CA_TRIAL_EXP", "To": "+14155550100", "From": "+14155550122"},
        )
        self.assertEqual(in_res.status_code, 200)
        self.assertIn("<Hangup", in_res.text)
        self.assertIn("temporarily unavailable", in_res.text.lower())

        # No inbound AgentCall created when blocked
        self.assertIsNone(
            self.db.query(AgentCall).filter(AgentCall.provider_call_id == "CA_TRIAL_EXP").first()
        )

    def test_free_trial_30_lifetime_minutes_does_not_reset_across_months(self):
        now = datetime.now(timezone.utc)
        self._set_org_plan(
            self.org_a,
            "free",
            trial_started_at=now - timedelta(days=2),
            trial_ends_at=now + timedelta(days=5),
        )
        agent_a = self.create_agent(self.org_a.id, name="Lifetime Trial Agent")
        # 30 minutes (1800s) from 45 days ago MUST still count toward lifetime trial cap
        self._add_call(
            self.org_a.id,
            agent_a.id,
            status="completed",
            duration=1800,
            created_at=now - timedelta(days=45),
        )
        pending_call = self._add_call(self.org_a.id, agent_a.id, status="pending", duration=None)

        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["seconds_used"], 1800)
        self.assertEqual(usage["remaining_seconds"], 0)
        self.assertIsNone(usage["period_start"])

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            res = self.client.post(
                f"/agents/{agent_a.id}/calls/{pending_call.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(res.status_code, 403)
        self.assertIn("lifetime trial", res.json()["detail"].lower())

    def test_starter_billing_cycle_rollover_and_integer_seconds_boundaries(self):
        now = datetime.now(timezone.utc)
        cycle_start = now - timedelta(days=10)
        cycle_end = now + timedelta(days=20)
        sub = Subscription(
            organization_id=self.org_a.id,
            provider="razorpay",
            provider_subscription_id="sub_starter_cycle_1",
            plan="starter",
            status="active",
            current_period_start=cycle_start,
            current_period_end=cycle_end,
        )
        self.db.add(sub)
        self.db.commit()

        agent_a = self.create_agent(self.org_a.id, name="Starter Agent")

        # Previous cycle call (before current_period_start) MUST NOT count
        self._add_call(
            self.org_a.id,
            agent_a.id,
            status="completed",
            duration=18000,
            created_at=cycle_start - timedelta(days=2),
        )
        # Current cycle: 17999s (299m 59s) -> BELOW quota (must NOT round up to 300.0 and block!)
        self._add_call(
            self.org_a.id,
            agent_a.id,
            status="completed",
            duration=17999,
            created_at=cycle_start + timedelta(days=1),
        )
        pending_1 = self._add_call(self.org_a.id, agent_a.id, status="pending", duration=None)

        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["seconds_used"], 17999)
        self.assertEqual(usage["remaining_seconds"], 1)
        remaining = enforce_call_minute_limit(self.db, self.org_a.id)
        self.assertEqual(remaining, 1)

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            ok_res = self.client.post(
                f"/agents/{agent_a.id}/calls/{pending_1.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(ok_res.status_code, 200)

        # Complete that call with 1s -> exactly at 18000s -> MUST block
        pending_1.status = "completed"
        pending_1.duration = 1
        self.db.commit()

        pending_2 = self._add_call(self.org_a.id, agent_a.id, status="pending", duration=None)
        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            at_res = self.client.post(
                f"/agents/{agent_a.id}/calls/{pending_2.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(at_res.status_code, 403)

    def test_failed_and_incomplete_calls_excluded_from_billable_seconds(self):
        agent_a = self.create_agent(self.org_a.id, name="Status Filter Agent")
        for non_billable_status in ("failed", "busy", "no-answer", "canceled", "queued"):
            self._add_call(
                self.org_a.id,
                agent_a.id,
                status=non_billable_status,
                duration=3600,
            )
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=None)
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=0)
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=120)

        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["seconds_used"], 120)

    def test_concurrent_in_flight_call_prevents_overshoot_and_lock_used_on_postgres(self):
        now = datetime.now(timezone.utc)
        agent_a = self.create_agent(self.org_a.id, name="Concurrency Agent")
        # Org A is on starter (18000s). 17940s completed + 65s in-flight => 18005s >= 18000s
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=17940)
        self._add_call(
            self.org_a.id,
            agent_a.id,
            status="in-progress",
            duration=None,
            started_at=now - timedelta(seconds=65),
        )
        pending_call = self._add_call(self.org_a.id, agent_a.id, status="pending", duration=None)

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            res = self.client.post(
                f"/agents/{agent_a.id}/calls/{pending_call.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(res.status_code, 403)

        # Verify lock_organization_for_quota invokes with_for_update() on PostgreSQL dialect
        mock_db = MagicMock()
        mock_db.get_bind.return_value.dialect.name = "postgresql"
        mock_query = mock_db.query.return_value.filter.return_value
        mock_query.with_for_update.return_value.first.return_value = self.org_a
        lock_organization_for_quota(mock_db, self.org_a.id)
        mock_query.with_for_update.assert_called_once()

    def test_inbound_call_under_quota_allowed_and_over_quota_blocked_gracefully(self):
        agent_a = self.create_agent(self.org_a.id, name="Inbound Quota Agent")
        agent_a.is_active = True
        agent_a.twilio_phone_number = "+14155550200"
        agent_a.twilio_phone_number_normalized = "+14155550200"
        self.db.commit()

        # Under quota -> allowed
        ok_in = self.client.post(
            "/voice/twilio/answer",
            data={"CallSid": "CA_IN_OK", "To": "+14155550200", "From": "+14155550133"},
        )
        self.assertEqual(ok_in.status_code, 200)
        self.assertIn("<Gather", ok_in.text)

        # Exhaust quota (18000s completed)
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=18000)

        blocked_in = self.client.post(
            "/voice/twilio/answer",
            data={"CallSid": "CA_IN_BLOCKED", "To": "+14155550200", "From": "+14155550144"},
        )
        self.assertEqual(blocked_in.status_code, 200)
        self.assertIn("<Hangup", blocked_in.text)
        self.assertNotIn("<Gather", blocked_in.text)

        # Org B remains completely unaffected by Org A exhausting quota
        agent_b = self.create_agent(self.org_b.id, name="Org B Agent")
        agent_b.is_active = True
        agent_b.twilio_phone_number = "+14155550300"
        agent_b.twilio_phone_number_normalized = "+14155550300"
        self.db.commit()

        org_b_in = self.client.post(
            "/voice/twilio/answer",
            data={"CallSid": "CA_ORG_B_OK", "To": "+14155550300", "From": "+14155550155"},
        )
        self.assertEqual(org_b_in.status_code, 200)
        self.assertIn("<Gather", org_b_in.text)

    def test_duplicate_terminal_callback_does_not_overwrite_or_double_count_duration(self):
        agent_a = self.create_agent(self.org_a.id, name="Webhook Agent")
        call = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="in-progress",
            duration=None,
            provider_call_id="CA_DUP_1",
            started_at=datetime.now(timezone.utc) - timedelta(seconds=90),
        )

        with patch("backend.app.api.voice.run_worker_cycle"):
            cb_1 = self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call.id}",
                data={"CallSid": "CA_DUP_1", "CallStatus": "completed", "CallDuration": "95"},
            )
            self.assertEqual(cb_1.status_code, 200)
            self.assertEqual(cb_1.json()["duration"], 95)

            cb_2 = self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call.id}",
                data={"CallSid": "CA_DUP_1", "CallStatus": "completed", "CallDuration": "999"},
            )
            self.assertEqual(cb_2.status_code, 200)
            self.assertEqual(cb_2.json()["duration"], 95)

        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["seconds_used"], 95)

    def test_twilio_voice_provider_forwards_time_limit(self):
        mock_call = MagicMock(sid="CA_TL_1", status="queued")
        with patch("backend.app.services.twilio_voice_provider.Client") as mock_client_cls:
            mock_client_cls.return_value.calls.create.return_value = mock_call
            with patch("backend.app.services.twilio_voice_provider.settings") as mock_settings:
                mock_settings.TWILIO_ACCOUNT_SID = "AC_test"
                mock_settings.TWILIO_AUTH_TOKEN = "token_test"
                mock_settings.TWILIO_PHONE_NUMBER = "+14155550999"
                mock_settings.BACKEND_BASE_URL = "https://api.example.com"
                provider = TwilioVoiceProvider()
                provider.initiate_call(
                    to_number="+14155550111",
                    from_number="+14155550999",
                    agent_id=1,
                    call_id=2,
                    time_limit=120,
                )
        _, kwargs = mock_client_cls.return_value.calls.create.call_args
        self.assertEqual(kwargs.get("time_limit"), 120)
