from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from backend.app.api import auth
from backend.app.services import user as user_service
from backend.app.utils import dependencies


class AuthIdentityBindingTests(unittest.TestCase):
    def test_canonicalize_email_trims_and_lowercases(self):
        self.assertEqual(user_service.canonicalize_email(" User@Example.COM "), "user@example.com")

    def test_create_user_uses_canonical_email_and_rejects_case_variant_duplicate(self):
        user_input = SimpleNamespace(name="User", email=" User@Example.COM ", password="password")
        db = MagicMock()

        def assign_user_id():
            db.add.call_args_list[0].args[0].id = 1

        db.flush.side_effect = assign_user_id
        with patch.object(user_service, "get_users_by_canonical_email", side_effect=[[], [SimpleNamespace()]]) as lookup, patch.object(
            user_service, "hash_password", return_value="hash"
        ):
            created = user_service.create_user(db, user_input)
            self.assertEqual(created.email, "user@example.com")
            with self.assertRaises(HTTPException) as exc_info:
                user_service.create_user(db, user_input)

        self.assertEqual(exc_info.exception.status_code, 400)
        self.assertEqual(lookup.call_args_list[0].args[1], "user@example.com")
        self.assertEqual(lookup.call_args_list[1].args[1], "user@example.com")

    def test_authenticate_user_accepts_case_and_whitespace_variant_for_single_legacy_account(self):
        account = SimpleNamespace(hashed_password="hash")

        with patch.object(user_service, "get_users_by_canonical_email", return_value=[account]) as lookup, patch.object(
            user_service, "verify_password", return_value=True
        ):
            self.assertIs(user_service.authenticate_user(MagicMock(), " User@Example.COM ", "password"), account)

        self.assertEqual(lookup.call_args.args[1], " User@Example.COM ")

    def test_authenticate_user_rejects_ambiguous_case_variant_accounts(self):
        with patch.object(user_service, "get_users_by_canonical_email", return_value=[SimpleNamespace(), SimpleNamespace()]):
            self.assertIsNone(user_service.authenticate_user(MagicMock(), "user@example.com", "password"))

    def test_login_uses_canonical_email_and_immutable_user_id_subject(self):
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        credentials = SimpleNamespace(email=" User@Example.COM ", password="password")
        account = SimpleNamespace(id=42, role="owner")

        with patch.object(auth, "authenticate_user", return_value=account) as authenticate, patch.object(
            auth, "create_access_token", return_value="token"
        ) as create_token:
            response = auth.login(request, credentials, MagicMock())

        self.assertEqual(response, {"access_token": "token", "token_type": "bearer"})
        self.assertEqual(authenticate.call_args.args[1], "user@example.com")
        self.assertEqual(create_token.call_args.args[0]["sub"], "42")
        self.assertNotIn("user_id", create_token.call_args.args[0])

    def test_login_returns_503_when_database_connection_fails(self):
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        credentials = SimpleNamespace(email="user@example.com", password="password")
        from sqlalchemy.exc import OperationalError

        with patch.object(auth, "authenticate_user", side_effect=OperationalError("conn", {}, Exception("db down"))):
            with self.assertRaises(HTTPException) as exc_info:
                auth.login(request, credentials, MagicMock())

        self.assertEqual(exc_info.exception.status_code, 503)
        self.assertIn("temporarily unavailable", exc_info.exception.detail)

    def test_login_propagates_unrelated_programming_errors(self):
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        credentials = SimpleNamespace(email="user@example.com", password="password")

        with patch.object(auth, "authenticate_user", side_effect=TypeError("unexpected type error")):
            with self.assertRaises(TypeError):
                auth.login(request, credentials, MagicMock())

    def test_get_current_user_resolves_id_subject_to_its_database_organization(self):
        account = SimpleNamespace(id=42, organization_id=7)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = account
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="token")

        with patch.object(dependencies.jwt, "decode", return_value={"sub": "42"}):
            resolved = dependencies.get_current_user(credentials, db)

        self.assertIs(resolved, account)
        self.assertEqual(resolved.organization_id, 7)
        db.query.assert_called_once_with(dependencies.User)

    def test_get_current_user_rejects_noncanonical_or_email_subjects(self):
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="token")
        for subject in ("", " 42", "42 ", "042", "0", "-1", "user@example.com", "9" * 5000, 42):
            with self.subTest(subject=subject), patch.object(dependencies.jwt, "decode", return_value={"sub": subject}):
                with self.assertRaises(HTTPException) as exc_info:
                    dependencies.get_current_user(credentials, MagicMock())
                self.assertEqual(exc_info.exception.status_code, 401)

    def test_forgot_password_returns_generic_response_without_leaking_existence(self):
        auth._reset_request_attempts.clear()
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        payload = SimpleNamespace(email="missing@example.com")
        db = MagicMock()

        with patch.object(auth, "get_users_by_canonical_email", return_value=[]), patch.object(
            auth, "send_password_reset_email"
        ) as send_email:
            res = auth.forgot_password(request, payload, db)

        self.assertIn("If an account exists", res["message"])
        send_email.assert_not_called()

    def test_reset_password_is_single_use_and_rejects_replay(self):
        from backend.app.utils import security

        auth._reset_request_attempts.clear()
        auth._reset_confirm_attempts.clear()
        account = SimpleNamespace(id=7, email="user@example.com", hashed_password="old_hashed_password")
        token = security.create_password_reset_token(account.id, account.hashed_password)

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = account
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        payload = SimpleNamespace(token=token, new_password="NewStrongPassword123!")

        with patch.object(auth, "hash_password", return_value="new_hashed_password"):
            res = auth.reset_password(request, payload, db)

        self.assertEqual(account.hashed_password, "new_hashed_password")
        self.assertIn("reset successfully", res["message"])

        # Replaying the exact same token must fail because hashed_password fingerprint changed
        with self.assertRaises(HTTPException) as exc_info:
            auth.reset_password(request, payload, db)
        self.assertEqual(exc_info.exception.status_code, 400)

    def test_reset_password_rejects_expired_token(self):
        from backend.app.utils import security

        auth._reset_confirm_attempts.clear()
        expired = security.create_password_reset_token(7, "hash", expires_minutes=-5)
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
        payload = SimpleNamespace(token=expired, new_password="NewStrongPassword123!")

        with self.assertRaises(HTTPException) as exc_info:
            auth.reset_password(request, payload, MagicMock())
        self.assertEqual(exc_info.exception.status_code, 400)

    def test_get_current_user_accepts_valid_access_token_and_legacy_token(self):
        from backend.app.utils import security

        account = SimpleNamespace(id=42, organization_id=7)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = account

        access_token = security.create_access_token({"sub": "42", "role": "owner"})
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=access_token)
        self.assertIs(dependencies.get_current_user(creds, db), account)

        legacy_token = dependencies.jwt.encode(
            {"sub": "42"},
            dependencies.settings.SECRET_KEY,
            algorithm=dependencies.settings.ALGORITHM,
        )
        legacy_creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=legacy_token)
        self.assertIs(dependencies.get_current_user(legacy_creds, db), account)

    def test_get_current_user_rejects_password_reset_and_non_access_tokens(self):
        from backend.app.utils import security

        reset_token = security.create_password_reset_token(42, "hashed_pw")
        reset_creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=reset_token)
        with self.assertRaises(HTTPException) as exc_info:
            dependencies.get_current_user(reset_creds, MagicMock())
        self.assertEqual(exc_info.exception.status_code, 401)

        for bad_purpose in ("password_reset", "refresh", "invite", ""):
            forged = dependencies.jwt.encode(
                {"sub": "42", "purpose": bad_purpose},
                dependencies.settings.SECRET_KEY,
                algorithm=dependencies.settings.ALGORITHM,
            )
            with self.subTest(purpose=bad_purpose):
                with self.assertRaises(HTTPException) as exc_info:
                    dependencies.get_current_user(
                        HTTPAuthorizationCredentials(scheme="Bearer", credentials=forged),
                        MagicMock(),
                    )
                self.assertEqual(exc_info.exception.status_code, 401)

    def test_get_current_user_rejects_expired_access_token(self):
        from datetime import datetime, timedelta

        expired_token = dependencies.jwt.encode(
            {"sub": "42", "purpose": "access", "exp": datetime.utcnow() - timedelta(minutes=5)},
            dependencies.settings.SECRET_KEY,
            algorithm=dependencies.settings.ALGORITHM,
        )
        with self.assertRaises(HTTPException) as exc_info:
            dependencies.get_current_user(
                HTTPAuthorizationCredentials(scheme="Bearer", credentials=expired_token),
                MagicMock(),
            )
        self.assertEqual(exc_info.exception.status_code, 401)
