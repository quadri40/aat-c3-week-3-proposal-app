import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app import content, lifecycle
from app.errors import AppError
from app.llm import gateway
from app.models import Job, Proposal, ProposalContent, Status, User
from app.schemas import Intake, ProposalOut
from app.services import approvals, files, jobs, search
from app.services.access import latest_content, lock_for_worker, lock_own, wrong_state
from app.services.present import present, saved
from app.services.proposals import add_content, ask_model


def _open(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, key: str, allowed: tuple[str, ...]
) -> tuple[Proposal, ProposalContent]:
    proposal = lock_own(db, user, proposal_id, version)
    if key not in allowed:
        raise AppError(
            "SECTION_NOT_EDITABLE",
            "Change this section from the Details tab.",
            status=422,
            stage="editing",
            proposal_id=str(proposal_id),
        )
    latest = latest_content(db, proposal.id)
    if Status(proposal.status) not in lifecycle.SECTIONS_EDITABLE or latest is None:
        raise wrong_state(proposal, "This proposal can't be edited right now.")
    return proposal, latest


def _section(sections: list[dict], key: str, proposal: Proposal) -> dict:
    found = next((s for s in sections if s["key"] == key), None)
    if found is None:  # The old layout has fewer sections.
        raise wrong_state(proposal, "This draft doesn't have that section. Generate it again.")
    return found


def check(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, key: str, checked: bool
) -> ProposalOut:
    """The salesperson vouches for this exact text. Any change to it undoes that by itself."""
    proposal, latest = _open(db, user, proposal_id, version, key, content.CONFIRMED)
    sections = latest.sections["items"]
    section = _section(sections, key, proposal)
    held = content.confirmed(sections, proposal.checks)
    if (key in held) == checked:
        return present(db, user, proposal)
    if Status(proposal.status) != Status.IN_REVIEW:
        raise wrong_state(proposal, "This is already approved as it is.")
    text_hash = content.text_hash(section)
    if checked:
        held[key] = {"hash": text_hash, "by": user.name, "at": datetime.now(UTC).isoformat()}
    else:
        del held[key]
    proposal.checks = held
    lifecycle.touch(proposal)
    lifecycle.record(
        db,
        "content.section_checked" if checked else "content.section_unchecked",
        proposal_id=proposal.id,
        actor_id=user.id,
        details={"section": key, "text_hash": text_hash},
    )
    return saved(db, user, proposal)


def edit(db: Session, user: User, proposal_id: uuid.UUID, version: int, key: str, body: str) -> ProposalOut:
    proposal, latest = _open(db, user, proposal_id, version, key, content.EDITABLE)
    if not body and key not in content.OPTIONAL:
        raise AppError(
            "SECTION_EMPTY",
            "This section can't be left out. Write something, or cancel.",
            status=422,
            stage="editing",
            proposal_id=str(proposal_id),
        )
    sections = latest.sections["items"]
    if _section(sections, key, proposal)["body"] == body:
        return present(db, user, proposal)
    approvals.reopen(db, proposal, user)
    lifecycle.touch(proposal)
    proposal.failure = None
    add_content(
        db,
        proposal,
        latest,
        content.replace_section(sections, key, body, "edited"),
        "section_edited",
        user.id,
        section=key,
    )
    return saved(db, user, proposal)


def request_rewrite(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, key: str, request: str
) -> ProposalOut:
    proposal, latest = _open(db, user, proposal_id, version, key, content.REWRITABLE)
    field = content.NEEDS_FIELD.get(key)
    current = _section(latest.sections["items"], key, proposal)
    # A blank one was left out because there was nothing to write it from.
    unwritten = current["origin"] == "missing" or not current["body"]
    if field and not proposal.intake.get(field) and unwritten:
        raise AppError(
            "SECTION_HAS_NO_SOURCE",
            f'Fill in "{content.FIELD_LABELS[field]}" in the details, or write this section yourself. '
            "The AI would have to guess.",
            status=422,
            stage="editing",
            proposal_id=str(proposal_id),
        )
    files.check_all_read(db, proposal.id)
    gateway.check_budget(db)
    approvals.reopen(db, proposal, user)
    proposal.failure = None
    lifecycle.transition(
        db, proposal, Status.GENERATING, "rewrite.requested", actor_id=user.id, details={"section": key}
    )
    jobs.enqueue(
        db,
        jobs.REWRITE,
        proposal.id,
        user.id,
        {"section": key, "request": request, "content_number": latest.number},
    )
    return saved(db, user, proposal)


def rewrite(db: Session, job: Job) -> None:
    proposal = db.get(Proposal, job.proposal_id, populate_existing=True)
    latest = latest_content(db, job.proposal_id)
    if proposal is None or latest is None or proposal.status != Status.GENERATING:
        db.rollback()
        return
    key = job.payload["section"]
    intake = Intake.model_validate(proposal.intake)
    sections = latest.sections["items"]
    request = job.payload["request"]
    documents = content.rewrite_documents(intake, sections, key, request)
    questions = [f"{content.TITLES[key]}: {request}", *(text for _, text in content.source_documents(intake))]
    found = search.search(db, proposal, questions)
    system, prompt_version = content.with_files(
        content.REWRITE_PROMPT, content.REWRITE_VERSION, found.documents
    )
    result = ask_model(
        db,
        proposal,
        intake,
        gateway.Request(
            task="regeneration",
            system=system,
            documents=documents + found.documents,
            instruction=content.rewrite_instruction(key),
            schema=content.RewriteOutput,
            check=content.no_amounts_from(found.documents, documents, content.check_rewrite(key)),
        ),
    )
    owned = jobs.still_ours(db, job.id, job.lock_token)
    proposal = lock_for_worker(db, job.proposal_id) if owned else None
    if owned is None or proposal is None:
        db.rollback()
        return
    origin = "ai_proposed" if key in content.AI_PROPOSED else "ai"
    new = add_content(
        db,
        proposal,
        latest,
        content.replace_section(sections, key, result.output.body.strip(), origin),
        "section_rewritten",
        job.actor_id,
        section=key,
        provider=result.provider,
        model=result.model,
        prompt_version=prompt_version,
        fallback_reason=result.fallback_reason,
        files_used=len(found.items),
        search_limited=found.limited,
    )
    new.provider, new.model = result.provider, result.model
    # Stays true once the backup has written any part.
    new.used_fallback = latest.used_fallback or result.used_fallback
    new.sources = found.sources(latest.sources)
    lifecycle.transition(
        db, proposal, Status.IN_REVIEW, "rewrite.succeeded", actor_id=job.actor_id, details={"section": key}
    )
    jobs.finish(owned)
    db.commit()


def rewrite_failed(db: Session, job: Job, error: AppError) -> None:
    """The existing draft is still good, so go back to review and say what happened."""
    owned = jobs.still_ours(db, job.id, job.lock_token)
    if owned is None:
        db.rollback()
        return
    jobs.finish(owned, error.code)
    proposal = lock_for_worker(db, job.proposal_id)
    if proposal is not None and proposal.status == Status.GENERATING:
        proposal.failure = error.envelope()["error"] | {"proposal_id": str(proposal.id)}
        lifecycle.transition(
            db,
            proposal,
            Status.IN_REVIEW,
            "rewrite.failed",
            actor_id=job.actor_id,
            details={"section": job.payload["section"], "code": error.code},
        )
    db.commit()
