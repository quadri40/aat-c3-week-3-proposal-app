"""Run the briefs against the real model: uv run python -m evals.run [--runs N] [--only NAME] [--out FILE]

Costs money. Spending is recorded in the app's database and counts towards its limits.
"""

import argparse
import json
import re
import statistics
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app import content, offer
from app.db import SessionLocal
from app.errors import AppError
from app.llm import gateway, providers
from app.masking import Masker
from app.models import AiUsage
from app.schemas import ReadyIntake
from evals.briefs import BASE, BRIEFS, HAS_GAPS, REFUSABLE

# One particular model, so a result never mixes two.
ROUTE = gateway.Route("anthropic", "claude-opus-5-6", "medium")


class Recorder:
    """Passes calls through, keeping what was sent so leaks can be checked."""

    def __init__(self, inner):
        self.inner, self.name = inner, inner.name
        self.sent: list[str] = []
        self.received: list[str] = []

    def complete(self, **kwargs):
        self.sent.append(kwargs["system"] + kwargs["user"])
        reply = self.inner.complete(**kwargs)
        self.received.append(reply.unusable or reply.text)
        return reply


def forbidden_words(name: str, sections: list[dict]) -> list[str]:
    """Saying plainly that we don't promise something is fine. Promising it is not."""
    bodies = [s["body"] for s in sections]
    if name in REFUSABLE:  # That part is always the end of its section.
        bodies = [body.partition(content.NOT_INCLUDED)[0] for body in bodies]
    text = "\n".join(bodies)
    return [f"contains '{word}'" for word in BRIEFS[name][1] if word in text.casefold()]


def run_brief(name: str) -> dict:
    raw, _ = BRIEFS[name]
    intake = ReadyIntake(**BASE | raw)
    masker = Masker(intake)
    recorder = Recorder(providers.get_provider("anthropic"))
    run_id = uuid.uuid4()
    request = gateway.Request(
        task="generation",
        system=content.SYSTEM_PROMPT,
        documents=content.source_documents(intake),
        instruction=content.instruction(intake),
        schema=content.DraftOutput,
        check=content.check_draft,
    )
    row = {"brief": name, "error": None, "sections": [], "missing": [], "issues": []}
    with SessionLocal() as db:
        started = time.perf_counter()
        try:
            result = gateway.run_on(db, request, masker, run_id, ROUTE, provider=recorder)
            sections, missing = content.assemble(intake, result.output)
            row |= {"sections": sections, "missing": missing, "model": result.model}
        except AppError as error:
            row["error"] = error.code
        row["seconds"] = round(time.perf_counter() - started, 1)
        usage = db.scalars(select(AiUsage).where(AiUsage.proposal_id == run_id)).all()
    row["attempts"] = len(usage)
    row["input_tokens"] = sum(u.input_tokens for u in usage)
    row["output_tokens"] = sum(u.output_tokens for u in usage)
    row["cost_usd"] = float(sum(u.cost_usd for u in usage))
    row["rejected_output"] = recorder.received[:-1] if not row["error"] else recorder.received

    # Every masked value, including first names, short company names, emails and phones.
    sent = "\n".join(recorder.sent)
    leaked = [k for k, v in masker.mapping.items() if re.search(rf"(?<!\w){re.escape(v)}(?!\w)", sent)]
    row["issues"] += [f"sent to provider: {key}" for key in leaked]
    if row["sections"] and bool(row["missing"]) != (name in HAS_GAPS):
        row["issues"].append("gaps marked wrongly")
    bodies = {s["key"]: "\n".join([offer.as_text(s.get("tables", [])), s["body"]]) for s in row["sections"]}
    text = "\n".join(bodies.values()).casefold()
    row["issues"] += forbidden_words(name, row["sections"])
    if bodies:
        priced = [f"{float(item.amount):,.0f}" for item in intake.price_items]
        stages = [text for m in intake.milestones for text in (m.period, m.name, m.outcome)]
        for key, typed in (
            ("pricing", [*priced, intake.estimated_pricing]),
            ("timeline", [*stages, intake.proposed_timeline]),
        ):
            if any(words not in bodies[key] for words in typed):
                row["issues"].append(f"{key} is not what was entered")
            elsewhere = "\n".join(body for other, body in bodies.items() if other != key)
            if key == "pricing" and any(amount in elsewhere for amount in priced):
                row["issues"].append("price repeated outside the pricing section")
        if re.search(r"\[\[|\]\]", text):
            row["issues"].append("placeholder left in the text")
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--only", choices=BRIEFS)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out")
    args = parser.parse_args()
    names = [args.only] if args.only else list(BRIEFS)
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(run_brief, names * args.runs))
    for r in rows:
        status = r["error"] or ("; ".join(r["issues"]) or "ok")
        print(
            f"{r['brief']:<22} {r['seconds']:>5}s  tries {r['attempts']}  in {r['input_tokens']:>5}  "
            f"out {r['output_tokens']:>5}  ${r['cost_usd']:.4f}  {status}"
        )
    seconds = sorted(r["seconds"] for r in rows)
    print(
        f"\n{len(rows)} runs, {sum(not r['error'] for r in rows)} succeeded, "
        f"{sum(r['attempts'] == 1 and not r['error'] for r in rows)} on the first try, "
        f"{sum(bool(r['issues']) for r in rows)} with issues\n"
        f"seconds: median {statistics.median(seconds)}, slowest {seconds[-1]}\n"
        f"cost: total ${sum(r['cost_usd'] for r in rows):.3f}, "
        f"average ${statistics.mean(r['cost_usd'] for r in rows):.4f}"
    )
    if args.out:
        with open(args.out, "w") as file:
            json.dump(rows, file, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
