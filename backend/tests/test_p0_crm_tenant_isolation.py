from backend.app.models.company import Company
from backend.app.models.contact import Contact
from backend.app.models.deal import Deal
from backend.app.models.lead import Lead
from backend.app.models.task import Task
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class P0LeadTenantIsolationTests(P0TenantTestBase):
    def test_lead_org_a_crud_and_organization_assignment(self):
        create_res = self.client.post(
            "/leads/",
            json={"first_name": "Sam", "last_name": "Taylor", "email": "sam@example.com", "phone": "+14155550123"},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 200)
        lead_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["organization_id"], self.org_a.id)

        get_res = self.client.get(f"/leads/{lead_id}", headers=self.headers_a)
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["first_name"], "Sam")

        put_res = self.client.put(f"/leads/{lead_id}", json={"status": "qualified"}, headers=self.headers_a)
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["status"], "qualified")

        self.assertEqual(self.client.delete(f"/leads/{lead_id}", headers=self.headers_a).status_code, 403)
        del_res = self.client.delete(f"/leads/{lead_id}", headers=self.headers_a_admin)
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(self.db.query(Lead).filter(Lead.id == lead_id).first())

    def test_lead_list_and_calls_isolated_by_organization(self):
        lead_a = self.create_lead(self.org_a.id, first_name="AlphaLead", email="a@example.com", phone="+14155550111")
        self.create_lead(self.org_b.id, first_name="BetaLead", email="b@example.com", phone="+14155550222")
        agent_a = self.create_agent(self.org_a.id, name="Alpha Agent")
        agent_b = self.create_agent(self.org_b.id, name="Beta Agent")
        call_a = self.create_agent_call(self.org_a.id, agent_a.id)
        self.create_agent_call(self.org_b.id, agent_b.id)

        list_a = self.client.get("/leads/", headers=self.headers_a)
        self.assertEqual(list_a.status_code, 200)
        self.assertEqual([item["id"] for item in list_a.json()["items"]], [lead_a.id])

        calls_a = self.client.get(f"/leads/{lead_a.id}/calls", headers=self.headers_a)
        self.assertEqual(calls_a.status_code, 200)
        self.assertEqual([item["id"] for item in calls_a.json()], [call_a.id])

    def test_lead_cross_tenant_get_put_delete_calls_convert_rejected(self):
        lead_a = self.create_lead(self.org_a.id, first_name="ProtectedLead")

        self.assertEqual(self.client.get(f"/leads/{lead_a.id}", headers=self.headers_b).status_code, 404)
        self.assertEqual(
            self.client.put(f"/leads/{lead_a.id}", json={"first_name": "Hacked"}, headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/leads/{lead_a.id}", headers=self.headers_b).status_code, 404)
        self.assertEqual(self.client.get(f"/leads/{lead_a.id}/calls", headers=self.headers_b).status_code, 404)
        self.assertEqual(
            self.client.post(f"/leads/{lead_a.id}/convert", json={}, headers=self.headers_b).status_code,
            404,
        )

        self.db.expire_all()
        persisted = self.db.query(Lead).filter(Lead.id == lead_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.first_name, "ProtectedLead")

    def test_lead_unauthenticated_and_invalid_input_rejected(self):
        self.assertEqual(self.client.get("/leads/").status_code, 401)
        self.assertEqual(self.client.post("/leads/", json={"first_name": "NoAuth"}).status_code, 401)
        self.assertEqual(self.client.post("/leads/", json={}, headers=self.headers_a).status_code, 422)
        self.assertEqual(
            self.client.post("/leads/", json={"first_name": "Bad", "email": "not-an-email"}, headers=self.headers_a).status_code,
            422,
        )

    def test_lead_convert_cross_tenant_contact_company_pipeline_owner_rejected(self):
        lead_a = self.create_lead(self.org_a.id)
        contact_b = self.create_contact(self.org_b.id, email="b-contact@example.com")
        company_b = self.create_company(self.org_b.id, name="Beta Co")
        pipeline_b = self.create_pipeline(self.org_b.id, name="Beta Pipe")
        stage_b = self.create_stage(pipeline_b.id, name="Stage B", position=0)
        pipeline_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")
        stage_a = self.create_stage(pipeline_a.id, name="Stage A", position=0)

        self.assertEqual(
            self.client.post(
                f"/leads/{lead_a.id}/convert",
                json={"contact_id": contact_b.id},
                headers=self.headers_a,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/leads/{lead_a.id}/convert",
                json={"company_id": company_b.id},
                headers=self.headers_a,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/leads/{lead_a.id}/convert",
                json={"deal_data": {"pipeline_id": pipeline_b.id, "stage_id": stage_b.id}},
                headers=self.headers_a,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/leads/{lead_a.id}/convert",
                json={"deal_data": {"pipeline_id": pipeline_a.id, "stage_id": stage_a.id, "owner_id": self.user_b.id}},
                headers=self.headers_a,
            ).status_code,
            404,
        )

    def test_lead_convert_wrong_pipeline_stage_rejected_and_db_rolled_back(self):
        lead_a = self.create_lead(self.org_a.id, email="rollback@example.com")
        pipe_1 = self.create_pipeline(self.org_a.id, name="Pipe 1")
        pipe_2 = self.create_pipeline(self.org_a.id, name="Pipe 2")
        stage_pipe_2 = self.create_stage(pipe_2.id, name="Other Stage", position=0)

        res = self.client.post(
            f"/leads/{lead_a.id}/convert",
            json={"deal_data": {"pipeline_id": pipe_1.id, "stage_id": stage_pipe_2.id}},
            headers=self.headers_a,
        )
        self.assertEqual(res.status_code, 400)

        self.db.expire_all()
        self.assertEqual(self.db.query(Lead).filter(Lead.id == lead_a.id).first().status, "new")
        self.assertEqual(self.db.query(Contact).filter(Contact.organization_id == self.org_a.id).count(), 0)
        self.assertEqual(self.db.query(Deal).filter(Deal.organization_id == self.org_a.id).count(), 0)

    def test_lead_convert_same_org_succeeds_and_preserves_tenant_integrity(self):
        lead_a = self.create_lead(self.org_a.id, email="convert-ok@example.com")
        pipe_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")
        stage_a = self.create_stage(pipe_a.id, name="Won", position=0, stage_type="WON")

        res = self.client.post(
            f"/leads/{lead_a.id}/convert",
            json={
                "company_name": "Alpha Client Ltd",
                "deal_data": {"title": "Alpha Deal", "pipeline_id": pipe_a.id, "stage_id": stage_a.id},
            },
            headers=self.headers_a,
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["lead"]["status"], "converted")
        self.assertEqual(body["contact"]["organization_id"], self.org_a.id)
        self.assertEqual(body["company"]["organization_id"], self.org_a.id)
        self.assertEqual(body["deal"]["organization_id"], self.org_a.id)
        self.assertEqual(body["deal"]["status"], "WON")

    def test_lead_user_without_organization_rejected_on_read_and_update(self):
        lead_a = self.create_lead(self.org_a.id, first_name="AlphaLead", email="noorg@example.com")
        read_res = self.client.get(f"/leads/{lead_a.id}", headers=self.headers_no_org)
        update_res = self.client.put(
            f"/leads/{lead_a.id}",
            json={"first_name": "Mutated"},
            headers=self.headers_no_org,
        )
        self.assertEqual(read_res.status_code, 400)
        self.assertEqual(update_res.status_code, 400)


class P0ContactTenantIsolationTests(P0TenantTestBase):
    def test_contact_org_a_crud_and_organization_assignment(self):
        create_res = self.client.post(
            "/contacts/",
            json={"first_name": "Chris", "email": "chris@example.com"},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 200)
        contact_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["organization_id"], self.org_a.id)

        put_res = self.client.put(f"/contacts/{contact_id}", json={"status": "active"}, headers=self.headers_a)
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["status"], "active")

        self.assertEqual(self.client.delete(f"/contacts/{contact_id}", headers=self.headers_a).status_code, 403)
        del_res = self.client.delete(f"/contacts/{contact_id}", headers=self.headers_a_admin)
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(self.db.query(Contact).filter(Contact.id == contact_id).first())

    def test_contact_list_isolated_by_organization(self):
        contact_a = self.create_contact(self.org_a.id, first_name="AlphaContact", email="ca@example.com")
        self.create_contact(self.org_b.id, first_name="BetaContact", email="cb@example.com")

        res_a = self.client.get("/contacts/", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual([item["id"] for item in res_a.json()["items"]], [contact_a.id])

    def test_contact_cross_tenant_update_and_delete_rejected(self):
        contact_a = self.create_contact(self.org_a.id, first_name="LockedContact")

        self.assertEqual(
            self.client.put(f"/contacts/{contact_a.id}", json={"first_name": "Tampered"}, headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/contacts/{contact_a.id}", headers=self.headers_b).status_code, 404)

        self.db.expire_all()
        persisted = self.db.query(Contact).filter(Contact.id == contact_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.first_name, "LockedContact")

    def test_contact_cross_tenant_company_id_rejected_on_create_and_update(self):
        company_b = self.create_company(self.org_b.id, name="Beta Company")
        contact_a = self.create_contact(self.org_a.id)

        self.assertEqual(
            self.client.post(
                "/contacts/",
                json={"first_name": "BadLink", "company_id": company_b.id},
                headers=self.headers_a,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                f"/contacts/{contact_a.id}",
                json={"company_id": company_b.id},
                headers=self.headers_a,
            ).status_code,
            404,
        )

    def test_contact_unauthenticated_and_invalid_input_rejected(self):
        self.assertEqual(self.client.get("/contacts/").status_code, 401)
        self.assertEqual(self.client.post("/contacts/", json={"first_name": "NoAuth"}).status_code, 401)
        self.assertEqual(self.client.post("/contacts/", json={}, headers=self.headers_a).status_code, 422)

    def test_contact_user_without_organization_rejected(self):
        self.assertEqual(self.client.get("/contacts/", headers=self.headers_no_org).status_code, 400)
        self.assertEqual(
            self.client.post("/contacts/", json={"first_name": "NoOrg"}, headers=self.headers_no_org).status_code,
            400,
        )


class P0CompanyTenantIsolationTests(P0TenantTestBase):
    def test_company_org_a_crud_and_contacts_list_assignment(self):
        create_res = self.client.post("/companies/", json={"name": "Alpha Inc"}, headers=self.headers_a)
        self.assertEqual(create_res.status_code, 200)
        company_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["organization_id"], self.org_a.id)

        contact_a = self.create_contact(self.org_a.id, company_id=company_id)
        contacts_res = self.client.get(f"/companies/{company_id}/contacts", headers=self.headers_a)
        self.assertEqual(contacts_res.status_code, 200)
        self.assertEqual([item["id"] for item in contacts_res.json()["items"]], [contact_a.id])

        put_res = self.client.put(f"/companies/{company_id}", json={"industry": "SaaS"}, headers=self.headers_a)
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["industry"], "SaaS")

        self.assertEqual(self.client.delete(f"/companies/{company_id}", headers=self.headers_a).status_code, 403)
        del_res = self.client.delete(f"/companies/{company_id}", headers=self.headers_a_admin)
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(self.db.query(Company).filter(Company.id == company_id).first())

    def test_company_list_isolated_by_organization(self):
        company_a = self.create_company(self.org_a.id, name="Alpha Org")
        self.create_company(self.org_b.id, name="Beta Org")

        res_a = self.client.get("/companies/", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual([item["id"] for item in res_a.json()["items"]], [company_a.id])

    def test_company_cross_tenant_update_delete_and_contacts_rejected(self):
        company_a = self.create_company(self.org_a.id, name="Protected Co")

        self.assertEqual(self.client.get(f"/companies/{company_a.id}/contacts", headers=self.headers_b).status_code, 404)
        self.assertEqual(
            self.client.put(f"/companies/{company_a.id}", json={"name": "Hijacked"}, headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/companies/{company_a.id}", headers=self.headers_b).status_code, 404)

    def test_company_unauthenticated_and_invalid_input_rejected(self):
        self.assertEqual(self.client.get("/companies/").status_code, 401)
        self.assertEqual(self.client.post("/companies/", json={"name": "NoAuth"}).status_code, 401)
        self.assertEqual(self.client.post("/companies/", json={}, headers=self.headers_a).status_code, 422)

    def test_company_db_integrity_preserved_after_rejected_cross_tenant_mutations(self):
        company_a = self.create_company(self.org_a.id, name="Immutable Co")
        self.client.put(f"/companies/{company_a.id}", json={"name": "Hacked"}, headers=self.headers_b)
        self.client.delete(f"/companies/{company_a.id}", headers=self.headers_b)

        self.db.expire_all()
        persisted = self.db.query(Company).filter(Company.id == company_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.name, "Immutable Co")

    def test_company_user_without_organization_rejected_on_update_and_delete(self):
        company_a = self.create_company(self.org_a.id, name="Alpha Co")
        put_res = self.client.put(
            f"/companies/{company_a.id}",
            json={"name": "Mutated"},
            headers=self.headers_no_org,
        )
        del_res = self.client.delete(f"/companies/{company_a.id}", headers=self.headers_no_org)
        self.assertEqual(put_res.status_code, 400)
        self.assertEqual(del_res.status_code, 400)


class P0DealTenantIsolationTests(P0TenantTestBase):
    def test_deal_org_a_crud_and_organization_assignment(self):
        pipe_a = self.create_pipeline(self.org_a.id)
        stage_a = self.create_stage(pipe_a.id, position=0)

        create_res = self.client.post(
            "/deals/",
            json={"title": "Alpha Deal", "pipeline_id": pipe_a.id, "stage_id": stage_a.id},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 200)
        deal_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["organization_id"], self.org_a.id)

        self.assertEqual(self.client.get(f"/deals/{deal_id}", headers=self.headers_a).status_code, 200)
        self.assertEqual(
            self.client.put(f"/deals/{deal_id}", json={"title": "Updated Deal"}, headers=self.headers_a).json()["title"],
            "Updated Deal",
        )
        self.assertEqual(self.client.delete(f"/deals/{deal_id}", headers=self.headers_a).status_code, 403)
        self.assertEqual(self.client.delete(f"/deals/{deal_id}", headers=self.headers_a_admin).status_code, 200)
        self.assertIsNone(self.db.query(Deal).filter(Deal.id == deal_id).first())

    def test_deal_list_isolated_by_organization(self):
        deal_a = self.create_deal(self.org_a.id, title="Alpha Deal")
        self.create_deal(self.org_b.id, title="Beta Deal")

        res_a = self.client.get("/deals/", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual([item["id"] for item in res_a.json()["items"]], [deal_a.id])

    def test_deal_cross_tenant_get_put_delete_rejected(self):
        deal_a = self.create_deal(self.org_a.id, title="Protected Deal")

        self.assertEqual(self.client.get(f"/deals/{deal_a.id}", headers=self.headers_b).status_code, 404)
        self.assertEqual(
            self.client.put(f"/deals/{deal_a.id}", json={"title": "Hacked"}, headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/deals/{deal_a.id}", headers=self.headers_b).status_code, 404)

        self.db.expire_all()
        self.assertEqual(self.db.query(Deal).filter(Deal.id == deal_a.id).first().title, "Protected Deal")

    def test_deal_cross_tenant_related_ids_rejected_on_create_and_update(self):
        deal_a = self.create_deal(self.org_a.id)
        pipe_b = self.create_pipeline(self.org_b.id)
        stage_b = self.create_stage(pipe_b.id, position=0)
        lead_b = self.create_lead(self.org_b.id)
        contact_b = self.create_contact(self.org_b.id)
        company_b = self.create_company(self.org_b.id)

        cross_payloads = [
            {"pipeline_id": pipe_b.id},
            {"stage_id": stage_b.id},
            {"lead_id": lead_b.id},
            {"contact_id": contact_b.id},
            {"company_id": company_b.id},
            {"owner_id": self.user_b.id},
        ]
        for extra in cross_payloads:
            with self.subTest(extra=extra):
                self.assertEqual(
                    self.client.post("/deals/", json={"title": "Cross", **extra}, headers=self.headers_a).status_code,
                    404,
                )
                self.assertEqual(
                    self.client.put(f"/deals/{deal_a.id}", json=extra, headers=self.headers_a).status_code,
                    404,
                )

    def test_deal_unauthenticated_invalid_input_and_no_org_rejected(self):
        self.assertEqual(self.client.get("/deals/").status_code, 401)
        self.assertEqual(self.client.post("/deals/", json={"title": "NoAuth"}).status_code, 401)
        self.assertEqual(self.client.post("/deals/", json={}, headers=self.headers_a).status_code, 422)
        self.assertEqual(self.client.get("/deals/", headers=self.headers_no_org).status_code, 400)

    def test_deal_rejects_stage_belonging_to_different_pipeline_on_create_and_update(self):
        pipe_1 = self.create_pipeline(self.org_a.id, name="Pipe 1")
        pipe_2 = self.create_pipeline(self.org_a.id, name="Pipe 2")
        stage_pipe_2 = self.create_stage(pipe_2.id, name="Stage 2", position=0)

        res = self.client.post(
            "/deals/",
            json={"title": "Mismatched Stage", "pipeline_id": pipe_1.id, "stage_id": stage_pipe_2.id},
            headers=self.headers_a,
        )
        self.assertEqual(res.status_code, 400)


class P0TaskTenantIsolationTests(P0TenantTestBase):
    def test_task_org_a_crud_and_organization_assignment(self):
        create_res = self.client.post("/tasks/", json={"title": "Call client"}, headers=self.headers_a)
        self.assertEqual(create_res.status_code, 200)
        body = create_res.json()
        task_id = body["id"]
        self.assertEqual(body["organization_id"], self.org_a.id)
        self.assertEqual(body["created_by"], self.user_a.id)

        self.assertEqual(self.client.get(f"/tasks/{task_id}", headers=self.headers_a).status_code, 200)
        self.assertEqual(
            self.client.put(f"/tasks/{task_id}", json={"status": "DONE"}, headers=self.headers_a).json()["status"],
            "DONE",
        )
        self.assertEqual(self.client.delete(f"/tasks/{task_id}", headers=self.headers_a).status_code, 403)
        self.assertEqual(self.client.delete(f"/tasks/{task_id}", headers=self.headers_a_admin).status_code, 200)
        self.assertIsNone(self.db.query(Task).filter(Task.id == task_id).first())

    def test_task_list_isolated_by_organization(self):
        task_a = self.create_task(self.org_a.id, self.user_a.id, title="Alpha Task")
        self.create_task(self.org_b.id, self.user_b.id, title="Beta Task")

        res_a = self.client.get("/tasks/", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual([item["id"] for item in res_a.json()["items"]], [task_a.id])

    def test_task_cross_tenant_get_put_delete_rejected(self):
        task_a = self.create_task(self.org_a.id, self.user_a.id, title="Protected Task")

        self.assertEqual(self.client.get(f"/tasks/{task_a.id}", headers=self.headers_b).status_code, 404)
        self.assertEqual(
            self.client.put(f"/tasks/{task_a.id}", json={"title": "Hacked"}, headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/tasks/{task_a.id}", headers=self.headers_b).status_code, 404)

    def test_task_cross_tenant_related_ids_and_assignee_rejected(self):
        task_a = self.create_task(self.org_a.id, self.user_a.id)
        deal_b = self.create_deal(self.org_b.id)
        lead_b = self.create_lead(self.org_b.id)
        contact_b = self.create_contact(self.org_b.id)
        company_b = self.create_company(self.org_b.id)

        cross_payloads = [
            {"deal_id": deal_b.id},
            {"lead_id": lead_b.id},
            {"contact_id": contact_b.id},
            {"company_id": company_b.id},
            {"assigned_to": self.user_b.id},
        ]
        for extra in cross_payloads:
            with self.subTest(extra=extra):
                self.assertEqual(
                    self.client.post("/tasks/", json={"title": "Cross", **extra}, headers=self.headers_a).status_code,
                    404,
                )
                self.assertEqual(
                    self.client.put(f"/tasks/{task_a.id}", json=extra, headers=self.headers_a).status_code,
                    404,
                )

    def test_task_unauthenticated_invalid_input_and_no_org_rejected(self):
        self.assertEqual(self.client.get("/tasks/").status_code, 401)
        self.assertEqual(self.client.post("/tasks/", json={"title": "NoAuth"}).status_code, 401)
        self.assertEqual(self.client.post("/tasks/", json={}, headers=self.headers_a).status_code, 422)
        self.assertEqual(self.client.get("/tasks/", headers=self.headers_no_org).status_code, 400)

    def test_task_db_integrity_preserved_after_rejected_cross_tenant_mutations(self):
        task_a = self.create_task(self.org_a.id, self.user_a.id, title="Immutable Task")
        self.client.put(f"/tasks/{task_a.id}", json={"title": "Tampered"}, headers=self.headers_b)
        self.client.delete(f"/tasks/{task_a.id}", headers=self.headers_b)

        self.db.expire_all()
        persisted = self.db.query(Task).filter(Task.id == task_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.title, "Immutable Task")
