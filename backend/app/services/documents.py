"""The version locked at submission: what the approver reads, and what the client reads or downloads."""

import uuid
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app import content, pdf
from app.errors import AppError, not_found
from app.models import ProposalContent, Submission, User
from app.schemas import fingerprint
from app.services.access import decided_version, get_visible, reads_all


@dataclass(frozen=True)
class Document:
    company_name: str
    salesperson_name: str
    document_date: date
    sections: list[dict[str, Any]]

    def hash(self) -> str:
        return fingerprint(asdict(self) | {"document_date": self.document_date.isoformat()})

    def pdf(self) -> bytes:
        day = self.document_date
        return pdf.render(self.sections, self.company_name, self.salesperson_name, f"{day.day} {day:%B %Y}")


def load(db: Session, submission: Submission) -> Document:
    document = Document(
        company_name=submission.company_name,
        salesperson_name=submission.salesperson_name,
        document_date=submission.document_date,
        sections=content.for_document(
            db.get_one(ProposalContent, submission.content_id).sections["items"], submission.valid_until
        ),
    )
    # Nothing in the app can change a locked version. If something did, don't show it as approved.
    if document.hash() != submission.document_hash:
        raise AppError(
            "DOCUMENT_CHANGED",
            "This proposal no longer matches what was submitted, so we can't show it. Tell an admin.",
            status=500,
            stage="document",
            proposal_id=str(submission.proposal_id),
        )
    return document


def for_staff(db: Session, user: User, proposal_id: uuid.UUID, submission_id: uuid.UUID) -> Document:
    proposal = get_visible(db, user, proposal_id)
    if reads_all(user, proposal):
        submission = db.get(Submission, submission_id)
    else:
        submission = decided_version(db, user, proposal)
    if submission is None or submission.id != submission_id or submission.proposal_id != proposal_id:
        raise not_found()
    return load(db, submission)
