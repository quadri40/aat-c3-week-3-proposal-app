"""The home page: what needs attention, a few numbers, and finding a proposal."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Literal

from sqlalchemy import Select, and_, func, not_, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, aliased

from app import offer
from app.models import Delivery, Outcome, Proposal, Role, Status, Submission, SubmissionState, User
from app.schemas import (
    ApprovalNumbers,
    AttentionOut,
    DashboardOut,
    Intake,
    MoneyOut,
    ProposalPage,
    ProposalSummary,
    SalesNumbers,
)
from app.services.access import decided_version, owns, reads_all, visible
from app.services.involvement import family_id, involved, without_approver
from app.services.leavers import without_owner
from app.services.present import outline
from app.services.tracking import NEEDS_ATTENTION

View = Literal["all", "active", "sent", "won", "lost"]
EXPIRES_SOON = timedelta(days=7)


def _last(model: type[Submission] | type[Delivery]):
    """Each proposal's newest submission or delivery."""
    newest = (
        select(model).ext(distinct_on(model.proposal_id)).order_by(model.proposal_id, model.created_at.desc())
    )
    return aliased(model, newest.subquery())


def _offer_ends(submission, delivery) -> date | None:
    """Proposals sent before offers had an end date were open for as long as their link."""
    if submission and submission.valid_until:
        return submission.valid_until
    return delivery.link_expires_at.date() if delivery else None


def _value(intake: Intake) -> str | None:
    amount = offer.total(intake)
    return None if amount is None else offer.money(intake.currency, amount)


def _filtered(user: User, words: str, view: View) -> Select:
    query = visible(user)
    if words := words.strip():
        live = (Proposal.intake["company_name"].astext, Proposal.intake["client_name"].astext)
        locked = (Submission.company_name, Submission.recipient_name)
        query = visible(
            user, *(or_(*(f.icontains(words, autoescape=True) for f in names)) for names in (live, locked))
        )
    decided = func.coalesce(Proposal.outcome, "").in_((Outcome.WON, Outcome.LOST))
    wanted = {
        "all": None,
        "active": Proposal.status != Status.SENT,
        "sent": and_(Proposal.status == Status.SENT, not_(decided)),
        "won": Proposal.outcome == Outcome.WON,
        "lost": Proposal.outcome == Outcome.LOST,
    }[view]
    return query if wanted is None else query.where(wanted)


