from datetime import datetime, timedelta, timezone
import os
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from backend.app.api.voice import verify_twilio_signature
from backend.app.main import app
from backend.app.models.agent_call import AgentCall
from backend.app.services.subscription import (
    DEFAULT_OUTBOUND_RESERVATION_SECONDS,
    get_organization_usage,
    lock_organization_for_quota,
    reserve_call_quota,
)
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class QuotaReservationPhase2Tests(P0TenantTestBase):
    def setUp(self):
        super().setUp()
        app.dependency_overrides[verify_twilio_signature] = lambda: True

    def tearDown(self):
        app.dependency_overrides.pop(verify_twilio_signature, None)
        super().tearDown()

    def _add_call(
        self,
        org_id: int,
        agent_id: int,
        *,
        status: str = "pending",
        duration=None,
        reserved_seconds: int = 0,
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
            reserved_seconds=reserved_seconds,
            started_at=started_at,
            provider_call_id=provider_call_id,
        )
        self.db.add(call)
        self.db.commit()
        self.db.refresh(call)
        return call

    def test_two_outbound_requests_at_quota_boundary_prevent_oversubscription(self):
        agent_a = self.create_agent(self.org_a.id, name="Boundary Agent")
        # Starter = 18000s. Leave exactly 45s remaining.
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=17955)
        call_1 = self._add_call(self.org_a.id, agent_a.id, status="pending")
        call_2 = self._add_call(self.org_a.id, agent_a.id, status="pending")

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            res_1 = self.client.post(
                f"/agents/{agent_a.id}/calls/{call_1.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
            self.assertEqual(res_1.status_code, 200)

            res_2 = self.client.post(
                f"/agents/{agent_a.id}/calls/{call_2.id}/initiate?to_number=%2B14155550112",
                headers=self.headers_a,
            )
            self.assertEqual(res_2.status_code, 403)

        self.db.refresh(call_1)
        self.assertEqual(call_1.reserved_seconds, 45)

    def test_queued_calls_without_started_at_still_reserve_quota(self):
        agent_a = self.create_agent(self.org_a.id, name="Queued Agent")
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=17940)
        # Queued call with NO started_at holds 60s -> 17940 + 60 = 18000s
        self._add_call(
            self.org_a.id,
            agent_a.id,
            status="queued",
            duration=None,
            reserved_seconds=60,
            started_at=None,
        )
        next_call = self._add_call(self.org_a.id, agent_a.id, status="pending")

        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["reserved_seconds"], 60)
        self.assertEqual(usage["remaining_seconds"], 0)

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            res = self.client.post(
                f"/agents/{agent_a.id}/calls/{next_call.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(res.status_code, 403)

    def test_phase1_commits_reservation_before_provider_call_runs(self):
        agent_a = self.create_agent(self.org_a.id, name="Two-Phase Agent")
        call_1 = self._add_call(self.org_a.id, agent_a.id, status="pending")
        observed = {}

        def fake_provider_initiate(**kwargs):
            # Inside Phase 2 (provider call), Phase 1 reservation must ALREADY be committed & visible.
            self.db.expire_all()
            persisted = self.db.query(AgentCall).filter(AgentCall.id == call_1.id).first()
            observed["status_during_call"] = persisted.status
            observed["reserved_during_call"] = persisted.reserved_seconds
            return {
                "provider_call_id": "CA_TWO_PHASE_1",
                "status": "queued",
                "to_number": kwargs["to_number"],
                "from_number": kwargs["from_number"],
                "agent_id": kwargs["agent_id"],
                "call_id": kwargs["call_id"],
            }

        with (
            patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False),
            patch(
                "backend.app.services.mock_voice_provider.MockVoiceProvider.initiate_call",
                side_effect=fake_provider_initiate,
            ),
        ):
            res = self.client.post(
                f"/agents/{agent_a.id}/calls/{call_1.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(observed["status_during_call"], "initiating")
        self.assertEqual(observed["reserved_during_call"], DEFAULT_OUTBOUND_RESERVATION_SECONDS)
        self.db.expire_all()
        final_call = self.db.query(AgentCall).filter(AgentCall.id == call_1.id).first()
        self.assertEqual(final_call.provider_call_id, "CA_TWO_PHASE_1")
        self.assertEqual(final_call.status, "queued")
        self.assertEqual(final_call.reserved_seconds, DEFAULT_OUTBOUND_RESERVATION_SECONDS)

    def test_provider_failure_releases_reservation_and_marks_failed(self):
        agent_a = self.create_agent(self.org_a.id, name="Failure Agent")
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=17940)
        call_1 = self._add_call(self.org_a.id, agent_a.id, status="pending")

        with (
            patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False),
            patch(
                "backend.app.services.mock_voice_provider.MockVoiceProvider.initiate_call",
                side_effect=RuntimeError("Twilio timeout"),
            ),
        ):
            res = self.client.post(
                f"/agents/{agent_a.id}/calls/{call_1.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )

        self.assertEqual(res.status_code, 502)
        self.db.expire_all()
        failed_call = self.db.query(AgentCall).filter(AgentCall.id == call_1.id).first()
        self.assertEqual(failed_call.status, "failed")
        self.assertEqual(failed_call.reserved_seconds, 0)

        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["reserved_seconds"], 0)
        self.assertEqual(usage["remaining_seconds"], 60)

    def test_duplicate_initiation_and_terminal_callback_reconciliation(self):
        agent_a = self.create_agent(self.org_a.id, name="Idempotent Agent")
        call_1 = self._add_call(self.org_a.id, agent_a.id, status="pending")

        # First reservation succeeds
        hold = reserve_call_quota(self.db, call_1, self.org_a.id)
        self.assertEqual(hold, DEFAULT_OUTBOUND_RESERVATION_SECONDS)

        # Retry reservation while initiating -> HTTP 409
        with self.assertRaises(HTTPException) as ctx:
            reserve_call_quota(self.db, call_1, self.org_a.id)
        self.assertEqual(ctx.exception.status_code, 409)

        # Transition to completed via Twilio callback -> reconciles reservation to 0
        call_1.provider_call_id = "CA_RECON_1"
        call_1.status = "in-progress"
        call_1.started_at = datetime.now(timezone.utc) - timedelta(seconds=42)
        self.db.commit()

        with patch("backend.app.api.voice.run_worker_cycle"):
            cb_1 = self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call_1.id}",
                data={"CallSid": "CA_RECON_1", "CallStatus": "completed", "CallDuration": "42"},
            )
            cb_2 = self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call_1.id}",
                data={"CallSid": "CA_RECON_1", "CallStatus": "completed", "CallDuration": "42"},
            )
        self.assertEqual(cb_1.status_code, 200)
        self.assertEqual(cb_2.status_code, 200)

        self.db.expire_all()
        reconciled = self.db.query(AgentCall).filter(AgentCall.id == call_1.id).first()
        self.assertEqual(reconciled.reserved_seconds, 0)
        self.assertEqual(reconciled.duration, 42)
        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["seconds_used"], 42)
        self.assertEqual(usage["reserved_seconds"], 0)

    def test_postgres_lock_enforced_and_missing_dialect_fails_loudly(self):
        pg_db = MagicMock()
        pg_db.get_bind.return_value.dialect.name = "postgresql"
        pg_query = pg_db.query.return_value.filter.return_value
        pg_query.with_for_update.return_value.first.return_value = self.org_a

        lock_organization_for_quota(pg_db, self.org_a.id)
        pg_query.with_for_update.assert_called_once()

        broken_db = MagicMock()
        broken_db.get_bind.return_value = None
        with self.assertRaises(RuntimeError):
            lock_organization_for_quota(broken_db, self.org_a.id)

    def test_inbound_and_outbound_share_reservation_quota(self):
        agent_a = self.create_agent(self.org_a.id, name="Shared Quota Agent")
        agent_a.is_active = True
        agent_a.twilio_phone_number = "+14155550400"
        agent_a.twilio_phone_number_normalized = "+14155550400"
        self.db.commit()

        # Leave 50s remaining on Starter
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=17950)
        outbound_call = self._add_call(self.org_a.id, agent_a.id, status="pending")

        # Outbound reserves the remaining 50s
        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            out_res = self.client.post(
                f"/agents/{agent_a.id}/calls/{outbound_call.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )
        self.assertEqual(out_res.status_code, 200)

        # Inbound immediately sees 0s remaining and responds gracefully with Hangup
        in_res = self.client.post(
            "/voice/twilio/answer",
            data={"CallSid": "CA_SHARED_BLOCK", "To": "+14155550400", "From": "+14155550188"},
        )
        self.assertEqual(in_res.status_code, 200)
        self.assertIn("<Hangup", in_res.text)
        self.assertNotIn("<Gather", in_res.text)
