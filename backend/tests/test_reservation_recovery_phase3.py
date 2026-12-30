from datetime import datetime, timedelta, timezone
import os
from unittest.mock import patch

from backend.app.api.voice import verify_twilio_signature
from backend.app.main import app
from backend.app.models.agent_call import AgentCall
from backend.app.services.subscription import (
    DEFAULT_OUTBOUND_RESERVATION_SECONDS,
    get_organization_usage,
    reconcile_stale_call_reservations,
)
from backend.app.services.voice_call import initiate_voice_call
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class ReservationRecoveryPhase3Tests(P0TenantTestBase):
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
        reservation_expires_at=None,
        provider_call_id=None,
        started_at=None,
    ) -> AgentCall:
        call = AgentCall(
            organization_id=org_id,
            agent_id=agent_id,
            caller_phone="+14155550199",
            direction="outbound",
            status=status,
            duration=duration,
            reserved_seconds=reserved_seconds,
            reservation_expires_at=reservation_expires_at,
            provider_call_id=provider_call_id,
            started_at=started_at,
        )
        self.db.add(call)
        self.db.commit()
        self.db.refresh(call)
        return call

    def test_time_limit_matches_exact_reserved_seconds_not_full_remaining_quota(self):
        agent_a = self.create_agent(self.org_a.id, name="TimeLimit Agent")
        # 1800s remaining, reservation cap = 60s -> time_limit MUST be 60, NOT 1800!
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=16200)
        call = self._add_call(self.org_a.id, agent_a.id, status="pending")
        seen = {}

        def fake_provider(**kwargs):
            seen["time_limit"] = kwargs.get("time_limit")
            return {
                "provider_call_id": "CA_TL_EXACT",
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
                side_effect=fake_provider,
            ),
        ):
            res = self.client.post(
                f"/agents/{agent_a.id}/calls/{call.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )

        self.assertEqual(res.status_code, 200)
        self.db.expire_all()
        persisted = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(seen["time_limit"], DEFAULT_OUTBOUND_RESERVATION_SECONDS)
        self.assertEqual(persisted.reserved_seconds, DEFAULT_OUTBOUND_RESERVATION_SECONDS)
        self.assertLessEqual(seen["time_limit"], persisted.reserved_seconds)

    def test_insufficient_quota_prevents_provider_initiation(self):
        agent_a = self.create_agent(self.org_a.id, name="Zero Quota Agent")
        self._add_call(self.org_a.id, agent_a.id, status="completed", duration=18000)
        call = self._add_call(self.org_a.id, agent_a.id, status="pending")

        with (
            patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False),
            patch(
                "backend.app.services.mock_voice_provider.MockVoiceProvider.initiate_call"
            ) as mock_init,
        ):
            res = self.client.post(
                f"/agents/{agent_a.id}/calls/{call.id}/initiate?to_number=%2B14155550111",
                headers=self.headers_a,
            )

        self.assertEqual(res.status_code, 403)
        mock_init.assert_not_called()

    def test_early_in_progress_callback_not_regressed_by_phase3(self):
        agent_a = self.create_agent(self.org_a.id, name="Early Active Agent")
        call = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="initiating",
            reserved_seconds=60,
        )

        def fake_provider(**kwargs):
            # Simulate early Twilio webhook arriving before Phase 3 commits
            cb = self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call.id}",
                data={"CallSid": "CA_EARLY_ACT", "CallStatus": "in-progress"},
            )
            self.assertEqual(cb.status_code, 200)
            return {
                "provider_call_id": "CA_EARLY_ACT",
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
                side_effect=fake_provider,
            ),
        ):
            updated = initiate_voice_call(
                self.db,
                agent_a,
                call,
                to_number="+14155550111",
                from_number="+14155550999",
                time_limit=60,
            )

        self.assertEqual(updated.status, "in-progress")
        self.assertEqual(updated.provider_call_id, "CA_EARLY_ACT")

    def test_early_terminal_callback_not_regressed_by_phase3_and_clears_reservation(self):
        agent_a = self.create_agent(self.org_a.id, name="Early Term Agent")
        call = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="initiating",
            reserved_seconds=60,
        )

        def fake_provider(**kwargs):
            with patch("backend.app.api.voice.run_worker_cycle"):
                cb = self.client.post(
                    f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call.id}",
                    data={
                        "CallSid": "CA_EARLY_TERM",
                        "CallStatus": "completed",
                        "CallDuration": "33",
                    },
                )
            self.assertEqual(cb.status_code, 200)
            return {
                "provider_call_id": "CA_EARLY_TERM",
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
                side_effect=fake_provider,
            ),
        ):
            updated = initiate_voice_call(
                self.db,
                agent_a,
                call,
                to_number="+14155550111",
                from_number="+14155550999",
                time_limit=60,
            )

        self.assertEqual(updated.status, "completed")
        self.assertEqual(updated.duration, 33)
        self.assertEqual(updated.reserved_seconds, 0)
        self.assertEqual(updated.provider_call_id, "CA_EARLY_TERM")

    def test_duplicate_and_out_of_order_callbacks_preserve_terminal_state(self):
        agent_a = self.create_agent(self.org_a.id, name="OOO Agent")
        call = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="in-progress",
            provider_call_id="CA_OOO_1",
            reserved_seconds=60,
        )

        with patch("backend.app.api.voice.run_worker_cycle"):
            self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call.id}",
                data={"CallSid": "CA_OOO_1", "CallStatus": "completed", "CallDuration": "45"},
            )
            stale = self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call.id}",
                data={"CallSid": "CA_OOO_1", "CallStatus": "ringing"},
            )
            dup = self.client.post(
                f"/voice/twilio/status-callback?agent_id={agent_a.id}&call_id={call.id}",
                data={"CallSid": "CA_OOO_1", "CallStatus": "completed", "CallDuration": "999"},
            )

        self.assertEqual(stale.json()["status"], "ignored")
        self.assertEqual(dup.json()["duration"], 45)
        self.db.expire_all()
        final = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(final.status, "completed")
        self.assertEqual(final.duration, 45)
        self.assertEqual(final.reserved_seconds, 0)

    def test_worker_crash_stale_reservation_deferred_when_indeterminate(self):
        agent_a = self.create_agent(self.org_a.id, name="Crash Agent")
        stale_call = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="initiating",
            provider_call_id=None,
            reserved_seconds=60,
            reservation_expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        )

        # Without provider lookup (or lookup returns None), MUST NOT blindly release!
        counts = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            lookup_provider_call=None,
        )
        self.assertEqual(counts["deferred_indeterminate"], 1)
        self.db.expire_all()
        persisted = self.db.query(AgentCall).filter(AgentCall.id == stale_call.id).first()
        self.assertEqual(persisted.status, "initiating")
        self.assertEqual(persisted.reserved_seconds, 60)

    def test_stale_recovery_when_provider_call_exists_active_and_terminal(self):
        agent_a = self.create_agent(self.org_a.id, name="Reconcile Exists Agent")
        active_stale = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="initiating",
            provider_call_id=None,
            reserved_seconds=60,
            reservation_expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        )
        done_stale = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="initiating",
            provider_call_id=None,
            reserved_seconds=60,
            reservation_expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        )

        def lookup(call):
            if call.id == active_stale.id:
                return {"provider_call_id": "CA_STALE_ACT", "status": "in-progress"}
            return {"provider_call_id": "CA_STALE_DONE", "status": "completed", "duration": 51}

        counts = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            lookup_provider_call=lookup,
        )
        self.assertEqual(counts["reconciled_active"], 1)
        self.assertEqual(counts["reconciled_terminal"], 1)

        self.db.expire_all()
        act = self.db.query(AgentCall).filter(AgentCall.id == active_stale.id).first()
        done = self.db.query(AgentCall).filter(AgentCall.id == done_stale.id).first()
        self.assertEqual(act.status, "in-progress")
        self.assertEqual(act.provider_call_id, "CA_STALE_ACT")
        self.assertEqual(act.reserved_seconds, 60)  # Active hold preserved!
        self.assertEqual(done.status, "completed")
        self.assertEqual(done.duration, 51)
        self.assertEqual(done.reserved_seconds, 0)

    def test_stale_recovery_not_found_and_repeated_reconciliation_idempotent(self):
        agent_a = self.create_agent(self.org_a.id, name="NotFound Agent")
        stale_call = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="initiating",
            provider_call_id=None,
            reserved_seconds=60,
            reservation_expires_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        )

        first = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            lookup_provider_call=lambda _c: {"status": "not_found"},
        )
        second = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            lookup_provider_call=lambda _c: {"status": "not_found"},
        )

        self.assertEqual(first["released_not_created"], 1)
        self.assertEqual(second["checked"], 0)
        self.assertEqual(second["released_not_created"], 0)

        self.db.expire_all()
        persisted = self.db.query(AgentCall).filter(AgentCall.id == stale_call.id).first()
        self.assertEqual(persisted.status, "failed")
        self.assertEqual(persisted.reserved_seconds, 0)
        usage = get_organization_usage(self.db, self.org_a.id)
        self.assertEqual(usage["reserved_seconds"], 0)
