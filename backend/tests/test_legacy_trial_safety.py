from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from backend.app.core.config import Settings, parse_internal_test_org_ids
from backend.app.models.organization import Organization
from backend.app.schemas.organization import OrganizationCreate
from backend.app.schemas.user import UserCreate
from backend.app.services.organization import create_organization
from backend.app.services.subscription import is_free_trial_expired
from backend.app.services.user import create_user
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class LegacyTrialSafetyTests(P0TenantTestBase):
    def test_allowlisted_null_expiry_internal_org_remains_active(self):
        self.org_a.plan = "free"
        self.org_a.trial_started_at = None
        self.org_a.trial_ends_at = None
        self.db.commit()

        with patch.dict(os.environ, {"INTERNAL_TEST_ORG_IDS": str(self.org_a.id)}, clear=False):
            self.assertFalse(is_free_trial_expired(self.org_a))

    def test_non_allowlisted_null_expiry_free_org_fails_closed(self):
        self.org_a.plan = "free"
        self.org_a.trial_started_at = None
        self.org_a.trial_ends_at = None
        self.db.commit()

        with patch.dict(os.environ, {"INTERNAL_TEST_ORG_IDS": "999999"}, clear=False):
            self.assertTrue(is_free_trial_expired(self.org_a))

    def test_empty_allowlist_fails_closed_for_null_expiry(self):
        self.org_a.plan = "free"
        self.org_a.trial_started_at = None
        self.org_a.trial_ends_at = None
        self.db.commit()

        with patch.dict(os.environ, {"INTERNAL_TEST_ORG_IDS": ""}, clear=False):
            self.assertTrue(is_free_trial_expired(self.org_a))

    def test_malformed_allowlist_configuration_is_rejected(self):
        for bad_value in ("abc", "1,foo", "1,,2", "0", "-5", "1.5"):
            with self.subTest(bad_value=bad_value):
                with self.assertRaises(ValueError):
                    parse_internal_test_org_ids(bad_value)
                with self.assertRaises(ValidationError):
                    Settings(
                        DATABASE_URL="sqlite:///:memory:",
                        SECRET_KEY="test-secret",
                        INTERNAL_TEST_ORG_IDS=bad_value,
                    )

        self.assertEqual(parse_internal_test_org_ids(" 10, 25 "), frozenset({10, 25}))
        self.assertEqual(parse_internal_test_org_ids(""), frozenset())

    def test_valid_future_expiry_active_and_past_expiry_expired(self):
        now = datetime.now(timezone.utc)
        self.org_a.plan = "free"
        self.org_a.trial_ends_at = now + timedelta(days=3)
        self.assertFalse(is_free_trial_expired(self.org_a, now_utc=now))

        self.org_a.trial_ends_at = now - timedelta(seconds=1)
        self.assertTrue(is_free_trial_expired(self.org_a, now_utc=now))

    def test_create_user_and_create_organization_initialize_7_day_trial(self):
        new_user = create_user(
            self.db,
            UserCreate(
                name="Trial Signup User",
                email="trial.signup.test@example.com",
                password="StrongPassword123!",
            ),
        )
        signup_org = (
            self.db.query(Organization)
            .filter(Organization.id == new_user.organization_id)
            .first()
        )
        self.assertIsNotNone(signup_org.trial_started_at)
        self.assertIsNotNone(signup_org.trial_ends_at)
        self.assertGreater(signup_org.trial_ends_at, signup_org.trial_started_at)
        delta_signup = (
            signup_org.trial_ends_at.replace(tzinfo=timezone.utc)
            - signup_org.trial_started_at.replace(tzinfo=timezone.utc)
        )
        self.assertEqual(delta_signup, timedelta(days=7))

        # Test create_organization() for an unassigned user
        self.user_no_org.organization_id = None
        self.db.commit()
        created_org = create_organization(
            self.db,
            OrganizationCreate(name="Explicit Trial Org Test"),
            self.user_no_org,
        )
        self.assertIsNotNone(created_org.trial_started_at)
        self.assertIsNotNone(created_org.trial_ends_at)
        self.assertGreater(created_org.trial_ends_at, created_org.trial_started_at)
        delta_created = (
            created_org.trial_ends_at.replace(tzinfo=timezone.utc)
            - created_org.trial_started_at.replace(tzinfo=timezone.utc)
        )
        self.assertEqual(delta_created, timedelta(days=7))


if __name__ == "__main__":
    unittest.main()
