from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from twilio.base.exceptions import TwilioRestException

from backend.app.api.voice import verify_twilio_signature
from backend.app.main import app
from backend.app.models.agent_call import AgentCall
from backend.app.services.subscription import (
    reconcile_stale_call_reservations,
    reserve_call_quota,
)
from backend.app.services.twilio_reservation_recovery import (
    build_twilio_lookup_adapter,
    lookup_twilio_call_for_reconciliation,
)
from backend.app.workers.call_worker import CallProcessingWorker
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class TwilioReservationRecoveryPhase4Tests(P0TenantTestBase):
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
        status: str = "initiating",
        provider_call_id=None,
        correlation_id=None,
        reserved_seconds: int = 60,
        reservation_expires_at=None,
        duration=None,
    ) -> AgentCall:
        call = AgentCall(
            organization_id=org_id,
            agent_id=agent_id,
            caller_phone="+14155550199",
            direction="outbound",
            status=status,
            provider_call_id=provider_call_id,
            correlation_id=correlation_id,
            reserved_seconds=reserved_seconds,
            reservation_expires_at=reservation_expires_at
            if reservation_expires_at is not None
            else datetime.now(timezone.utc) - timedelta(minutes=10),
            duration=duration,
        )
        self.db.add(call)
        self.db.commit()
        self.db.refresh(call)
        return call

    def test_known_twilio_sid_active_and_terminal_reconciliation(self):
        agent_a = self.create_agent(self.org_a.id, name="Twilio Known SID Agent")
        active_call = self._add_call(
            self.org_a.id, agent_a.id, provider_call_id="CA_ACTIVE_1", reserved_seconds=60
        )
        done_call = self._add_call(
            self.org_a.id, agent_a.id, provider_call_id="CA_DONE_1", reserved_seconds=60
        )

        mock_client = MagicMock()

        def fake_fetch_factory(sid):
            fetcher = MagicMock()
            if sid == "CA_ACTIVE_1":
                fetcher.fetch.return_value = MagicMock(
                    sid="CA_ACTIVE_1", status="in-progress", duration=None
                )
            else:
                fetcher.fetch.return_value = MagicMock(
                    sid="CA_DONE_1", status="completed", duration="48"
                )
            return fetcher

        mock_client.calls.side_effect = fake_fetch_factory
        adapter = build_twilio_lookup_adapter(client=mock_client)

        first = reconcile_stale_call_reservations(
            self.db, organization_id=self.org_a.id, lookup_provider_call=adapter
        )
        self.assertEqual(first["reconciled_active"], 1)
        self.assertEqual(first["reconciled_terminal"], 1)

        self.db.expire_all()
        act = self.db.query(AgentCall).filter(AgentCall.id == active_call.id).first()
        done = self.db.query(AgentCall).filter(AgentCall.id == done_call.id).first()
        self.assertEqual(act.status, "in-progress")
        self.assertEqual(act.reserved_seconds, 60)  # Active hold preserved!
        self.assertEqual(done.status, "completed")
        self.assertEqual(done.duration, 48)
        self.assertEqual(done.reserved_seconds, 0)

        # Duplicate reconciliation run releases nothing twice
        second = reconcile_stale_call_reservations(
            self.db, organization_id=self.org_a.id, lookup_provider_call=adapter
        )
        self.assertEqual(second["checked"], 0)
        self.assertEqual(second["reconciled_terminal"], 0)

    def test_known_twilio_sid_404_marks_failed_and_releases_reservation(self):
        agent_a = self.create_agent(self.org_a.id, name="Twilio 404 Agent")
        call = self._add_call(
            self.org_a.id, agent_a.id, provider_call_id="CA_MISSING_404", reserved_seconds=60
        )

        mock_client = MagicMock()
        mock_client.calls.return_value.fetch.side_effect = TwilioRestException(
            status=404, uri="/Calls/CA_MISSING_404", msg="Not found"
        )
        adapter = build_twilio_lookup_adapter(client=mock_client)
        counts = reconcile_stale_call_reservations(
            self.db, organization_id=self.org_a.id, lookup_provider_call=adapter
        )
        self.assertEqual(counts["released_not_created"], 1)
        self.db.expire_all()
        refreshed = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(refreshed.status, "failed")
        self.assertEqual(refreshed.reserved_seconds, 0)

    def test_missing_sid_with_valid_correlation_callback_reconciles_safely(self):
        agent_a = self.create_agent(self.org_a.id, name="Correlation Agent")
        call = self._add_call(
            self.org_a.id, agent_a.id, status="pending", reserved_seconds=0
        )
        reserve_call_quota(self.db, call, self.org_a.id)
        self.assertTrue(call.correlation_id)

        with patch("backend.app.api.voice.run_worker_cycle"):
            cb = self.client.post(
                f"/voice/twilio/status-callback?correlation_id={call.correlation_id}",
                data={
                    "CallSid": "CA_CORR_MATCH_1",
                    "CallStatus": "completed",
                    "CallDuration": "37",
                },
            )
        self.assertEqual(cb.status_code, 200)
        self.assertEqual(cb.json()["call_id"], call.id)

        self.db.expire_all()
        refreshed = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(refreshed.provider_call_id, "CA_CORR_MATCH_1")
        self.assertEqual(refreshed.status, "completed")
        self.assertEqual(refreshed.duration, 37)
        self.assertEqual(refreshed.reserved_seconds, 0)

    def test_missing_sid_without_correlation_preserves_reservation_for_manual_review(self):
        agent_a = self.create_agent(self.org_a.id, name="Manual Review Agent")
        call = self._add_call(
            self.org_a.id,
            agent_a.id,
            provider_call_id=None,
            correlation_id="corr_manual_1",
            reserved_seconds=60,
        )

        mock_client = MagicMock()
        result = lookup_twilio_call_for_reconciliation(call, client=mock_client)
        self.assertEqual(result["status"], "indeterminate")
        self.assertTrue(result["manual_reconciliation_required"])
        mock_client.calls.assert_not_called()

        counts = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            lookup_provider_call=build_twilio_lookup_adapter(client=mock_client),
        )
        self.assertEqual(counts["manual_reconciliation_required"], 1)
        self.assertEqual(counts["deferred_indeterminate"], 1)
        self.assertEqual(counts["released_not_created"], 0)

        self.db.expire_all()
        persisted = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(persisted.status, "initiating")
        self.assertEqual(persisted.reserved_seconds, 60)

    def test_twilio_timeout_or_api_failure_preserves_reservation(self):
        agent_a = self.create_agent(self.org_a.id, name="Timeout Agent")
        call = self._add_call(
            self.org_a.id, agent_a.id, provider_call_id="CA_TIMEOUT_1", reserved_seconds=60
        )

        mock_client = MagicMock()
        mock_client.calls.return_value.fetch.side_effect = TimeoutError("network timeout")
        counts = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            lookup_provider_call=build_twilio_lookup_adapter(client=mock_client),
        )
        self.assertEqual(counts["deferred_indeterminate"], 1)
        self.assertEqual(counts["released_not_created"], 0)

        self.db.expire_all()
        persisted = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(persisted.status, "initiating")
        self.assertEqual(persisted.reserved_seconds, 60)

    def test_multiple_workers_use_skip_locked_on_postgres_and_worker_wrapper_is_bounded(self):
        pg_db = MagicMock()
        pg_db.get_bind.return_value.dialect.name = "postgresql"
        q = pg_db.query.return_value.filter.return_value
        q.with_for_update.return_value.order_by.return_value.limit.return_value.all.return_value = []

        counts = reconcile_stale_call_reservations(
            pg_db, batch_size=10, lookup_provider_call=lambda _c: {"status": "not_found"}
        )
        self.assertEqual(counts["checked"], 0)
        q.with_for_update.assert_called_once_with(skip_locked=True)
        q.with_for_update.return_value.order_by.return_value.limit.assert_called_once_with(10)

        worker = CallProcessingWorker(
            worker_id="test-reconcile-worker",
            db_factory=lambda: self.db,
            max_cycles=1,
        )
        res = worker.reconcile_reservations(lookup_adapter=lambda _c: {"status": "indeterminate"})
        self.assertIn("checked", res)
        self.assertIn("manual_reconciliation_required", res)

    def test_durable_claim_prevents_duplicate_worker_lookup_and_recovers_after_lease_expiry(self):
        agent_a = self.create_agent(self.org_a.id, name="Claim Lease Agent")
        t0 = datetime.now(timezone.utc)
        call = self._add_call(
            self.org_a.id,
            agent_a.id,
            provider_call_id="CA_LEASE_1",
            reserved_seconds=60,
            reservation_expires_at=t0 - timedelta(seconds=30),
        )
        lookups = []

        def worker1_lookup(c):
            lookups.append(("w1", c.id))
            # While Worker 1 is in flight (before lease expires), Worker 2 must NOT claim or look up!
            w2_counts = reconcile_stale_call_reservations(
                self.db,
                organization_id=self.org_a.id,
                now_utc=t0 + timedelta(seconds=10),
                claim_lease_seconds=120,
                lookup_provider_call=lambda c2: lookups.append(("w2", c2.id)) or {"status": "indeterminate"},
            )
            self.assertEqual(w2_counts["checked"], 0)
            # Simulate Worker 1 returning indeterminate / crashing before finalizing
            return {"status": "indeterminate"}

        w1_counts = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            now_utc=t0,
            claim_lease_seconds=120,
            lookup_provider_call=worker1_lookup,
        )
        self.assertEqual(w1_counts["checked"], 1)
        self.assertEqual(lookups, [("w1", call.id)])  # Zero duplicate lookup by Worker 2!

        # After lease expires (t0 + 121s), another worker can safely reclaim and reconcile
        w3_counts = reconcile_stale_call_reservations(
            self.db,
            organization_id=self.org_a.id,
            now_utc=t0 + timedelta(seconds=121),
            claim_lease_seconds=120,
            lookup_provider_call=lambda _c: {
                "provider_call_id": "CA_LEASE_1",
                "status": "completed",
                "duration": 29,
            },
        )
        self.assertEqual(w3_counts["reconciled_terminal"], 1)
        self.db.expire_all()
        refreshed = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(refreshed.status, "completed")
        self.assertEqual(refreshed.duration, 29)
        self.assertEqual(refreshed.reserved_seconds, 0)

    def test_answer_call_resolves_correlation_id_and_rejects_invalid_or_mismatched(self):
        agent_a = self.create_agent(self.org_a.id, name="Answer Corr Agent")
        agent_a.is_active = True
        self.db.commit()

        call = self._add_call(
            self.org_a.id,
            agent_a.id,
            status="initiating",
            provider_call_id=None,
            correlation_id="corr_answer_ok",
            reserved_seconds=60,
        )

        # Valid correlation_id resolves agent/call and attaches CallSid
        ok_res = self.client.post(
            "/voice/twilio/answer?correlation_id=corr_answer_ok",
            data={"CallSid": "CA_ANS_CORR_1"},
        )
        self.assertEqual(ok_res.status_code, 200)
        self.assertIn("<Gather", ok_res.text)
        self.db.expire_all()
        refreshed = self.db.query(AgentCall).filter(AgentCall.id == call.id).first()
        self.assertEqual(refreshed.provider_call_id, "CA_ANS_CORR_1")

        # Mismatched CallSid for the same correlation_id fails safely
        mismatch_res = self.client.post(
            "/voice/twilio/answer?correlation_id=corr_answer_ok",
            data={"CallSid": "CA_WRONG_SID"},
        )
        self.assertEqual(mismatch_res.status_code, 200)
        self.assertIn("<Hangup", mismatch_res.text)
        self.assertNotIn("<Gather", mismatch_res.text)

        # Unknown correlation_id fails safely
        unknown_res = self.client.post(
            "/voice/twilio/answer?correlation_id=corr_does_not_exist",
            data={"CallSid": "CA_UNKNOWN"},
        )
        self.assertEqual(unknown_res.status_code, 200)
        self.assertIn("<Hangup", unknown_res.text)
        self.assertNotIn("<Gather", unknown_res.text)