def list_page(db: Session, user: User, offset: int, limit: int, words: str, view: View) -> ProposalPage:
    submission, delivery = _last(Submission), _last(Delivery)
    page = _filtered(user, words, view)
    rows = db.execute(
        page.add_columns(User.name, submission, delivery)
        .join(User, User.id == Proposal.owner_id)
        .outerjoin(submission, submission.proposal_id == Proposal.id)
        .outerjoin(delivery, delivery.proposal_id == Proposal.id)
        .order_by(Proposal.updated_at.desc(), Proposal.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    items = []
    for proposal, owner, asked, sent in rows[:limit]:
        if not reads_all(user, proposal):
            known = outline(user, proposal, decided_version(db, user, proposal))
            items.append(
                ProposalSummary(
                    id=proposal.id,
                    owner_name=owner,
                    revision=proposal.revision,
                    outline=True,
                    value=None,
                    valid_until=None,
                    outcome=None,
                    **asdict(known),
                )
            )
            continue
        intake = Intake.model_validate(proposal.intake)
        # Before it is submitted, or once taken back, an offer has no end date yet.
        dated = (
            asked if asked and asked.state in (SubmissionState.PENDING, SubmissionState.APPROVED) else None
        )
        items.append(
            ProposalSummary(
                id=proposal.id,
                status=proposal.status,
                client_name=intake.client_name,
                company_name=intake.company_name,
                updated_at=proposal.updated_at,
                owner_name=owner,
                revision=proposal.revision,
                outline=False,
                value=_value(intake),
                valid_until=_offer_ends(dated, sent if proposal.status == Status.SENT else None),
                outcome=proposal.outcome,
            )
        )
    return ProposalPage(items=items, next_offset=offset + limit if len(rows) > limit else None)


@dataclass(frozen=True)
class _Row:
    proposal: Proposal
    owner: str
    submission: Submission | None
    delivery: Delivery | None

    @property
    def family(self):
        return self.proposal.revision_of or self.proposal.id

    @property
    def ends(self) -> date | None:
        return _offer_ends(self.submission, self.delivery)


def _rows(db: Session, user: User) -> list[_Row]:
    submission, delivery = _last(Submission), _last(Delivery)
    found = db.execute(
        visible(user)
        .add_columns(User.name, submission, delivery)
        .join(User, User.id == Proposal.owner_id)
        .outerjoin(submission, submission.proposal_id == Proposal.id)
        .outerjoin(delivery, delivery.proposal_id == Proposal.id)
        .order_by(Proposal.updated_at, Proposal.id)
    ).all()
    return [_Row(*row) for row in found]


def _latest_sent(rows: Iterable[_Row]) -> list[_Row]:
    """One for each client request: a revision replaces what was sent before it."""
    newest: dict = {}
    for row in rows:
        if row.proposal.status == Status.SENT:
            held = newest.get(row.family)
            if held is None or row.proposal.revision > held.proposal.revision:
                newest[row.family] = row
    return list(newest.values())


def _hours(gaps: Iterable[timedelta]) -> float | None:
    hours = [gap.total_seconds() / 3600 for gap in gaps]
    return round(median(hours), 1) if hours else None


# Most urgent first.
REASONS = (
    "delivery_failed",
    "delivery_uncertain",
    "bounced",
    "no_approver",
    "owner_away",
    "changes_requested",
    "generation_failed",
    "notes_failed",
    "check_details",
    "ready_to_send",
    "expired_unsent",
    "expiring",
    "expired",
    "approval_overdue",
    "approval_waiting",
)


def _sales_reason(row: _Row, latest_sent: bool, today: date) -> str | None:
    proposal, submission, delivery = row.proposal, row.submission, row.delivery
    status = Status(proposal.status)
    simple = {
        Status.DELIVERY_FAILED: "delivery_failed",
        Status.DELIVERY_UNCERTAIN: "delivery_uncertain",
        Status.GENERATION_FAILED: "generation_failed",
        Status.AWAITING_VERIFICATION: "check_details",
    }
    if status in simple:
        return simple[status]
    if status == Status.APPROVED:
        return "expired_unsent" if row.ends and row.ends < today else "ready_to_send"
    if status == Status.DRAFT:
        return "notes_failed" if proposal.failure else None
    if status == Status.IN_REVIEW:
        rejected = submission and submission.state == SubmissionState.REJECTED
        return "changes_requested" if rejected else None
    if status != Status.SENT or proposal.outcome or not latest_sent:
        return None
    if delivery and delivery.last_event in NEEDS_ATTENTION:
        return "bounced"
    if row.ends is None or row.ends > today + EXPIRES_SOON:
        return None
    return "expired" if row.ends < today else "expiring"


def one_working_day_after(start: datetime) -> datetime:
    """Counts Monday to Friday, UTC. Public holidays aren't known."""
    if start.weekday() >= 5:  # Sent at the weekend counts as first thing on Monday.
        start = (start + timedelta(days=7 - start.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    due = start + timedelta(days=1)
    return due + timedelta(days=2) if due.weekday() == 5 else due


def _item(row: _Row, reason: str, since: datetime) -> AttentionOut:
    dated = reason in ("expired_unsent", "expiring", "expired")
    return AttentionOut(
        proposal_id=row.proposal.id,
        company_name=row.proposal.intake.get("company_name", ""),
        client_name=row.proposal.intake.get("client_name", ""),
        owner_name=row.owner,
        reason=reason,
        since=since,
        valid_until=row.ends if dated else None,
    )


def _sorted(items: list[AttentionOut]) -> list[AttentionOut]:
    """Within one reason, the offer that ends first, then whatever has waited longest."""
    return sorted(items, key=lambda i: (REASONS.index(i.reason), i.valid_until or date.max, i.since))


def _sales_numbers(rows: list[_Row], sent: list[_Row], today: date) -> SalesNumbers:
    totals: dict[str, list[Decimal]] = defaultdict(list)
    without = 0
    for row in sent:
        if row.proposal.outcome or (row.ends and row.ends < today):
            continue
        intake = Intake.model_validate(row.proposal.intake)
        amount = offer.total(intake)
        if amount is None:
            without += 1
        else:
            totals[intake.currency].append(amount)
    first_sent: dict = {}
    for row in rows:
        if row.proposal.revision == 1 and row.delivery and row.delivery.accepted_at:
            first_sent[row.family] = row.delivery.accepted_at - row.proposal.created_at
    return SalesNumbers(
        open_values=[
            MoneyOut(
                currency=code, text=offer.money(code, sum(totals[code], Decimal(0))), count=len(totals[code])
            )
            for code in offer.SYMBOLS
            if code in totals
        ],
        open_without_value=without,
        won=sum(row.proposal.outcome == Outcome.WON for row in sent),
        lost=sum(row.proposal.outcome == Outcome.LOST for row in sent),
        hours_to_send=_hours(first_sent.values()),
    )


def dashboard(db: Session, user: User) -> DashboardOut:
    """One part for each role they have. Admins don't see proposals, so not their numbers either."""
    now = datetime.now(UTC)
    rows = _rows(db, user)
    result = DashboardOut(attention=[])
    if Role.SALESPERSON in user.roles:
        own = [row for row in rows if owns(user, row.proposal)]
        sent = _latest_sent(own)
        latest = {row.proposal.id for row in sent}
        result.attention += [
            _item(row, reason, row.proposal.updated_at)
            for row in own
            if (reason := _sales_reason(row, row.proposal.id in latest, now.date()))
        ]
        result.sales = _sales_numbers(own, sent, now.date())
    pending = [row for row in rows if row.proposal.status == Status.PENDING_APPROVAL and row.submission]
    if Role.MANAGER in user.roles:
        stuck = without_approver(db, (row.proposal for row in pending))
        result.attention += [
            _item(row, "no_approver", row.submission.created_at)
            for row in pending
            if row.proposal.id in stuck
        ]
        left = without_owner(db)
        result.attention += [
            _item(row, "owner_away", row.proposal.updated_at) for row in rows if row.proposal.id in left
        ]
    if Role.APPROVER in user.roles:
        parts = involved(db, (family_id(row.proposal) for row in pending))
        waiting = [
            _item(
                r,
                "approval_overdue"
                if one_working_day_after(r.submission.created_at) < now
                else "approval_waiting",
                r.submission.created_at,
            )
            for r in pending
            if user.id not in parts[family_id(r.proposal)]
        ]
        decided = db.execute(
            select(Submission.created_at, Submission.decided_at).where(Submission.decided_at.is_not(None))
        ).all()
        result.attention += waiting
        result.approvals = ApprovalNumbers(
            waiting=len(waiting), hours_to_decide=_hours(done - asked for asked, done in decided)
        )
    result.attention = _sorted(result.attention)
    return result
