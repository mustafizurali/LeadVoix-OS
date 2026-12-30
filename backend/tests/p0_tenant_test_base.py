from datetime import date
from decimal import Decimal
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.database import Base, get_db
from backend.app.main import app
from backend.app.models.agent import Agent
from backend.app.models.agent_call import AgentCall
from backend.app.models.agent_knowledge import AgentKnowledge
from backend.app.models.company import Company
from backend.app.models.contact import Contact
from backend.app.models.deal import Deal
from backend.app.models.follow_up_task import FollowUpTask
from backend.app.models.lead import Lead
from backend.app.models.organization import Organization
from backend.app.models.pipeline import Pipeline
from backend.app.models.pipeline_stage import PipelineStage
from backend.app.models.task import Task
from backend.app.models.user import User
from backend.app.utils.security import create_access_token


class P0TenantTestBase(unittest.TestCase):
    """Isolated SQLite in-memory TestClient harness with multi-tenant users and entity factories."""

    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        saas_tables = [t for t in Base.metadata.sorted_tables if t.schema != "jarvis"]
        Base.metadata.create_all(bind=self.engine, tables=saas_tables)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.db = self.SessionLocal()

        def override_get_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

        self.org_a = Organization(name="Org Alpha", slug="org-alpha", plan="starter")
        self.org_b = Organization(name="Org Beta", slug="org-beta", plan="starter")
        self.db.add_all([self.org_a, self.org_b])
        self.db.commit()
        self.db.refresh(self.org_a)
        self.db.refresh(self.org_b)

        self.user_a = self._create_user("alpha-member@example.com", "Alpha Member", self.org_a.id, role="member")
        self.user_a_admin = self._create_user("alpha-admin@example.com", "Alpha Admin", self.org_a.id, role="admin")
        self.user_b = self._create_user("beta-admin@example.com", "Beta Admin", self.org_b.id, role="admin")
        self.user_no_org = self._create_user("no-org@example.com", "Unassigned User", None, role="member")

        self.headers_a = self.auth_headers(self.user_a)
        self.headers_a_admin = self.auth_headers(self.user_a_admin)
        self.headers_b = self.auth_headers(self.user_b)
        self.headers_no_org = self.auth_headers(self.user_no_org)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()

    def _create_user(self, email: str, name: str, organization_id: int | None, role: str = "member") -> User:
        user = User(
            name=name,
            email=email,
            hashed_password="not-used-in-jwt-tests",
            role=role,
            organization_id=organization_id,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    @staticmethod
    def auth_headers(user: User) -> dict[str, str]:
        token = create_access_token({"sub": str(user.id), "purpose": "access"})
        return {"Authorization": f"Bearer {token}"}

    def create_company(self, organization_id: int | None, name: str = "Acme Corp") -> Company:
        company = Company(name=name, organization_id=organization_id, status="active")
        self.db.add(company)
        self.db.commit()
        self.db.refresh(company)
        return company

    def create_contact(
        self,
        organization_id: int,
        first_name: str = "Jane",
        email: str = "jane@example.com",
        company_id: int | None = None,
    ) -> Contact:
        contact = Contact(
            first_name=first_name,
            last_name="Doe",
            email=email,
            phone="+14155550100",
            phone_normalized="+14155550100",
            company_id=company_id,
            status="new",
            organization_id=organization_id,
        )
        self.db.add(contact)
        self.db.commit()
        self.db.refresh(contact)
        return contact

    def create_lead(
        self,
        organization_id: int | None,
        first_name: str = "Alex",
        email: str = "alex@example.com",
        phone: str = "+14155550199",
    ) -> Lead:
        lead = Lead(
            first_name=first_name,
            last_name="Prospect",
            email=email,
            phone=phone,
            phone_normalized=phone,
            source="manual",
            status="new",
            organization_id=organization_id,
        )
        self.db.add(lead)
        self.db.commit()
        self.db.refresh(lead)
        return lead

    def create_pipeline(self, organization_id: int, name: str = "Sales Pipeline", is_default: bool = False) -> Pipeline:
        pipeline = Pipeline(
            name=name,
            is_default=is_default,
            is_active=True,
            organization_id=organization_id,
        )
        self.db.add(pipeline)
        self.db.commit()
        self.db.refresh(pipeline)
        return pipeline

    def create_stage(
        self,
        pipeline_id: int,
        name: str = "Qualified",
        position: int = 0,
        stage_type: str = "NORMAL",
    ) -> PipelineStage:
        stage = PipelineStage(
            pipeline_id=pipeline_id,
            name=name,
            position=position,
            stage_type=stage_type,
            probability=50.0,
            sla_days=3,
            is_active=True,
        )
        self.db.add(stage)
        self.db.commit()
        self.db.refresh(stage)
        return stage

    def create_deal(
        self,
        organization_id: int,
        title: str = "Enterprise Deal",
        status: str = "OPEN",
        pipeline_id: int | None = None,
        stage_id: int | None = None,
    ) -> Deal:
        deal = Deal(
            title=title,
            amount=Decimal("1000.00"),
            currency="USD",
            status=status,
            pipeline_id=pipeline_id,
            stage_id=stage_id,
            organization_id=organization_id,
        )
        self.db.add(deal)
        self.db.commit()
        self.db.refresh(deal)
        return deal

    def create_task(
        self,
        organization_id: int,
        created_by: int,
        title: str = "Follow up",
        status: str = "TODO",
        due_date: date | None = None,
    ) -> Task:
        task = Task(
            title=title,
            priority="MEDIUM",
            status=status,
            due_date=due_date,
            organization_id=organization_id,
            created_by=created_by,
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        return task

    def create_agent(self, organization_id: int, name: str = "Alpha Agent") -> Agent:
        agent = Agent(
            name=name,
            voice="alloy",
            language="en",
            is_active=True,
            organization_id=organization_id,
        )
        self.db.add(agent)
        self.db.commit()
        self.db.refresh(agent)
        return agent

    def create_knowledge(self, agent_id: int, title: str = "Pricing FAQ") -> AgentKnowledge:
        knowledge = AgentKnowledge(
            agent_id=agent_id,
            title=title,
            content="Starter plan is $49/mo.",
            source_type="manual",
            is_active=True,
        )
        self.db.add(knowledge)
        self.db.commit()
        self.db.refresh(knowledge)
        return knowledge

    def create_agent_call(self, organization_id: int, agent_id: int, caller_phone: str = "+14155550111") -> AgentCall:
        call = AgentCall(
            organization_id=organization_id,
            agent_id=agent_id,
            caller_phone=caller_phone,
            caller_phone_normalized=caller_phone,
            status="completed",
        )
        self.db.add(call)
        self.db.commit()
        self.db.refresh(call)
        return call

    def create_follow_up_task(self, organization_id: int, agent_call_id: int, title: str = "Send proposal") -> FollowUpTask:
        task = FollowUpTask(
            organization_id=organization_id,
            agent_call_id=agent_call_id,
            title=title,
            priority="medium",
            status="pending",
            is_completed=False,
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        return task
