import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.main import DEFAULT_CORS_ORIGINS, create_app, get_cors_allowed_origins


class CorsConfigTests(unittest.TestCase):
    def test_default_origins_preserved_without_env(self):
        with patch.dict(os.environ, {"CORS_ALLOWED_ORIGINS": ""}, clear=False):
            origins = get_cors_allowed_origins()
        for expected in DEFAULT_CORS_ORIGINS:
            self.assertIn(expected, origins)
        self.assertNotIn("*", origins)

    def test_staging_origins_allowed_and_unknown_rejected(self):
        with patch.dict(
            os.environ,
            {
                "CORS_ALLOWED_ORIGINS": "https://staging.leadvoix.com/, https://preview.leadvoix.dev"
            },
            clear=False,
        ):
            app = create_app()
        client = TestClient(app)

        allowed_resp = client.get(
            "/",
            headers={"Origin": "https://staging.leadvoix.com"},
        )
        self.assertEqual(allowed_resp.status_code, 200)
        self.assertEqual(
            allowed_resp.headers.get("access-control-allow-origin"),
            "https://staging.leadvoix.com",
        )
        self.assertEqual(
            allowed_resp.headers.get("access-control-allow-credentials"),
            "true",
        )

        rejected_resp = client.get(
            "/",
            headers={"Origin": "https://unknown-origin.example.com"},
        )
        self.assertEqual(rejected_resp.status_code, 200)
        self.assertIsNone(rejected_resp.headers.get("access-control-allow-origin"))

    def test_wildcard_origin_is_ignored_with_credentials(self):
        with patch.dict(
            os.environ,
            {"CORS_ALLOWED_ORIGINS": "*, https://staging-2.leadvoix.com"},
            clear=False,
        ):
            origins = get_cors_allowed_origins()
        self.assertNotIn("*", origins)
        self.assertIn("https://staging-2.leadvoix.com", origins)


if __name__ == "__main__":
    unittest.main()
