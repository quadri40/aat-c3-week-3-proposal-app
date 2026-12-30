"""Hundreds of drafts while the main provider is failing: python -m evals.failover [--runs N] [--out FILE]

Free: both providers are fake servers on this machine. The rest is real: the API, the worker, the database
and both providers' own libraries. Wipes its database, so set TEST_DATABASE_URL to one ending in _test.
"""

import argparse
import json
import os
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text

from tests.conftest import GOOD_DRAFT, INTAKE, PASSWORD, PASSWORD_HASH  # First: it chooses the test database.

# isort: split
from app.config import get_settings
from app.db import SessionLocal, engine
from app.llm import gateway
from app.main import app
from app.models import AiUsage, ProviderHealth, Role, User
from app.schemas import Intake
from app.worker import run_once

TIMEOUT = 0.4
FAULTS = ("hang", "drop", "500", "529", "429", "401", "html", "cut_off", "refused")
SAVED = Intake(**INTAKE).model_dump(mode="json")
SECRETS = ("Dana", "Reyes", "Acme", "18,500")


class Fake(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, answer: dict):
        super().__init__(("127.0.0.1", 0), Handler)
        self.answer, self.fault, self.received = answer, None, []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def handle_error(self, *_):
        """Clients hang up on purpose here."""


class Handler(BaseHTTPRequestHandler):
    server: Fake

    def log_message(self, *_):
        pass

    def do_POST(self):
        self.server.received.append(self.rfile.read(int(self.headers["content-length"])).decode())
        fault = self.server.fault
        if fault == "hang":
            time.sleep(TIMEOUT * 3)
            return
        if fault == "drop":
            self.connection.close()
            return
        body, kind, status = json.dumps(self.server.answer).encode(), "application/json", 200
        if fault == "html":
            body, kind = b"<h1>Back soon</h1>", "text/html"
        elif fault and fault.isdigit():
            status = int(fault)
            body = json.dumps({"type": "error", "error": {"type": "x", "message": "x"}}).encode()
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[: len(body) // 2] if fault == "cut_off" else body)


def claude() -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": [{"type": "text", "text": json.dumps(GOOD_DRAFT)}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 900, "output_tokens": 400},
    }


def gpt() -> dict:
    part = {"type": "output_text", "text": json.dumps(GOOD_DRAFT), "annotations": []}
    message = {"id": "m", "type": "message", "role": "assistant", "status": "completed", "content": [part]}
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1,
        "model": "gpt-6.2-sol",
        "status": "completed",
        "output": [message],
        "usage": {"input_tokens": 900, "output_tokens": 400, "total_tokens": 1300},
        "parallel_tool_calls": False,
        "tool_choice": "auto",
        "tools": [],
    }


def prepare() -> TestClient:
    if not engine.url.database.endswith("_test"):
        raise SystemExit("Refusing to wipe a database whose name doesn't end in _test")
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    command.upgrade(Config("alembic.ini"), "head")
    with SessionLocal() as db:
        db.add(User(email="s@test.example", name="s", roles=[Role.SALESPERSON], password_hash=PASSWORD_HASH))
        db.commit()
    client = TestClient(app, headers={"X-Requested-With": "test"})
    login = client.post("/api/auth/login", json={"email": "s@test.example", "password": PASSWORD})
    login.raise_for_status()
    return client


def draft(client: TestClient, proposal: dict | None = None) -> dict:
    proposal = proposal or client.post("/api/proposals", json={"intake": INTAKE}).json()
    url = f"/api/proposals/{proposal['id']}"
    client.post(f"{url}/generate", json={"version": proposal["version"]}).raise_for_status()
    if not run_once():
        raise RuntimeError("The job was not queued")
    return client.get(url).json()


def forget_health() -> None:
    with SessionLocal() as db:
        db.execute(delete(ProviderHealth))
        db.commit()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=35, help="for each kind of failure")
    parser.add_argument("--out")
    args = parser.parse_args()

    main_one, backup = Fake(claude()), Fake(gpt())
    os.environ |= {"ANTHROPIC_BASE_URL": main_one.url, "OPENAI_BASE_URL": f"{backup.url}/v1"}
    settings = get_settings()
    settings.anthropic_api_key = settings.openai_api_key = SecretStr("not-a-real-key")
    settings.llm_timeout_seconds = TIMEOUT
    # Lost calls are counted at a high estimate, and hundreds of them would reach the limits.
    settings.ai_daily_cap_usd = settings.ai_total_cap_usd = 100_000
    gateway._WAIT_SECONDS = 0.01
    client = prepare()

    results = []
    for fault in FAULTS:
        rows = Counter()
        slowest = 0.0
        for number in range(args.runs):
            # In each five, three discover the failure and two find the provider already paused.
            if number % 5 == 0:
                forget_health()
            main_one.received.clear()
            backup.received.clear()
            main_one.fault = None if fault == "refused" else fault
            if fault == "refused":  # Nobody listening at all.
                os.environ["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:9"
            else:
                os.environ["ANTHROPIC_BASE_URL"] = main_one.url
            gateway.get_provider.__globals__["_client"].cache_clear()
            started = time.perf_counter()
            done = draft(client)
            slowest = max(slowest, time.perf_counter() - started)
            rows["completed"] += done["status"] == "IN_REVIEW"
            rows["by the backup, and marked"] += bool(done["content"] and done["content"]["used_fallback"])
            rows["main one was paused, so not asked"] += number % 5 >= 3 and not main_one.received
            rows["details kept"] += done["intake"] == SAVED
            rows["client details leaked"] += any(s in "".join(backup.received) for s in SECRETS)
        results.append({"fault": fault, "runs": args.runs, **rows, "slowest_seconds": round(slowest, 2)})

    # Both down: it must fail clearly, keep everything, and work again afterwards.
    os.environ["ANTHROPIC_BASE_URL"] = main_one.url
    gateway.get_provider.__globals__["_client"].cache_clear()
    both = Counter()
    for _ in range(args.runs):
        forget_health()
        main_one.fault = backup.fault = "500"
        failed = draft(client)
        both["failed clearly"] += (failed["status"], failed["failure"]["code"]) == (
            "GENERATION_FAILED",
            "LLM_PROVIDER_ERROR",
        )
        both["details kept"] += failed["intake"] == SAVED
        main_one.fault = backup.fault = None
        forget_health()
        both["worked on a later try"] += draft(client, failed)["status"] == "IN_REVIEW"
    results.append({"fault": "both providers down", "runs": args.runs, **both})

    # It must also go back to the main one by itself.
    with SessionLocal() as db:
        lost = db.scalar(select(func.count()).select_from(AiUsage).where(AiUsage.outcome == "unknown"))
    back = draft(client)["content"]
    results.append(
        {"after": "everything works again", "used_backup": back["used_fallback"], "lost_calls": lost}
    )

    for row in results:
        print(json.dumps(row))
    if args.out:
        with open(args.out, "w") as file:
            json.dump(results, file, indent=2)


if __name__ == "__main__":
    main()
