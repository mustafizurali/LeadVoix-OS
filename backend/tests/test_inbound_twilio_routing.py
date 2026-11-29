import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api import voice
from backend.app.db.database import Base
from backend.app.models.agent import Agent
from backend.app.models.agent_call import AgentCall
from backend.app.models.organization import Organization
from backend.app.schemas.agent import AgentCreate, AgentUpdate
from backend.app.services import agent_service


class InboundTwilioRoutingTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(
            bind=self.engine.execution_options(schema_translate_map={"jarvis": None})
        )
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.db = self.SessionLocal()

        self.org_a = Organization(name="Org Alpha", slug="org-alpha", plan="starter")
        self.org_b = Organization(name="Org Beta", slug="org-beta", plan="starter")
        self.db.add_all([self.org_a, self.org_b])
        self.db.commit()
        self.db.refresh(self.org_a)
        self.db.refresh(self.org_b)

        self.agent_a = agent_service.create_agent(
            self.db,
            AgentCreate(
                name="Alpha Inbound Agent",
                voice="alloy",
                language="en",
                greeting_message="Welcome to Alpha Realty.",
                is_active=True,
                twilio_phone_number="+1 (415) 555-0101",
            ),
            organization_id=self.org_a.id,
        )
        self.agent_inactive = agent_service.create_agent(
            self.db,
            AgentCreate(
                name="Beta Inactive Agent",
                is_active=False,
                twilio_phone_number="+14155550202",
            ),
            organization_id=self.org_b.id,
        )

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_valid_inbound_number_resolves_correct_org_and_creates_agent_call(self):
        resp = asyncio.run(
            voice.answer_call(
                agent_id=None,
                call_id=None,
                call_sid="CA_INBOUND_001",
                to_number="+14155550101",
                called_number="",
                from_number="+14155559999",
                db=self.db,
            )
        )
        body = resp.body.decode("utf-8")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Welcome to Alpha Realty.", body)
        self.assertIn("Polly.Joanna", body)
        self.assertIn(f"agent_id={self.agent_a.id}", body)

        call = self.db.query(AgentCall).filter(AgentCall.provider_call_id == "CA_INBOUND_001").first()
        self.assertIsNotNone(call)
        self.assertEqual(call.agent_id, self.agent_a.id)
        self.assertEqual(call.organization_id, self.org_a.id)
        self.assertEqual(call.direction, "inbound")
        self.assertEqual(call.status, "in-progress")
        self.assertEqual(call.caller_phone_normalized, "+14155559999")

    def test_unknown_number_fails_closed_without_creating_call(self):
        resp = asyncio.run(
            voice.answer_call(
                agent_id=None,
                call_id=None,
                call_sid="CA_UNKNOWN_001",
                to_number="+14155559876",
                called_number="",
                from_number="+14155559999",
                db=self.db,
            )
        )
        body = resp.body.decode("utf-8")
        self.assertIn("not currently assigned to an active agent", body)
        self.assertIn("<Hangup", body)
        self.assertNotIn("/voice/twilio/process", body)
        self.assertEqual(self.db.query(AgentCall).count(), 0)

    def test_inactive_agent_fails_closed_without_creating_call(self):
        resp = asyncio.run(
            voice.answer_call(
                agent_id=None,
                call_id=None,
                call_sid="CA_INACTIVE_001",
                to_number="+14155550202",
                called_number="",
                from_number="+14155559999",
                db=self.db,
            )
        )
        body = resp.body.decode("utf-8")
        self.assertIn("not currently assigned to an active agent", body)
        self.assertEqual(self.db.query(AgentCall).count(), 0)

    def test_missing_destination_number_fails_closed(self):
        resp = asyncio.run(
            voice.answer_call(
                agent_id=None,
                call_id=None,
                call_sid="CA_MISSING_TO",
                to_number="",
                called_number="",
                from_number="+14155559999",
                db=self.db,
            )
        )
        self.assertIn("not currently assigned to an active agent", resp.body.decode("utf-8"))
        self.assertEqual(self.db.query(AgentCall).count(), 0)

    def test_duplicate_phone_number_across_tenants_is_rejected(self):
        with self.assertRaises(HTTPException) as exc_info:
            agent_service.create_agent(
                self.db,
                AgentCreate(name="Hijack Attempt", twilio_phone_number="+14155550101"),
                organization_id=self.org_b.id,
            )
        self.assertEqual(exc_info.exception.status_code, 409)

        agent_b = agent_service.create_agent(
            self.db,
            AgentCreate(name="Legit Beta Agent", twilio_phone_number="+14155550303"),
            organization_id=self.org_b.id,
        )
        with self.assertRaises(HTTPException) as exc_info_update:
            agent_service.update_agent(
                self.db,
                agent_b,
                AgentUpdate(twilio_phone_number="+14155550101"),
            )
        self.assertEqual(exc_info_update.exception.status_code, 409)

    def test_arbitrary_agent_id_without_call_id_is_rejected(self):
        with self.assertRaises(HTTPException) as exc_info:
            asyncio.run(
                voice.answer_call(
                    agent_id=self.agent_a.id,
                    call_id=None,
                    call_sid="CA_PROBE",
                    to_number="+14155550101",
                    called_number="",
                    from_number="+14155559999",
                    db=self.db,
                )
            )
        self.assertEqual(exc_info.exception.status_code, 400)

    def test_outbound_call_compatibility_and_cross_tenant_rejection(self):
        outbound_call = AgentCall(
            agent_id=self.agent_a.id,
            organization_id=self.org_a.id,
            caller_phone="+14155558888",
            caller_phone_normalized="+14155558888",
            direction="outbound",
            status="queued",
            provider_call_id="CA_OUTBOUND_001",
        )
        self.db.add(outbound_call)
        self.db.commit()
        self.db.refresh(outbound_call)

        resp = asyncio.run(
            voice.answer_call(
                agent_id=self.agent_a.id,
                call_id=outbound_call.id,
                call_sid="CA_OUTBOUND_001",
                to_number="+14155558888",
                called_number="",
                from_number="+14155550101",
                db=self.db,
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(f"call_id={outbound_call.id}", resp.body.decode("utf-8"))

        # Cross-tenant agent_id + call_id mismatch must fail
        with self.assertRaises(HTTPException) as exc_info:
            asyncio.run(
                voice.answer_call(
                    agent_id=self.agent_inactive.id,
                    call_id=outbound_call.id,
                    call_sid="CA_OUTBOUND_001",
                    to_number="",
                    called_number="",
                    from_number="",
                    db=self.db,
                )
            )
        self.assertEqual(exc_info.exception.status_code, 404)

    def test_twilio_signature_verification_rejects_missing_signature(self):
        req = SimpleNamespace(headers={}, url=SimpleNamespace(path="/voice/twilio/answer", query=""))
        with self.assertRaises(HTTPException) as exc_info:
            asyncio.run(voice.verify_twilio_signature(req))
        self.assertEqual(exc_info.exception.status_code, 403)
