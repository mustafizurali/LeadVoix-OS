from backend.app.models.agent import Agent
from backend.app.models.agent_knowledge import AgentKnowledge
from backend.app.models.follow_up_task import FollowUpTask
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class P0AgentTenantIsolationTests(P0TenantTestBase):
    def test_agent_org_a_crud_and_organization_assignment(self):
        create_res = self.client.post(
            "/agents",
            json={"name": "Alpha Receptionist", "voice": "alloy", "language": "en"},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 201)
        agent_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["organization_id"], self.org_a.id)

        get_res = self.client.get(f"/agents/{agent_id}", headers=self.headers_a)
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["name"], "Alpha Receptionist")

        put_res = self.client.put(f"/agents/{agent_id}", json={"name": "Updated Agent"}, headers=self.headers_a)
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["name"], "Updated Agent")

        self.assertEqual(self.client.delete(f"/agents/{agent_id}", headers=self.headers_a).status_code, 403)
        del_res = self.client.delete(f"/agents/{agent_id}", headers=self.headers_a_admin)
        self.assertEqual(del_res.status_code, 204)
        self.assertIsNone(self.db.query(Agent).filter(Agent.id == agent_id).first())

    def test_agent_list_isolated_by_organization(self):
        agent_a = self.create_agent(self.org_a.id, name="Alpha Agent")
        self.create_agent(self.org_b.id, name="Beta Agent")

        res_a = self.client.get("/agents", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual([item["id"] for item in res_a.json()], [agent_a.id])

    def test_agent_cross_tenant_get_put_delete_rejected(self):
        agent_a = self.create_agent(self.org_a.id, name="Protected Agent")

        self.assertEqual(self.client.get(f"/agents/{agent_a.id}", headers=self.headers_b).status_code, 404)
        self.assertEqual(
            self.client.put(f"/agents/{agent_a.id}", json={"name": "Hijacked"}, headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/agents/{agent_a.id}", headers=self.headers_b).status_code, 404)

    def test_agent_unauthenticated_and_invalid_input_rejected(self):
        self.assertEqual(self.client.get("/agents").status_code, 401)
        self.assertEqual(self.client.post("/agents", json={"name": "NoAuth"}).status_code, 401)
        self.assertEqual(self.client.post("/agents", json={}, headers=self.headers_a).status_code, 422)

    def test_agent_user_without_organization_rejected(self):
        agent_a = self.create_agent(self.org_a.id, name="Alpha Agent")
        self.assertEqual(self.client.get("/agents", headers=self.headers_no_org).status_code, 400)
        self.assertEqual(self.client.post("/agents", json={"name": "NoOrg"}, headers=self.headers_no_org).status_code, 400)
        self.assertEqual(self.client.get(f"/agents/{agent_a.id}", headers=self.headers_no_org).status_code, 400)
        self.assertEqual(
            self.client.put(f"/agents/{agent_a.id}", json={"name": "X"}, headers=self.headers_no_org).status_code,
            400,
        )
        self.assertEqual(self.client.delete(f"/agents/{agent_a.id}", headers=self.headers_no_org).status_code, 400)

    def test_agent_db_integrity_preserved_after_rejected_cross_tenant_mutations(self):
        agent_a = self.create_agent(self.org_a.id, name="Immutable Agent")
        self.client.put(f"/agents/{agent_a.id}", json={"name": "Tampered"}, headers=self.headers_b)
        self.client.delete(f"/agents/{agent_a.id}", headers=self.headers_b)

        self.db.expire_all()
        persisted = self.db.query(Agent).filter(Agent.id == agent_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.name, "Immutable Agent")


class P0AgentKnowledgeTenantIsolationTests(P0TenantTestBase):
    def test_agent_knowledge_org_a_crud(self):
        agent_a = self.create_agent(self.org_a.id)

        create_res = self.client.post(
            f"/agents/{agent_a.id}/knowledge",
            json={"title": "Hours", "content": "Open 9am to 5pm."},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 201)
        knowledge_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["agent_id"], agent_a.id)

        list_res = self.client.get(f"/agents/{agent_a.id}/knowledge", headers=self.headers_a)
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual([item["id"] for item in list_res.json()], [knowledge_id])

        get_res = self.client.get(f"/agents/{agent_a.id}/knowledge/{knowledge_id}", headers=self.headers_a)
        self.assertEqual(get_res.status_code, 200)

        put_res = self.client.put(
            f"/agents/{agent_a.id}/knowledge/{knowledge_id}",
            json={"title": "Updated Hours"},
            headers=self.headers_a,
        )
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["title"], "Updated Hours")

        self.assertEqual(self.client.delete(f"/agents/{agent_a.id}/knowledge/{knowledge_id}", headers=self.headers_a).status_code, 403)
        del_res = self.client.delete(f"/agents/{agent_a.id}/knowledge/{knowledge_id}", headers=self.headers_a_admin)
        self.assertEqual(del_res.status_code, 204)
        self.assertIsNone(self.db.query(AgentKnowledge).filter(AgentKnowledge.id == knowledge_id).first())

    def test_agent_knowledge_cross_tenant_create_and_list_rejected(self):
        agent_a = self.create_agent(self.org_a.id)
        self.create_knowledge(agent_a.id)

        self.assertEqual(
            self.client.post(
                f"/agents/{agent_a.id}/knowledge",
                json={"title": "Injected", "content": "Evil"},
                headers=self.headers_b,
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get(f"/agents/{agent_a.id}/knowledge", headers=self.headers_b).status_code, 404)

    def test_agent_knowledge_cross_tenant_get_put_delete_rejected(self):
        agent_a = self.create_agent(self.org_a.id)
        knowledge_a = self.create_knowledge(agent_a.id, title="Protected FAQ")

        self.assertEqual(
            self.client.get(f"/agents/{agent_a.id}/knowledge/{knowledge_a.id}", headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                f"/agents/{agent_a.id}/knowledge/{knowledge_a.id}",
                json={"title": "Hacked"},
                headers=self.headers_b,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(f"/agents/{agent_a.id}/knowledge/{knowledge_a.id}", headers=self.headers_b).status_code,
            404,
        )

    def test_agent_knowledge_mismatched_agent_id_rejected(self):
        agent_a = self.create_agent(self.org_a.id, name="Alpha")
        agent_b = self.create_agent(self.org_b.id, name="Beta")
        knowledge_a = self.create_knowledge(agent_a.id, title="Alpha Secret")

        self.assertEqual(
            self.client.get(f"/agents/{agent_b.id}/knowledge/{knowledge_a.id}", headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                f"/agents/{agent_b.id}/knowledge/{knowledge_a.id}",
                json={"title": "Cross Agent Hack"},
                headers=self.headers_b,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(f"/agents/{agent_b.id}/knowledge/{knowledge_a.id}", headers=self.headers_b).status_code,
            404,
        )

    def test_agent_knowledge_unauthenticated_and_invalid_input_rejected(self):
        agent_a = self.create_agent(self.org_a.id)
        self.assertEqual(self.client.get(f"/agents/{agent_a.id}/knowledge").status_code, 401)
        self.assertEqual(
            self.client.post(f"/agents/{agent_a.id}/knowledge", json={"title": "T", "content": "C"}).status_code,
            401,
        )
        self.assertEqual(self.client.post(f"/agents/{agent_a.id}/knowledge", json={}, headers=self.headers_a).status_code, 422)

    def test_agent_knowledge_db_integrity_preserved_after_rejected_mutations(self):
        agent_a = self.create_agent(self.org_a.id)
        knowledge_a = self.create_knowledge(agent_a.id, title="Immutable FAQ")

        self.client.put(
            f"/agents/{agent_a.id}/knowledge/{knowledge_a.id}",
            json={"title": "Tampered"},
            headers=self.headers_b,
        )
        self.client.delete(f"/agents/{agent_a.id}/knowledge/{knowledge_a.id}", headers=self.headers_b)

        self.db.expire_all()
        persisted = self.db.query(AgentKnowledge).filter(AgentKnowledge.id == knowledge_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.title, "Immutable FAQ")


class P0FollowUpTaskTenantIsolationTests(P0TenantTestBase):
    def test_follow_up_task_org_a_create_list_and_update_completion(self):
        agent_a = self.create_agent(self.org_a.id)
        call_a = self.create_agent_call(self.org_a.id, agent_a.id)

        create_res = self.client.post(
            f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks",
            json={"title": "Send quote", "priority": "high"},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 201)
        task_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["organization_id"], self.org_a.id)
        self.assertEqual(create_res.json()["agent_call_id"], call_a.id)

        list_res = self.client.get(f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks", headers=self.headers_a)
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual([item["id"] for item in list_res.json()], [task_id])

        put_res = self.client.put(
            f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks/{task_id}",
            json={"is_completed": True, "status": "completed"},
            headers=self.headers_a,
        )
        self.assertEqual(put_res.status_code, 200)
        self.assertTrue(put_res.json()["is_completed"])
        self.assertIsNotNone(put_res.json()["completed_at"])

    def test_follow_up_task_cross_tenant_create_and_list_rejected(self):
        agent_a = self.create_agent(self.org_a.id)
        call_a = self.create_agent_call(self.org_a.id, agent_a.id)
        self.create_follow_up_task(self.org_a.id, call_a.id)

        self.assertEqual(
            self.client.post(
                f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks",
                json={"title": "Injected Task"},
                headers=self.headers_b,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks", headers=self.headers_b).status_code,
            404,
        )

    def test_follow_up_task_cross_tenant_update_rejected(self):
        agent_a = self.create_agent(self.org_a.id)
        call_a = self.create_agent_call(self.org_a.id, agent_a.id)
        task_a = self.create_follow_up_task(self.org_a.id, call_a.id, title="Protected Follow-up")

        res = self.client.put(
            f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks/{task_a.id}",
            json={"title": "Hacked Follow-up"},
            headers=self.headers_b,
        )
        self.assertEqual(res.status_code, 404)

        self.db.expire_all()
        self.assertEqual(
            self.db.query(FollowUpTask).filter(FollowUpTask.id == task_a.id).first().title,
            "Protected Follow-up",
        )

    def test_follow_up_task_mismatched_agent_call_boundary_rejected(self):
        agent_a = self.create_agent(self.org_a.id, name="Alpha")
        call_a = self.create_agent_call(self.org_a.id, agent_a.id)
        task_a = self.create_follow_up_task(self.org_a.id, call_a.id)

        agent_b = self.create_agent(self.org_b.id, name="Beta")
        call_b = self.create_agent_call(self.org_b.id, agent_b.id)

        self.assertEqual(
            self.client.get(f"/agents/{agent_b.id}/calls/{call_a.id}/follow-up-tasks", headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                f"/agents/{agent_b.id}/calls/{call_b.id}/follow-up-tasks/{task_a.id}",
                json={"title": "Cross Call Tamper"},
                headers=self.headers_b,
            ).status_code,
            404,
        )

    def test_follow_up_task_unauthenticated_invalid_input_and_no_org_rejected(self):
        agent_a = self.create_agent(self.org_a.id)
        call_a = self.create_agent_call(self.org_a.id, agent_a.id)

        self.assertEqual(self.client.get(f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks").status_code, 401)
        self.assertEqual(
            self.client.post(f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks", json={"title": "NoAuth"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks",
                json={},
                headers=self.headers_a,
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.get(f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks", headers=self.headers_no_org).status_code,
            400,
        )

    def test_follow_up_task_ignores_client_supplied_organization_and_call_ids(self):
        agent_a = self.create_agent(self.org_a.id)
        call_a = self.create_agent_call(self.org_a.id, agent_a.id)
        agent_b = self.create_agent(self.org_b.id)
        call_b = self.create_agent_call(self.org_b.id, agent_b.id)

        res = self.client.post(
            f"/agents/{agent_a.id}/calls/{call_a.id}/follow-up-tasks",
            json={"title": "Scoped Task", "organization_id": self.org_b.id, "agent_call_id": call_b.id},
            headers=self.headers_a,
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["organization_id"], self.org_a.id)
        self.assertEqual(res.json()["agent_call_id"], call_a.id)
