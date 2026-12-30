import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import content, extracting, lifecycle
from app.config import get_settings
from app.errors import AppError
from app.llm import gateway
from app.masking import Masker
from app.models import AuditEntry, Job, Proposal, ProposalContent, ProposalMask, Role, Status, User
from app.schemas import Intake, ProposalOut, ProposalOutline, ReadyIntake, fingerprint
from app.services import approvals, files, jobs, search
from app.services.access import (
    get_readable,
    get_visible,
    latest_content,
    lock_for_worker,
    lock_own,
    require_details,
    wrong_state,
)
from app.services.present import present, saved


def get(db: Session, user: User, proposal_id: uuid.UUID) -> ProposalOut | ProposalOutline:
    return present(db, user, get_visible(db, user, proposal_id))


def create(db: Session, user: User, intake: Intake) -> ProposalOut:
    if Role.SALESPERSON not in user.roles:
        raise AppError("FORBIDDEN", "Only salespeople can create proposals.", status=403)
    proposal = Proposal(
        id=uuid.uuid4(), owner_id=user.id, status=Status.DRAFT, intake=intake.model_dump(mode="json")
    )
    db.add(proposal)
    db.flush()
    lifecycle.record(
        db, "proposal.created", proposal_id=proposal.id, actor_id=user.id, to_status=Status.DRAFT
    )
    return saved(db, user, proposal)


def update_intake(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, intake: Intake
) -> ProposalOut:
    proposal = lock_own(db, user, proposal_id, version)
    if Status(proposal.status) not in lifecycle.DETAILS_EDITABLE:
        raise wrong_state(proposal, "These details can't be changed right now.")
    after = intake.model_dump(mode="json")
    # Through the model, so a field added since this was saved doesn't look like a change.
    before = Intake.model_validate(proposal.intake).model_dump(mode="json")
    changed = sorted(k for k in after if after[k] != before[k])
    if not changed:
        return present(db, user, proposal)
    approvals.reopen(db, proposal, user)
    proposal.intake = after
    if proposal.extraction:
        proposal.extraction = extracting.settle(proposal.extraction, set(changed))
    lifecycle.touch(proposal)
    # Field names only: the audit log never holds client details.
    lifecycle.record(
        db, "proposal.details_changed", proposal_id=proposal.id, actor_id=user.id, details={"fields": changed}
    )
    latest = latest_content(db, proposal.id)
    if latest and set(changed) & content.ENTERED_FIELDS:
        # Price and timeline are plain copies, so the draft follows without asking the AI.
        add_content(
            db,
            proposal,
            latest,
            content.with_entered(latest.sections["items"], intake),
            "details_synced",
            user.id,
        )
    return saved(db, user, proposal)


def add_content(
    db: Session,
    proposal: Proposal,
    previous: ProposalContent,
    sections: list[dict],
    change: str,
    actor_id: uuid.UUID | None,
    **details: object,
) -> ProposalContent:
    """Save changed text as a new snapshot. The caller holds the proposal lock."""
    new = ProposalContent(
        proposal_id=proposal.id,
        number=previous.number + 1,
        sections={"items": sections},
        missing_information=content.gaps(sections),
        content_hash=fingerprint(sections),
        source_hash=previous.source_hash,
        change=change,
        provider=previous.provider,
        model=previous.model,
        prompt_version=previous.prompt_version,
        used_fallback=previous.used_fallback,
        sources=previous.sources,
    )
    db.add(new)
    lifecycle.record(
        db,
        f"content.{change}",
        proposal_id=proposal.id,
        actor_id=actor_id,
        details={"content_number": new.number, "content_hash": new.content_hash, **details},
    )
    return new


def ready_intake(proposal: Proposal) -> ReadyIntake:
    return require_details(
        proposal,
        ReadyIntake,
        "Some required details are missing. Fill them in, then generate the proposal.",
        "Fill this in before generating.",
    )


