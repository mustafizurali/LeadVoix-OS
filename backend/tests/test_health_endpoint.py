from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from backend.app.db.database import get_db
from backend.app.main import app
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class HealthEndpointTests(P0TenantTestBase):
    def test_health_returns_200_when_database_reachable(self):
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"status": "healthy", "database": "connected"})

    def test_health_returns_503_when_database_unavailable(self):
        broken_db = MagicMock()
        broken_db.execute.side_effect = RuntimeError("db unreachable")

        def override_broken_db():
            yield broken_db

        app.dependency_overrides[get_db] = override_broken_db
        client = TestClient(app)
        res = client.get("/health")
        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json(), {"status": "unhealthy", "database": "unavailable"})
