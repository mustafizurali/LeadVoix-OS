import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi import BackgroundTasks
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.agent_call import end_call, initiate_call
from backend.app.db.database import Base
from backend.app.models.activity import Activity
from backend.app.models.agent import Agent
from backend.app.models.agent_call import AgentCall
from backend.app.models.agent_call_intelligence import AgentCallIntelligence
from backend.app.models.agent_call_summary import AgentCallSummary
from backend.app.models.agent_call_transcript import AgentCallTranscript
from backend.app.models.call_processing_job import CallProcessingJob
from backend.app.models.lead import Lead
from backend.app.models.organization import Organization
from backend.app.models.task import Task
from backend.app.models.user import User
from backend.app.services.call_processing_worker import WorkerOutcome, run_worker_cycle


class MockCrmPipelineTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        saas_tables = [t for t in Base.metadata.sorted_tables if t.schema != "jarvis"]
        Base.metadata.create_all(bind=self.engine, tables=saas_tables)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.db = self.SessionLocal()

        org = Organization(id=1, name="Acme Org", slug="acme-org", plan="free")
        user = User(
            id=1,
            name="Owner",
            email="owner@acme.test",
            hashed_password="hash",
            role="owner",
            organization_id=1,
        )
        agent = Agent(
            id=1,
            name="Sales AI",
            is_active=True,
            organization_id=1,
        )
        self.db.add_all([org, user, agent])
        self.db.commit()
        self.user = user

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _create_call_with_transcript(self, message: str, caller_phone: str = "+447700900123") -> AgentCall:
        call = AgentCall(
            agent_id=1,
            organization_id=1,
            caller_name="Jane Doe",
            caller_phone=caller_phone,
            caller_phone_normalized=caller_phone,
            direction="outbound",
            status="queued",
        )
        self.db.add(call)
        self.db.commit()
        self.db.refresh(call)

        turn = AgentCallTranscript(
            agent_call_id=call.id,
            speaker="caller",
            message=message,
        )
        self.db.add(turn)
        self.db.commit()
        return call

    def test_mock_call_completion_enqueues_and_creates_crm_records_and_task(self):
        call = self._create_call_with_transcript(
            "Hi, I want pricing and would like to schedule a demo tomorrow."
        )
        bg = BackgroundTasks()

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock", "OPENAI_MOCK": "true"}, clear=False):
            initiate_call(
                agent_id=1,
                call_id=call.id,
                to_number="+447700900123",
                db=self.db,
                current_user=self.user,
            )
            completed = end_call(
                agent_id=1,
                call_id=call.id,
                background_tasks=bg,
                db=self.db,
                current_user=self.user,
            )

        self.assertEqual(completed.status, "completed")
        self.assertTrue(completed.provider_call_id.startswith("mock_agent_1_"))
        self.assertEqual(len(bg.tasks), 1)

        job = self.db.query(CallProcessingJob).filter(CallProcessingJob.agent_call_id == call.id).first()
        self.assertIsNotNone(job)
        self.assertEqual(job.status, "pending")

        outcome = run_worker_cycle(worker_id="test-mock-worker", db_factory=self.SessionLocal)
        self.assertEqual(outcome, WorkerOutcome.SUCCESS)

        self.db.expire_all()
        self.assertEqual(self.db.query(AgentCallIntelligence).filter_by(agent_call_id=call.id).count(), 1)
        self.assertEqual(self.db.query(AgentCallSummary).filter_by(agent_call_id=call.id).count(), 1)
        self.assertEqual(self.db.query(Lead).filter_by(organization_id=1).count(), 1)
        self.assertEqual(self.db.query(Activity).filter_by(organization_id=1, agent_call_id=call.id).count(), 1)
        tasks = self.db.query(Task).filter_by(organization_id=1, agent_call_id=call.id).all()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].status, "TODO")

    def test_preexisting_intelligence_does_not_block_crm_processing_and_stays_idempotent(self):
        call = self._create_call_with_transcript(
            "Please call me back tomorrow to discuss a demo."
        )
        pre_intel = AgentCallIntelligence(
            agent_call_id=call.id,
            sentiment="positive",
            lead_score=85,
            lead_temperature="hot",
            customer_intent="demo",
            recommended_action="Schedule demo",
        )
        self.db.add(pre_intel)
        self.db.commit()

        bg1 = BackgroundTasks()
        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock", "OPENAI_MOCK": "true"}, clear=False):
            initiate_call(
                agent_id=1,
                call_id=call.id,
                to_number="+447700900123",
                db=self.db,
                current_user=self.user,
            )
            end_call(
                agent_id=1,
                call_id=call.id,
                background_tasks=bg1,
                db=self.db,
                current_user=self.user,
            )

        self.assertEqual(len(bg1.tasks), 1)
        outcome = run_worker_cycle(worker_id="test-mock-worker", db_factory=self.SessionLocal)
        self.assertEqual(outcome, WorkerOutcome.SUCCESS)

        # Repeated end_call must not enqueue or create duplicate CRM records
        bg2 = BackgroundTasks()
        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock", "OPENAI_MOCK": "true"}, clear=False):
            end_call(
                agent_id=1,
                call_id=call.id,
                background_tasks=bg2,
                db=self.db,
                current_user=self.user,
            )

        self.assertEqual(len(bg2.tasks), 0)
        self.db.expire_all()
        self.assertEqual(self.db.query(AgentCallIntelligence).filter_by(agent_call_id=call.id).count(), 1)
        self.assertEqual(self.db.query(Lead).filter_by(organization_id=1).count(), 1)
        self.assertEqual(self.db.query(Activity).filter_by(organization_id=1, agent_call_id=call.id).count(), 1)
        self.assertEqual(self.db.query(Task).filter_by(organization_id=1, agent_call_id=call.id).count(), 1)

    def test_negative_intent_creates_lead_and_activity_but_no_follow_up_task(self):
        call = self._create_call_with_transcript(
            "I am not interested, please stop calling me."
        )
        bg = BackgroundTasks()

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock", "OPENAI_MOCK": "true"}, clear=False):
            initiate_call(
                agent_id=1,
                call_id=call.id,
                to_number="+447700900999",
                db=self.db,
                current_user=self.user,
            )
            end_call(
                agent_id=1,
                call_id=call.id,
                background_tasks=bg,
                db=self.db,
                current_user=self.user,
            )

        outcome = run_worker_cycle(worker_id="test-mock-worker", db_factory=self.SessionLocal)
        self.assertEqual(outcome, WorkerOutcome.SUCCESS)

        self.db.expire_all()
        self.assertEqual(self.db.query(Lead).filter_by(organization_id=1).count(), 1)
        self.assertEqual(self.db.query(Activity).filter_by(organization_id=1, agent_call_id=call.id).count(), 1)
        self.assertEqual(self.db.query(Task).filter_by(organization_id=1, agent_call_id=call.id).count(), 0)

    def test_non_mock_end_call_preserves_twilio_behavior_without_mock_enqueue(self):
        call = self._create_call_with_transcript("Interested in pricing.")
        call.provider_call_id = "CA_LIVE_123"
        call.status = "in-progress"
        self.db.commit()
        bg = BackgroundTasks()

        mock_provider_result = MagicMock(
            status="completed",
            provider_call_id="CA_LIVE_123",
            id=call.id,
            agent_id=1,
            organization_id=1,
        )
        with patch.dict(os.environ, {"VOICE_PROVIDER": ""}, clear=False), \
             patch("backend.app.api.agent_call.end_voice_call", return_value=mock_provider_result):
            end_call(
                agent_id=1,
                call_id=call.id,
                background_tasks=bg,
                db=self.db,
                current_user=self.user,
            )

        self.assertEqual(len(bg.tasks), 0)
        self.assertEqual(self.db.query(CallProcessingJob).filter_by(agent_call_id=call.id).count(), 0)


if __name__ == "__main__":
    unittest.main()
