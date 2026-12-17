from backend.tests.p0_tenant_test_base import P0TenantTestBase


class DestructiveRBACTests(P0TenantTestBase):
    def setUp(self):
        super().setUp()
        self.user_a_owner = self._create_user("alpha-owner@example.com", "Alpha Owner", self.org_a.id, role="owner")
        self.headers_a_owner = self.auth_headers(self.user_a_owner)

    def test_member_denied_403_on_all_destructive_endpoints(self):
        lead = self.create_lead(self.org_a.id)
        contact = self.create_contact(self.org_a.id)
        company = self.create_company(self.org_a.id)
        pipe = self.create_pipeline(self.org_a.id)
        stage = self.create_stage(pipe.id, position=0)
        deal = self.create_deal(self.org_a.id, pipeline_id=pipe.id, stage_id=stage.id)
        task = self.create_task(self.org_a.id, self.user_a.id)
        agent = self.create_agent(self.org_a.id)
        knowledge = self.create_knowledge(agent.id)
        call = self.create_agent_call(self.org_a.id, agent.id)

        paths = [
            f"/leads/{lead.id}",
            f"/contacts/{contact.id}",
            f"/companies/{company.id}",
            f"/deals/{deal.id}",
            f"/tasks/{task.id}",
            f"/pipelines/stages/{stage.id}",
            f"/pipelines/{pipe.id}",
            f"/agents/{agent.id}/knowledge/{knowledge.id}",
            f"/agents/{agent.id}/calls/{call.id}",
            f"/agents/{agent.id}",
        ]
        for path in paths:
            with self.subTest(path=path):
                res = self.client.delete(path, headers=self.headers_a)
                self.assertEqual(res.status_code, 403)
                self.assertEqual(self.client.delete(path).status_code, 401)
                self.assertEqual(self.client.delete(path, headers=self.headers_no_org).status_code, 400)

    def test_owner_and_admin_allowed_same_org_delete_and_cross_tenant_admin_gets_404(self):
        lead_a = self.create_lead(self.org_a.id)
        company_a = self.create_company(self.org_a.id)
        pipe_a = self.create_pipeline(self.org_a.id)
        stage_a = self.create_stage(pipe_a.id, position=0)
        agent_a = self.create_agent(self.org_a.id)

        # Cross-tenant admin (Org B) must get 404, never leaking or deleting Org A resources
        for path in (
            f"/leads/{lead_a.id}",
            f"/companies/{company_a.id}",
            f"/pipelines/stages/{stage_a.id}",
            f"/pipelines/{pipe_a.id}",
            f"/agents/{agent_a.id}",
        ):
            with self.subTest(cross_tenant_path=path):
                self.assertEqual(self.client.delete(path, headers=self.headers_b).status_code, 404)

        # Owner allowed
        self.assertEqual(self.client.delete(f"/leads/{lead_a.id}", headers=self.headers_a_owner).status_code, 200)
        self.assertEqual(self.client.delete(f"/pipelines/stages/{stage_a.id}", headers=self.headers_a_owner).status_code, 200)

        # Admin allowed
        self.assertEqual(self.client.delete(f"/companies/{company_a.id}", headers=self.headers_a_admin).status_code, 200)
        self.assertEqual(self.client.delete(f"/pipelines/{pipe_a.id}", headers=self.headers_a_admin).status_code, 200)
        self.assertEqual(self.client.delete(f"/agents/{agent_a.id}", headers=self.headers_a_admin).status_code, 204)
