from backend.app.utils.security import hash_password, verify_password
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class ProfileAndOrganizationTests(P0TenantTestBase):
    def test_get_and_update_me_and_change_password(self):
        me_res = self.client.get("/auth/me", headers=self.headers_a)
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(me_res.json()["email"], self.user_a.email)
        self.assertEqual(me_res.json()["organization_id"], self.org_a.id)

        put_res = self.client.put("/auth/me", json={"name": "Alpha Updated"}, headers=self.headers_a)
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["name"], "Alpha Updated")

        self.user_a.hashed_password = hash_password("InitialPass123")
        self.db.commit()

        bad_pwd = self.client.post(
            "/auth/change-password",
            json={"current_password": "WrongPassword", "new_password": "NewPassword123"},
            headers=self.headers_a,
        )
        self.assertEqual(bad_pwd.status_code, 400)

        ok_pwd = self.client.post(
            "/auth/change-password",
            json={"current_password": "InitialPass123", "new_password": "NewPassword123"},
            headers=self.headers_a,
        )
        self.assertEqual(ok_pwd.status_code, 200)

        self.db.expire_all()
        self.assertTrue(verify_password("NewPassword123", self.user_a.hashed_password))

    def test_organization_current_rbac_and_members_isolation(self):
        get_res = self.client.get("/organizations/current", headers=self.headers_a)
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["id"], self.org_a.id)

        # Non-admin member cannot rename organization
        member_put = self.client.put(
            "/organizations/current",
            json={"name": "Member Rename Attempt"},
            headers=self.headers_a,
        )
        self.assertEqual(member_put.status_code, 403)

        # Admin can rename organization
        admin_put = self.client.put(
            "/organizations/current",
            json={"name": "Org Alpha Renamed"},
            headers=self.headers_a_admin,
        )
        self.assertEqual(admin_put.status_code, 200)
        self.assertEqual(admin_put.json()["name"], "Org Alpha Renamed")
        self.assertEqual(admin_put.json()["slug"], "org-alpha-renamed")

        # Members list is strictly tenant-scoped
        members_res = self.client.get("/organizations/members", headers=self.headers_a)
        self.assertEqual(members_res.status_code, 200)
        member_ids = {m["id"] for m in members_res.json()}
        self.assertEqual(member_ids, {self.user_a.id, self.user_a_admin.id})
        self.assertNotIn(self.user_b.id, member_ids)

    def test_unassigned_user_rejected_on_org_endpoints(self):
        self.assertEqual(self.client.get("/organizations/current", headers=self.headers_no_org).status_code, 400)
        self.assertEqual(
            self.client.put("/organizations/current", json={"name": "X"}, headers=self.headers_no_org).status_code,
            400,
        )
        self.assertEqual(self.client.get("/organizations/members", headers=self.headers_no_org).status_code, 400)
