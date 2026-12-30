from collections import Counter

import pytest
from sqlalchemy import func, select

from app import seed_demo
from app.config import get_settings
from app.llm import providers
from app.models import AiUsage, AuditEntry, Job, JobStatus, Proposal, Role, User
from tests.conftest import PASSWORD_HASH


@pytest.fixture
def accounts(db):
    for name, role in (("sales", Role.SALESPERSON), ("approver", Role.APPROVER)):
        db.add(User(email=f"{name}@demo.example", name=name, roles=[role], password_hash=PASSWORD_HASH))
    db.commit()


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def test_samples_fill_every_stage_without_real_ai_or_waiting_jobs(db, accounts, monkeypatch):
    def refuse(*_):
        raise AssertionError("asked a real provider")

    monkeypatch.setattr(providers, "_client", refuse)
    before = get_settings().model_copy()
    assert before.simulate_llm is False
    seed_demo.main()

    states = Counter((p.status, p.outcome) for p in db.scalars(select(Proposal)))
    assert states == {
        ("SENT", "WON"): 1,
        ("SENT", "LOST"): 1,
        ("SENT", None): 2,
        ("DELIVERY_FAILED", None): 1,
        ("APPROVED", None): 1,
        ("PENDING_APPROVAL", None): 1,
        ("IN_REVIEW", None): 1,
    }
    waiting = select(Job).where(Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
    assert db.scalars(waiting).all() == []
    assert set(db.scalars(select(AiUsage.provider))) == {"simulated"}
    assert db.scalar(select(func.sum(AiUsage.cost_usd))) == 0
    assert get_settings() == before


def test_running_it_again_adds_nothing(db, accounts, capsys):
    seed_demo.main()
    seed_demo.main()
    assert count(db, Proposal) == len(seed_demo.SAMPLES)
    assert "already there" in capsys.readouterr().out


def test_a_failure_leaves_nothing_behind(db, accounts, monkeypatch):
    monkeypatch.setattr(seed_demo.outcomes, "record", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        seed_demo.main()
    assert [count(db, model) for model in (Proposal, Job, AiUsage, AuditEntry)] == [0, 0, 0, 0]


def test_it_needs_the_accounts_and_never_runs_in_production(db, monkeypatch):
    with pytest.raises(SystemExit, match="python -m app.seed"):
        seed_demo.main()
    monkeypatch.setattr(get_settings(), "environment", "production")
    with pytest.raises(SystemExit, match="development only"):
        seed_demo.main()
    assert count(db, Proposal) == 0