def request_generation(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> ProposalOut:
    proposal = lock_own(db, user, proposal_id, version)
    if Status.GENERATING in lifecycle.ALLOWED[Status(proposal.status)]:
        ready_intake(proposal)
        if proposal.extraction and proposal.extraction["conflicts"]:
            raise AppError(
                "CONFLICTS_OPEN",
                "The call notes and the form disagree. Choose which is right for each one, then generate.",
                status=409,
                stage="extraction",
                proposal_id=str(proposal.id),
            )
        files.check_all_read(db, proposal.id)
        gateway.check_budget(db)
    lifecycle.transition(db, proposal, Status.GENERATING, "generation.requested", actor_id=user.id)
    proposal.failure = None
    # Generating is how the salesperson confirms the details. The quotes stay beside the price rows.
    proposal.extraction = extracting.only_quotes(proposal.extraction)
    jobs.enqueue(db, jobs.GENERATE, proposal.id, user.id)
    return saved(db, user, proposal)


def ask_model(db: Session, proposal: Proposal, intake: Intake, request: gateway.Request) -> gateway.Result:
    """Call the gateway with this proposal's placeholders, and remember any new ones."""
    stored = db.get(ProposalMask, proposal.id, populate_existing=True)
    masker = Masker(intake, stored.mapping if stored else None)
    db.commit()
    try:
        return gateway.run(db, request, masker, proposal.id)
    finally:
        db.merge(ProposalMask(proposal_id=proposal.id, mapping=masker.mapping))
        db.commit()


def generate(db: Session, job: Job) -> None:
    """Runs in the worker. The model call happens outside any transaction."""
    proposal = db.get(Proposal, job.proposal_id, populate_existing=True)
    if proposal is None or proposal.status != Status.GENERATING:
        db.rollback()
        return
    intake = ready_intake(proposal)
    documents = content.source_documents(intake)
    found = search.search(db, proposal, [text for _, text in documents])
    system, prompt_version = content.with_files(
        content.SYSTEM_PROMPT, content.PROMPT_VERSION, found.documents
    )
    result = ask_model(
        db,
        proposal,
        intake,
        gateway.Request(
            task="generation",
            system=system,
            documents=documents + found.documents,
            instruction=content.instruction(intake),
            schema=content.DraftOutput,
            check=content.no_amounts_from(found.documents, documents, content.check_draft),
        ),
    )
    sections, missing = content.assemble(intake, result.output, get_settings().email_contact or "")

    owned = jobs.still_ours(db, job.id, job.lock_token)
    if owned is None:
        db.rollback()
        return
    proposal = lock_for_worker(db, job.proposal_id)
    if proposal is None:
        db.rollback()
        return
    previous = latest_content(db, proposal.id)
    number = previous.number + 1 if previous else 1
    content_hash = fingerprint(sections)
    db.add(
        ProposalContent(
            proposal_id=proposal.id,
            number=number,
            sections={"items": sections},
            missing_information=missing,
            content_hash=content_hash,
            source_hash=content.source_fingerprint(intake),
            provider=result.provider,
            model=result.model,
            prompt_version=prompt_version,
            used_fallback=result.used_fallback,
            sources=found.sources(),
        )
    )
    lifecycle.transition(
        db,
        proposal,
        Status.IN_REVIEW,
        "generation.succeeded",
        actor_id=job.actor_id,
        details={
            "content_number": number,
            "content_hash": content_hash,
            "provider": result.provider,
            "model": result.model,
            "prompt_version": prompt_version,
            "files_used": len(found.items),
            "search_limited": found.limited,
            "attempts": result.attempts,
            "fallback_reason": result.fallback_reason,
            "gaps": len(missing),
        },
    )
    jobs.finish(owned)
    db.commit()


def generation_failed(db: Session, job: Job, error: AppError) -> None:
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
            Status.GENERATION_FAILED,
            "generation.failed",
            actor_id=job.actor_id,
            details={"code": error.code, "stage": error.stage},
        )
    db.commit()


def history(db: Session, user: User, proposal_id: uuid.UUID) -> list[dict]:
    """Managers follow every proposal's. It holds no text, so drafts stay private."""
    (get_visible if Role.MANAGER in user.roles else get_readable)(db, user, proposal_id)
    rows = db.execute(
        select(AuditEntry, User.name)
        .outerjoin(User, User.id == AuditEntry.actor_id)
        .where(AuditEntry.proposal_id == proposal_id)
        .order_by(AuditEntry.id.desc())
        .limit(200)
    ).all()
    moves = {entry.id: entry.details for entry, _ in rows if entry.event == "proposal.transferred"}
    people = {uuid.UUID(who) for move in moves.values() for who in (move["from"], move["to"])}
    names = {
        str(who): name for who, name in db.execute(select(User.id, User.name).where(User.id.in_(people)))
    }
    return [
        {
            "id": entry.id,
            "at": entry.at,
            "event": entry.event,
            "actor_name": name,
            "from_status": entry.from_status,
            "to_status": entry.to_status,
            "correlation_id": entry.correlation_id,
            "moved_from": names.get(moves[entry.id]["from"]) if entry.id in moves else None,
            "moved_to": names.get(moves[entry.id]["to"]) if entry.id in moves else None,
        }
        for entry, name in rows
    ]
