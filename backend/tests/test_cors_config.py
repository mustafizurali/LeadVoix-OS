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

    def test_vercel_staging_preview_preflight_and_login_cors_headers(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool

        from backend.app.db.database import Base, get_db

        preview_origin = "https://lead-voix-frontend-2ezx8ucel-sk-mustafizur-alis-projects.vercel.app"
        app = create_app()
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        saas_tables = [t for t in Base.metadata.sorted_tables if t.schema != "jarvis"]
        Base.metadata.create_all(bind=engine, tables=saas_tables)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        def override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        try:
            client = TestClient(app)

            preflight = client.options(
                "/auth/login",
                headers={
                    "Origin": preview_origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type,authorization",
                },
            )
            self.assertEqual(preflight.status_code, 200)
            self.assertEqual(preflight.headers.get("access-control-allow-origin"), preview_origin)
            self.assertEqual(preflight.headers.get("access-control-allow-credentials"), "true")

            login_resp = client.post(
                "/auth/login",
                json={"email": "missing@example.com", "password": "wrong-password"},
                headers={"Origin": preview_origin},
            )
            self.assertEqual(login_resp.status_code, 401)
            self.assertEqual(login_resp.headers.get("access-control-allow-origin"), preview_origin)
            self.assertEqual(login_resp.headers.get("access-control-allow-credentials"), "true")
        finally:
            app.dependency_overrides.clear()
            engine.dispose()

    def test_unknown_vercel_and_external_origins_rejected(self):
        app = create_app()
        client = TestClient(app)

        disallowed_origins = [
            "https://other-project.vercel.app",
            "https://lead-voix-frontend-2ezx8ucel-other-team.vercel.app",
            "https://evil.example.com",
        ]
        for origin in disallowed_origins:
            with self.subTest(origin=origin):
                preflight = client.options(
                    "/auth/login",
                    headers={
                        "Origin": origin,
                        "Access-Control-Request-Method": "POST",
                    },
                )
                self.assertEqual(preflight.status_code, 400)
                self.assertIsNone(preflight.headers.get("access-control-allow-origin"))

                get_resp = client.get("/", headers={"Origin": origin})
                self.assertEqual(get_resp.status_code, 200)
                self.assertIsNone(get_resp.headers.get("access-control-allow-origin"))


if __name__ == "__main__":
    unittest.main()
