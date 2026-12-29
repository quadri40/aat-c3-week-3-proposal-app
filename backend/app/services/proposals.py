import uuid

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import content, lifecycle
from app.errors import AppError, not_found, stale_version
from app.llm import gateway
from app.masking import Masker
from app.models import AuditEntry, Job, Proposal, ProposalContent, ProposalMask, Role, Status, User
from app.schemas import (
    ContentOut,
    Intake,
    ProposalOut,
    ProposalPage,
    ProposalSummary,
    ReadyIntake,
    fingerprint,
)
from app.services import jobs

# What an approver may open. Drafts stay private to their owner.
APPROVER_VISIBLE = (
    Status.PENDING_APPROVAL,
    Status.APPROVED,
    Status.DELIVERING,
    Status.DELIVERY_FAILED,
    Status.DELIVERY_UNCERTAIN,
    Status.SENT,
)


def _visible(user: User):
    query = select(Proposal)
    if user.role == Role.SALESPERSON:
        return query.where(Proposal.owner_id == user.id)
    if user.role == Role.APPROVER:
        return query.where(Proposal.status.in_(APPROVER_VISIBLE))
    return query.where(False)


def _get(db: Session, user: User, proposal_id: uuid.UUID) -> Proposal:
    proposal = db.scalar(_visible(user).where(Proposal.id == proposal_id))
    if proposal is None:
        raise not_found()
    return proposal


