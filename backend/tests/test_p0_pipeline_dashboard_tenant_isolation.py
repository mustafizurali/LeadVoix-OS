from datetime import date, timedelta

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.models.pipeline import Pipeline
from backend.app.models.pipeline_stage import PipelineStage
from backend.tests.p0_tenant_test_base import P0TenantTestBase


class P0PipelineTenantIsolationTests(P0TenantTestBase):
    def test_pipeline_org_a_crud_and_organization_assignment(self):
        create_res = self.client.post(
            "/pipelines/",
            json={"name": "Alpha Sales", "is_default": True},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 200)
        pipeline_id = create_res.json()["id"]
        self.assertEqual(create_res.json()["organization_id"], self.org_a.id)

        put_res = self.client.put(
            f"/pipelines/{pipeline_id}",
            json={"name": "Alpha Enterprise"},
            headers=self.headers_a,
        )
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["name"], "Alpha Enterprise")

        self.assertEqual(self.client.delete(f"/pipelines/{pipeline_id}", headers=self.headers_a).status_code, 403)
        del_res = self.client.delete(f"/pipelines/{pipeline_id}", headers=self.headers_a_admin)
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(self.db.query(Pipeline).filter(Pipeline.id == pipeline_id).first())

    def test_pipeline_list_isolated_by_organization(self):
        pipe_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")
        self.create_pipeline(self.org_b.id, name="Beta Pipe")

        res_a = self.client.get("/pipelines/", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual([item["id"] for item in res_a.json()["items"]], [pipe_a.id])

    def test_pipeline_default_toggle_isolated_by_organization(self):
        pipe_b = self.create_pipeline(self.org_b.id, name="Beta Default", is_default=True)
        res_a = self.client.post(
            "/pipelines/",
            json={"name": "Alpha Default", "is_default": True},
            headers=self.headers_a,
        )
        self.assertEqual(res_a.status_code, 200)

        self.db.expire_all()
        self.assertTrue(self.db.query(Pipeline).filter(Pipeline.id == pipe_b.id).first().is_default)

    def test_pipeline_cross_tenant_update_and_delete_rejected(self):
        pipe_a = self.create_pipeline(self.org_a.id, name="Protected Pipe")

        self.assertEqual(
            self.client.put(f"/pipelines/{pipe_a.id}", json={"name": "Hacked"}, headers=self.headers_b).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/pipelines/{pipe_a.id}", headers=self.headers_b).status_code, 404)

        self.db.expire_all()
        persisted = self.db.query(Pipeline).filter(Pipeline.id == pipe_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.name, "Protected Pipe")

    def test_pipeline_stage_org_a_crud_and_duplicate_position_rejected(self):
        pipe_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")

        create_res = self.client.post(
            f"/pipelines/{pipe_a.id}/stages",
            json={"name": "Discovery", "position": 0, "stage_type": "NORMAL", "probability": 25.0},
            headers=self.headers_a,
        )
        self.assertEqual(create_res.status_code, 200)
        stage_id = create_res.json()["id"]

        dup_res = self.client.post(
            f"/pipelines/{pipe_a.id}/stages",
            json={"name": "Duplicate Pos", "position": 0},
            headers=self.headers_a,
        )
        self.assertEqual(dup_res.status_code, 400)

        list_res = self.client.get(f"/pipelines/{pipe_a.id}/stages", headers=self.headers_a)
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual([item["id"] for item in list_res.json()["items"]], [stage_id])

        put_res = self.client.put(
            f"/pipelines/stages/{stage_id}",
            json={"name": "Qualified", "probability": 60.0},
            headers=self.headers_a,
        )
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(put_res.json()["name"], "Qualified")

        self.assertEqual(self.client.delete(f"/pipelines/stages/{stage_id}", headers=self.headers_a).status_code, 403)
        del_res = self.client.delete(f"/pipelines/stages/{stage_id}", headers=self.headers_a_admin)
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(self.db.query(PipelineStage).filter(PipelineStage.id == stage_id).first())

    def test_pipeline_stage_cross_tenant_create_and_list_rejected(self):
        pipe_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")
        self.create_stage(pipe_a.id, name="Alpha Stage", position=0)

        self.assertEqual(
            self.client.post(
                f"/pipelines/{pipe_a.id}/stages",
                json={"name": "Injected Stage", "position": 1},
                headers=self.headers_b,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/pipelines/{pipe_a.id}/stages", headers=self.headers_b).status_code,
            404,
        )

    def test_pipeline_stage_cross_tenant_update_and_delete_rejected(self):
        pipe_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")
        stage_a = self.create_stage(pipe_a.id, name="Protected Stage", position=0)

        self.assertEqual(
            self.client.put(
                f"/pipelines/stages/{stage_a.id}",
                json={"name": "Hacked Stage"},
                headers=self.headers_b,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(f"/pipelines/stages/{stage_a.id}", headers=self.headers_b).status_code,
            404,
        )

        self.db.expire_all()
        persisted = self.db.query(PipelineStage).filter(PipelineStage.id == stage_a.id).first()
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.name, "Protected Stage")

    def test_pipeline_and_stage_unauthenticated_and_invalid_input_rejected(self):
        pipe_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")
        self.assertEqual(self.client.get("/pipelines/").status_code, 401)
        self.assertEqual(self.client.post("/pipelines/", json={"name": "NoAuth"}).status_code, 401)
        self.assertEqual(self.client.post(f"/pipelines/{pipe_a.id}/stages", json={"name": "S", "position": 0}).status_code, 401)
        self.assertEqual(self.client.post("/pipelines/", json={}, headers=self.headers_a).status_code, 422)
        self.assertEqual(
            self.client.post(
                f"/pipelines/{pipe_a.id}/stages",
                json={"name": "Bad", "position": -1},
                headers=self.headers_a,
            ).status_code,
            422,
        )

    def test_pipeline_and_stage_user_without_organization_rejected(self):
        pipe_a = self.create_pipeline(self.org_a.id, name="Alpha Pipe")
        self.assertEqual(self.client.get("/pipelines/", headers=self.headers_no_org).status_code, 400)
        self.assertEqual(self.client.post("/pipelines/", json={"name": "NoOrg"}, headers=self.headers_no_org).status_code, 400)
        self.assertEqual(self.client.get(f"/pipelines/{pipe_a.id}/stages", headers=self.headers_no_org).status_code, 400)


class P0DashboardTenantIsolationTests(P0TenantTestBase):
    def test_dashboard_stats_scoped_to_authenticated_organization_only(self):
        # Org A records
        self.create_lead(self.org_a.id, email="a1@example.com")
        self.create_contact(self.org_a.id, email="ca1@example.com")
        self.create_company(self.org_a.id, name="Alpha Co")
        self.create_deal(self.org_a.id, title="Open Deal", status="OPEN")
        self.create_deal(self.org_a.id, title="Won Deal", status="WON")
        self.create_task(self.org_a.id, self.user_a.id, title="Overdue Task", status="TODO", due_date=date.today() - timedelta(days=1))
        self.create_task(self.org_a.id, self.user_a.id, title="Done Task", status="DONE")

        # Org B records (must NOT bleed into Org A stats)
        self.create_lead(self.org_b.id, email="b1@example.com")
        self.create_lead(self.org_b.id, email="b2@example.com")
        self.create_contact(self.org_b.id, email="cb1@example.com")
        self.create_company(self.org_b.id, name="Beta Co")
        self.create_deal(self.org_b.id, title="Beta Lost", status="LOST")
        self.create_task(self.org_b.id, self.user_b.id, title="Beta In Progress", status="IN_PROGRESS")

        res_a = self.client.get("/dashboard/stats", headers=self.headers_a)
        self.assertEqual(res_a.status_code, 200)
        stats = res_a.json()
        self.assertEqual(stats["total_leads"], 1)
        self.assertEqual(stats["total_contacts"], 1)
        self.assertEqual(stats["total_companies"], 1)
        self.assertEqual(stats["total_deals"], 2)
        self.assertEqual(stats["open_deals"], 1)
        self.assertEqual(stats["won_deals"], 1)
        self.assertEqual(stats["lost_deals"], 0)
        self.assertEqual(stats["total_tasks"], 2)
        self.assertEqual(stats["todo_tasks"], 1)
        self.assertEqual(stats["in_progress_tasks"], 0)
        self.assertEqual(stats["completed_tasks"], 1)
        self.assertEqual(stats["overdue_tasks"], 1)

    def test_dashboard_stats_unauthenticated_rejected(self):
        self.assertEqual(self.client.get("/dashboard/stats").status_code, 401)

    def test_dashboard_stats_user_without_organization_returns_http_400(self):
        non_raising_client = TestClient(app, raise_server_exceptions=False)
        res = non_raising_client.get("/dashboard/stats", headers=self.headers_no_org)
        self.assertEqual(res.status_code, 400)
