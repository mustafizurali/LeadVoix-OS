import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.api.agent_call import initiate_call
from backend.app.api.voice import verify_twilio_signature
from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.services.twilio_voice_provider import TwilioVoiceProvider


class OptionalProviderCredentialsTests(unittest.TestCase):
    def test_settings_allows_missing_openai_and_twilio_credentials(self):
        cfg = Settings(
            DATABASE_URL="sqlite:///:memory:",
            SECRET_KEY="staging-secret",
            _env_file=None,
        )
        self.assertIsNone(cfg.OPENAI_API_KEY)
        self.assertIsNone(cfg.TWILIO_ACCOUNT_SID)
        self.assertIsNone(cfg.TWILIO_AUTH_TOKEN)
        self.assertIsNone(cfg.TWILIO_PHONE_NUMBER)

    def test_settings_still_requires_database_url_and_secret_key(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValidationError):
                Settings(_env_file=None)

    def test_app_starts_cleanly_without_paid_api_credentials(self):
        app = create_app()
        client = TestClient(app)
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)

    def test_initiate_call_returns_503_when_twilio_credentials_missing(self):
        db = MagicMock()
        user = SimpleNamespace(id=1, organization_id=10)
        agent = SimpleNamespace(id=5, organization_id=10, is_active=True, twilio_phone_number="+14155550100")
        agent_call = SimpleNamespace(id=9, agent_id=5, organization_id=10, provider_call_id=None, caller_phone=None)

        with patch("backend.app.api.agent_call.get_authorized_agent", return_value=agent), \
             patch("backend.app.api.agent_call.get_authorized_call", return_value=agent_call), \
             patch.dict(os.environ, {"VOICE_PROVIDER": ""}, clear=False), \
             patch("backend.app.api.agent_call.settings") as mock_settings:
            mock_settings.TWILIO_ACCOUNT_SID = None
            mock_settings.TWILIO_AUTH_TOKEN = None
            mock_settings.TWILIO_PHONE_NUMBER = None

            with self.assertRaises(HTTPException) as ctx:
                initiate_call(
                    agent_id=5,
                    call_id=9,
                    to_number="+447700900123",
                    db=db,
                    current_user=user,
                )
        self.assertEqual(ctx.exception.status_code, 503)

    def test_twilio_voice_provider_raises_runtime_error_when_unconfigured(self):
        with patch("backend.app.services.twilio_voice_provider.settings") as mock_settings:
            mock_settings.TWILIO_ACCOUNT_SID = ""
            mock_settings.TWILIO_AUTH_TOKEN = None
            with self.assertRaises(RuntimeError):
                TwilioVoiceProvider()

    def test_webhook_signature_verification_still_fails_closed_without_token(self):
        import asyncio

        fake_request = MagicMock()
        fake_request.headers = {"X-Twilio-Signature": "abc"}
        with patch("backend.app.api.voice.settings") as mock_settings:
            mock_settings.TWILIO_AUTH_TOKEN = None
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(verify_twilio_signature(fake_request))
        self.assertEqual(ctx.exception.status_code, 500)


if __name__ == "__main__":
    unittest.main()