def _lock_own(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> Proposal:
    if user.role != Role.SALESPERSON:
        raise not_found()
    proposal = db.scalar(
        select(Proposal).where(Proposal.id == proposal_id, Proposal.owner_id == user.id).with_for_update()
    )
    if proposal is None:
        raise not_found()
    if proposal.version != version:
        raise stale_version(str(proposal_id))
    return proposal


def latest_content(db: Session, proposal_id: uuid.UUID) -> ProposalContent | None:
    return db.scalar(
        select(ProposalContent)
        .where(ProposalContent.proposal_id == proposal_id)
        .order_by(ProposalContent.number.desc())
        .limit(1)
    )


def present(db: Session, user: User, proposal: Proposal) -> ProposalOut:
    intake = Intake.model_validate(proposal.intake)
    latest = latest_content(db, proposal.id)
    status = Status(proposal.status)
    owns = proposal.owner_id == user.id
    return ProposalOut(
        id=proposal.id,
        status=status,
        version=proposal.version,
        intake=intake,
        failure=proposal.failure,
        content=ContentOut(
            number=latest.number,
            sections=latest.sections["items"],
            missing_information=latest.missing_information,
            provider=latest.provider,
            model=latest.model,
            used_fallback=latest.used_fallback,
            created_at=latest.created_at,
            is_stale=latest.intake_hash != intake.fingerprint(),
        )
        if latest
        else None,
        can_edit=owns and status in lifecycle.INTAKE_EDITABLE,
        can_generate=owns and Status.GENERATING in lifecycle.ALLOWED[status],
        created_at=proposal.created_at,
        updated_at=proposal.updated_at,
    )


def list_page(db: Session, user: User, offset: int, limit: int) -> ProposalPage:
    rows = db.scalars(
        _visible(user).order_by(Proposal.updated_at.desc(), Proposal.id).offset(offset).limit(limit + 1)
    ).all()
    return ProposalPage(
        items=[
            ProposalSummary(
                id=p.id,
                status=p.status,
                client_name=p.intake.get("client_name", ""),
                company_name=p.intake.get("company_name", ""),
                updated_at=p.updated_at,
            )
            for p in rows[:limit]
        ],
        next_offset=offset + limit if len(rows) > limit else None,
    )


def get(db: Session, user: User, proposal_id: uuid.UUID) -> ProposalOut:
    return present(db, user, _get(db, user, proposal_id))


def create(db: Session, user: User, intake: Intake) -> ProposalOut:
    if user.role != Role.SALESPERSON:
        raise AppError("FORBIDDEN", "Only salespeople can create proposals.", status=403)
    proposal = Proposal(
        id=uuid.uuid4(), owner_id=user.id, status=Status.DRAFT, intake=intake.model_dump(mode="json")
    )
    db.add(proposal)
    db.flush()
    lifecycle.record(
        db, "proposal.created", proposal_id=proposal.id, actor_id=user.id, to_status=Status.DRAFT
    )
    db.commit()
    db.refresh(proposal)
    return present(db, user, proposal)


def update_intake(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, intake: Intake
) -> ProposalOut:
    proposal = _lock_own(db, user, proposal_id, version)
    if Status(proposal.status) not in lifecycle.INTAKE_EDITABLE:
        raise AppError(
            "PROPOSAL_LOCKED",
            "This proposal can't be edited right now.",
            status=409,
            proposal_id=str(proposal_id),
        )
    after = intake.model_dump(mode="json")
    changed = sorted(k for k in after if after[k] != proposal.intake.get(k))
    if changed:
        proposal.intake = after
        lifecycle.touch(proposal)
        # Field names only: the audit log never holds client details.
        lifecycle.record(
            db,
            "proposal.details_changed",
            proposal_id=proposal.id,
            actor_id=user.id,
            details={"fields": changed},
        )
    db.commit()
    db.refresh(proposal)
    return present(db, user, proposal)


def _ready(proposal: Proposal) -> ReadyIntake:
    try:
        return ReadyIntake.model_validate(proposal.intake)
    except ValidationError as exc:
        fields = []
        for error in exc.errors(include_input=False, include_url=False):
            name = str(error["loc"][0])
            blank = not proposal.intake.get(name)
            fields.append(
                {
                    "field": name,
                    "message": "Fill this in before generating."
                    if blank
                    else "This doesn't look right. Check it.",
                }
            )
        raise AppError(
            "INTAKE_INCOMPLETE",
            "Some required details are missing. Fill them in, then generate the proposal.",
            status=422,
            stage="intake",
            proposal_id=str(proposal.id),
            fields=fields,
        ) from None


def request_generation(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> ProposalOut:
    proposal = _lock_own(db, user, proposal_id, version)
    if Status.GENERATING in lifecycle.ALLOWED[Status(proposal.status)]:
        _ready(proposal)
        gateway.check_budget(db)
    lifecycle.transition(db, proposal, Status.GENERATING, "generation.requested", actor_id=user.id)
    proposal.failure = None
    jobs.enqueue(db, jobs.GENERATE, proposal.id, user.id)
    db.commit()
    db.refresh(proposal)
    return present(db, user, proposal)


def generate(db: Session, job: Job) -> None:
    """Runs in the worker. The model call happens outside any transaction."""
    proposal = db.get(Proposal, job.proposal_id, populate_existing=True)
    if proposal is None or proposal.status != Status.GENERATING:
        db.rollback()
        return
    intake = _ready(proposal)
    stored = db.get(ProposalMask, proposal.id, populate_existing=True)
    masker = Masker(intake, stored.mapping if stored else None)
    db.commit()
    try:
        result = gateway.run(
            db,
            gateway.Request(
                task="generation",
                system=content.SYSTEM_PROMPT,
                documents=content.source_documents(intake),
                instruction=content.instruction(intake),
                schema=content.DraftOutput,
                check=content.check_draft,
            ),
            masker,
            proposal.id,
        )
    finally:
        db.merge(ProposalMask(proposal_id=proposal.id, mapping=masker.mapping))
        db.commit()
    sections, missing = content.assemble(intake, result.output)

    owned = jobs.still_ours(db, job.id, job.lock_token)
    if owned is None:
        db.rollback()
        return
    proposal = db.scalars(
        select(Proposal)
        .where(Proposal.id == job.proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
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
            intake_hash=intake.fingerprint(),
            provider=result.provider,
            model=result.model,
            prompt_version=content.PROMPT_VERSION,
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
            "prompt_version": content.PROMPT_VERSION,
            "attempts": result.attempts,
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
    proposal = db.scalar(
        select(Proposal)
        .where(Proposal.id == job.proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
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
    _get(db, user, proposal_id)
    rows = db.execute(
        select(AuditEntry, User.name)
        .outerjoin(User, User.id == AuditEntry.actor_id)
        .where(AuditEntry.proposal_id == proposal_id)
        .order_by(AuditEntry.id.desc())
        .limit(200)
    ).all()
    return [
        {
            "id": entry.id,
            "at": entry.at,
            "event": entry.event,
            "actor_name": name,
            "from_status": entry.from_status,
            "to_status": entry.to_status,
            "correlation_id": entry.correlation_id,
        }
        for entry, name in rows
    ]
