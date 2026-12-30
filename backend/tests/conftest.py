import os

os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL=os.environ.get(
        "TEST_DATABASE_URL", "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/proposals_test"
    ),
    COOKIE_SECURE="false",
    SIMULATE_LLM="false",
    ANTHROPIC_API_KEY="",
    OPENAI_API_KEY="",
    NOTES_WEBHOOK_SECRET="",
    EMAIL_CONTACT="hello@koya.example",
    EMBEDDINGS_MODE="simulated",
    AI_DAILY_CAP_USD="3",
    AI_TOTAL_CAP_USD="15",
)

import json
from contextlib import contextmanager
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import SessionLocal, engine
from app.llm import gateway
from app.llm.providers import Completion
from app.main import app
from app.models import Role, User
from app.services.auth import hash_password

PASSWORD = "correct horse battery"
PASSWORD_HASH = hash_password(PASSWORD)

INTAKE = {
    "client_name": "Dana Reyes",
    "client_email": "dana@acme.example",
    "company_name": "Acme Robotics Ltd",
    "date_of_call": "2026-12-20",
    "salesperson_name": "Sam Sales",
    "client_needs_summary": "Dana said Acme Robotics loses 12 hours a week to manual invoicing.",
    "project_scope": "Automate invoicing between the ERP and the bank feed.",
    "goals_and_objectives": "Cut manual work for the finance team.",
    "recommended_services": "Integration build, staff training",
    "milestones": [
        {"period": "Weeks 1-2", "name": "Discovery", "outcome": "An agreed process map"},
        {"period": "Weeks 3-6", "name": "Build", "outcome": "Invoices post without retyping"},
    ],
    "proposed_timeline": "6 weeks, starting in January",
    "currency": "USD",
    "price_items": [
        {"description": "Integration build", "amount": "15000"},
        {"description": "Staff training", "amount": "3500"},
    ],
    "payments": [{"percent": 50, "trigger": "On signing"}, {"percent": 50, "trigger": "On handover"}],
    "support_items": [],
    "estimated_pricing": "Prices exclude tax.",
    "valid_days": 30,
}

GOOD_DRAFT = {
    "introduction": "Thank you, [[CLIENT_NAME]]. [[COMPANY_NAME]] loses 12 hours a week to invoicing.",
    "project_scope": "We will connect the ERP to the bank feed.",
    "recommended_approach": "We suggest starting with a short discovery phase.",
    "not_included": ["Changes to the ERP itself"],
    "deliverables": [
        {"name": "Integration build", "description": "Links both systems", "done_when": "invoices post"},
        {"name": "Staff training", "description": "", "done_when": "the team has used it"},
    ],
    "needed_from_client": ["Access to the ERP"],
    "assumptions": ["The bank feed stays as it is"],
    "success_measures": ["The finance team spends less time on invoices"],
    "missing_information": [],
}


@pytest.fixture(scope="session", autouse=True)
def database():
    if not engine.url.database.endswith("_test"):
        pytest.exit("Refusing to wipe a database whose name doesn't end in _test")
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def clean(database):
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_append_only"))
        connection.execute(
            text(
                "TRUNCATE users, proposals, login_failures, audit_log, ai_usage, provider_health, "
                "webhook_events RESTART IDENTITY CASCADE"
            )
        )
        connection.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_append_only"))


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def users(db):
    accounts = {
        "sales": Role.SALESPERSON,
        "sales2": Role.SALESPERSON,
        "approver": Role.APPROVER,
        "manager": Role.MANAGER,
        "admin": Role.ADMIN,
    }
    made = {
        key: User(email=f"{key}@test.example", name=key, roles=[role], password_hash=PASSWORD_HASH)
        for key, role in accounts.items()
    }
    db.add_all(made.values())
    db.commit()
    return made


@pytest.fixture
def sign_in(users):
    def make(who: str) -> TestClient:
        client = TestClient(app, headers={"X-Requested-With": "test"})
        response = client.post("/api/auth/login", json={"email": f"{who}@test.example", "password": PASSWORD})
        assert response.status_code == 200, response.text
        return client

    return make


class FakeProvider:
    """Stands in for the network. Each step is a draft, raw text, a Completion or an error."""

    name = "anthropic"
    model = "claude-opus-5-6"

    def __init__(self, *steps):
        self.steps = list(steps)
        self.prompts: list[str] = []

    def complete(self, *, model, effort, system, user, schema):
        self.prompts.append(user)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            step = step()
        if isinstance(step, Completion):
            return step
        body = step if isinstance(step, str) else json.dumps(step)
        return Completion(body, None, self.model, 1000, 500)


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(gateway, "_WAIT_SECONDS", 0)

    def install(*steps) -> FakeProvider:
        fake = FakeProvider(*steps)
        monkeypatch.setattr(gateway, "get_provider", lambda name: fake)
        return fake

    return install


@contextmanager
def spend(db, amount: str, days_ago: int = 0):
    db.execute(
        text(
            "INSERT INTO ai_usage "
            "(at, task, provider, model, input_tokens, output_tokens, cost_usd, outcome) "
            "VALUES (now() - make_interval(days => :d), 't', 'p', 'm', 0, 0, :a, 'ok')"
        ),
        {"a": Decimal(amount), "d": days_ago},
    )
    db.commit()
    yield
