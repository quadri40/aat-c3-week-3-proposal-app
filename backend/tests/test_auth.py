from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.main import app
from app.models import User, UserSession
from tests.conftest import PASSWORD


def attempt(client, email="sales@test.example", password="wrong"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_session_lifecycle(sign_in):
    client = sign_in("sales")
    assert client.get("/api/auth/me").json()["roles"] == ["SALESPERSON"]
    cookie = client.cookies["session"]
    assert client.post("/api/auth/logout").status_code == 204
    # The old token is dead on the server, not only cleared in the browser.
    client.cookies.set("session", cookie)
    assert client.get("/api/auth/me").status_code == 401


def test_token_is_stored_hashed(sign_in, db):
    token = sign_in("sales").cookies["session"]
    assert token not in db.scalars(select(UserSession.token_hash)).all()


def test_wrong_password_and_unknown_email_look_the_same(users):
    client = TestClient(app, headers={"X-Requested-With": "test"})
    known, unknown = attempt(client), attempt(client, "nobody@test.example")
    assert known.status_code == unknown.status_code == 401
    assert known.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_repeated_failures_are_blocked_even_with_the_right_password(users):
    client = TestClient(app, headers={"X-Requested-With": "test"})
    for _ in range(5):
        assert attempt(client).status_code == 401
    assert attempt(client, password=PASSWORD).status_code == 429
    assert attempt(client, "sales2@test.example", PASSWORD).status_code == 200


def test_expired_and_deactivated_sessions_stop_working(sign_in, db):
    expired, deactivated = sign_in("sales"), sign_in("sales2")
    sales = select(User.id).where(User.email == "sales@test.example").scalar_subquery()
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == sales)
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    db.execute(update(User).where(User.email == "sales2@test.example").values(is_active=False))
    db.commit()
    assert expired.get("/api/auth/me").status_code == 401
    assert deactivated.get("/api/auth/me").status_code == 401


def test_cross_site_writes_are_refused(users):
    response = attempt(TestClient(app), password=PASSWORD)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_CHECK_FAILED"
