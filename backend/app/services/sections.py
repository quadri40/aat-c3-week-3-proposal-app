import uuid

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


def edit(db: Session, user: User, proposal_id: uuid.UUID, version: int, key: str, body: str) -> ProposalOut:
    proposal, latest = _open(db, user, proposal_id, version, key, content.EDITABLE)
    sections = latest.sections["items"]
    if next(s for s in sections if s["key"] == key)["body"] == body:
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
    current = next(s for s in latest.sections["items"] if s["key"] == key)
    if field and not proposal.intake.get(field) and current["origin"] == "missing":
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
    origin = "ai_proposed" if key == "recommended_approach" else "ai"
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
