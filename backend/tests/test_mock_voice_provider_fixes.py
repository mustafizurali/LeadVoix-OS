import os
from unittest.mock import patch

from backend.app.services.voice_call import end_voice_call, initiate_voice_call
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class MockVoiceProviderFixTests(P0TenantTestBase):
    def test_mock_initiate_generates_unique_provider_id_and_populates_duration_on_end(self):
        agent = self.create_agent(self.org_a.id, name="Demo Voice Agent")
        call_1 = self.create_agent_call(self.org_a.id, agent.id)
        call_2 = self.create_agent_call(self.org_a.id, agent.id)
        call_1.status = "pending"
        call_2.status = "pending"
        self.db.commit()

        with patch.dict(os.environ, {"VOICE_PROVIDER": "mock"}, clear=False):
            initiated_1 = initiate_voice_call(
                self.db, agent, call_1, to_number="+14155550111", from_number="+14155550000"
            )
            initiated_2 = initiate_voice_call(
                self.db, agent, call_2, to_number="+14155550111", from_number="+14155550000"
            )
            self.assertNotEqual(initiated_1.provider_call_id, initiated_2.provider_call_id)
            self.assertTrue(initiated_1.provider_call_id.startswith(f"mock_agent_{agent.id}_"))
            self.assertIsNotNone(initiated_1.started_at)

            ended_1 = end_voice_call(self.db, initiated_1)
            self.assertEqual(ended_1.status, "completed")
            self.assertIsNotNone(ended_1.ended_at)
            self.assertIsNotNone(ended_1.duration)
            self.assertGreaterEqual(ended_1.duration, 0)
