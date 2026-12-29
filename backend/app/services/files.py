"""Supporting files: adding, removing, and reading them in the worker."""

import hashlib
import uuid
from datetime import timedelta
from pathlib import PurePath

from sqlalchemy import Text, cast, func, select, text, update
from sqlalchemy.orm import Session, undefer

from app import lifecycle, reading
from app.config import get_settings
from app.errors import AppError
from app.llm import embeddings
from app.masking import Masker
from app.models import (
    FilePassage,
    FileState,
    Job,
    JobStatus,
    Proposal,
    ProposalMask,
    Role,
    SourceFile,
    Status,
    User,
)
from app.schemas import FileList, FileOut, Identity, Intake
from app.services import jobs
from app.services.access import get_visible, lock_own, require_details, wrong_state

# Where a file can still change what the AI writes.
EDITABLE = frozenset({Status.DRAFT, Status.AWAITING_VERIFICATION, Status.GENERATION_FAILED, Status.IN_REVIEW})
MAX_TRIES = 6
# How much of a client's own files the AI is given. Up to this, it gets everything.
OWN_CHARS = 14_000


def _problem(code: str, message: str, status: int = 422) -> AppError:
    return AppError(code, message, status=status, stage="files")


def _owner(user: User, proposal_id: uuid.UUID | None) -> None:
    allowed = Role.ADMIN if proposal_id is None else Role.SALESPERSON
    if user.role != allowed:
        raise AppError("FORBIDDEN", "You can't open these files.", status=403, stage="files")


def in_pool(proposal_id: uuid.UUID | None):
    """One proposal's own files, or the library. Never another proposal's."""
    return SourceFile.proposal_id.is_(None) if proposal_id is None else SourceFile.proposal_id == proposal_id


def text_size(db: Session, pool: uuid.UUID | None) -> int:
    """Characters of text in the files that can be used."""
    size = select(func.sum(func.length(FilePassage.text))).join(
        SourceFile, SourceFile.id == FilePassage.file_id
    )
    return db.scalar(size.where(in_pool(pool), SourceFile.state == FileState.READY)) or 0


def list_files(db: Session, user: User, proposal_id: uuid.UUID | None) -> FileList:
    _owner(user, proposal_id)
    if proposal_id:
        get_visible(db, user, proposal_id)
    settings = get_settings()
    rows = db.scalars(select(SourceFile).where(in_pool(proposal_id)).order_by(SourceFile.created_at)).all()
    return FileList(
        items=[FileOut.model_validate(row) for row in rows],
        enabled=embeddings.enabled(),
        limit=settings.max_files_per_proposal if proposal_id else settings.max_library_files,
        searched=proposal_id is not None and text_size(db, proposal_id) > OWN_CHARS,
    )


def _lock(db: Session, user: User, proposal_id: uuid.UUID | None) -> None:
    _owner(user, proposal_id)
    if proposal_id is None:
        # Nothing to lock for the library, so changes take turns on a name.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('library'))"))
        return
    proposal = lock_own(db, user, proposal_id)
    if Status(proposal.status) not in EDITABLE:
        raise wrong_state(proposal, "Files can't be changed right now.")


def add(db: Session, user: User, proposal_id: uuid.UUID | None, name: str, data: bytes) -> FileList:
    if not embeddings.enabled():
        raise _problem("FILES_NOT_CONFIGURED", "Supporting files aren't set up yet. Tell an admin.", 503)
    _lock(db, user, proposal_id)
    if proposal_id:
        # Names are hidden before any text leaves, so we have to know them first.
        require_details(
            db.get_one(Proposal, proposal_id),
            Identity,
            "Fill these in and save before adding files.",
            "Fill this in first.",
        )
    if not data:
        raise _problem("FILE_EMPTY", "This file is empty.")
    kind = reading.kind_of(name, data)
    if kind is None:
        known = PurePath(name).suffix.lower() in reading.KINDS
        raise _problem(
            "FILE_TYPE_NOT_ALLOWED",
            "This file isn't what its name says it is. Save a fresh copy and upload that."
            if known
            else "Upload a PDF, Word (.docx), text or Markdown file.",
            415,
        )
    digest = hashlib.sha256(data).hexdigest()
    existing = db.execute(select(SourceFile.sha256).where(in_pool(proposal_id))).scalars().all()
    limit = get_settings().max_files_per_proposal if proposal_id else get_settings().max_library_files
    if digest in existing:
        raise _problem("FILE_ALREADY_ADDED", "This file is already here.", 409)
    if len(existing) >= limit:
        raise _problem("TOO_MANY_FILES", f"You can add up to {limit} files. Remove one first.", 409)
    file = SourceFile(
        id=uuid.uuid4(),
        proposal_id=proposal_id,
        name=name,
        kind=kind,
        size=len(data),
        sha256=digest,
        data=data,
        uploaded_by=user.id,
    )
    db.add(file)
    db.flush()
    _start_reading(db, file, user.id)
    # The name can identify a client, so the permanent log gets only the ID.
    lifecycle.record(
        db, "file.added", proposal_id=proposal_id, actor_id=user.id, details={"file_id": str(file.id)}
    )
    db.commit()
    return list_files(db, user, proposal_id)


def remove(db: Session, user: User, proposal_id: uuid.UUID | None, file_id: uuid.UUID) -> FileList:
    _lock(db, user, proposal_id)
    file = db.scalar(select(SourceFile).where(in_pool(proposal_id), SourceFile.id == file_id))
    if file is not None:  # Removing twice is fine.
        db.delete(file)
        lifecycle.record(
            db, "file.removed", proposal_id=proposal_id, actor_id=user.id, details={"file_id": str(file_id)}
        )
    db.commit()
    return list_files(db, user, proposal_id)


def check_all_read(db: Session, proposal_id: uuid.UUID) -> None:
    waiting = select(SourceFile.id).where(
        SourceFile.proposal_id == proposal_id, SourceFile.state == FileState.PROCESSING
    )
    if db.scalar(waiting.limit(1)):
        raise _problem(
            "FILES_NOT_READY", "Your files are still being read. Wait a moment, or remove them.", 409
        )


def copy_all(db: Session, source: uuid.UUID, target: uuid.UUID) -> None:
    """A revision starts with the same files as the proposal it came from."""
    for file in db.scalars(
        select(SourceFile).where(SourceFile.proposal_id == source, SourceFile.state == FileState.READY)
    ).all():
        fields = ("name", "kind", "size", "sha256", "state", "embedding_model", "note", "uploaded_by")
        new = SourceFile(id=uuid.uuid4(), proposal_id=target, **{f: getattr(file, f) for f in fields})
        db.add(new)
        db.flush()
        rows = (
            select(FilePassage).where(FilePassage.file_id == file.id).options(undefer(FilePassage.embedding))
        )
        db.add_all(
            FilePassage(file_id=new.id, position=p.position, text=p.text, embedding=p.embedding)
            for p in db.scalars(rows)
        )


def _start_reading(db: Session, file: SourceFile, actor_id: uuid.UUID | None) -> None:
    jobs.enqueue(db, jobs.READ_FILE, file.proposal_id, actor_id, {"file_id": str(file.id)})


def fill_in_vectors(db: Session) -> None:
    """For files that have none, after an outage, or that have another model's.

    They stay usable meanwhile: anything without current vectors is searched by words.
    """
    if not embeddings.enabled():
        return
    live = select(Job.id).where(
        Job.kind == jobs.READ_FILE,
        Job.status.in_((JobStatus.QUEUED, JobStatus.RUNNING)),
        Job.payload["file_id"].astext == cast(SourceFile.id, Text),
    )
    waiting = db.scalars(
        select(SourceFile)
        .where(
            SourceFile.state == FileState.READY,
            SourceFile.embedding_model.is_distinct_from(embeddings.get_embedder().model),
            ~live.exists(),
        )
        .with_for_update(skip_locked=True)
    ).all()
    for file in waiting:
        db.execute(update(FilePassage).where(FilePassage.file_id == file.id).values(embedding=None))
        file.embedding_model = None
        _start_reading(db, file, None)
    db.commit()


# --- In the worker ---


def _claimed(db: Session, job: Job) -> tuple[Job, SourceFile | None] | None:
    owned = jobs.still_ours(db, job.id, job.lock_token)
    if owned is None:
        db.rollback()
        return None
    query = select(SourceFile).where(
        SourceFile.id == uuid.UUID(job.payload["file_id"]), SourceFile.state != FileState.FAILED
    )
    return owned, db.scalar(query.with_for_update().execution_options(populate_existing=True))


def masker_for(db: Session, proposal_id: uuid.UUID | None) -> Masker:
    if proposal_id is None:
        return Masker(Intake())  # No client to hide, but emails and phone numbers still go.
    stored = db.get(ProposalMask, proposal_id, populate_existing=True)
    proposal = db.get_one(Proposal, proposal_id)
    return Masker(Intake.model_validate(proposal.intake), stored.mapping if stored else None)


def read(db: Session, job: Job) -> None:
    """Read the text and save it, then make it searchable. Picks up where a stopped run left off."""
    if job.attempts > MAX_TRIES:
        raise _problem("FILE_UNREADABLE", reading.UNREADABLE)
    file_id = uuid.UUID(job.payload["file_id"])
    file = db.get(SourceFile, file_id, options=[undefer(SourceFile.data)], populate_existing=True)
    if file is not None and file.data is not None:
        kind, data = file.kind, file.data
        db.commit()
        try:
            found = reading.read(kind, data)
        except reading.ReadingError as error:
            raise _problem(error.code, error.message) from None
        claimed = _claimed(db, job)
        if claimed is None:
            return
        file = claimed[1]
        if file is not None:
            db.add_all(
                FilePassage(file_id=file_id, position=i, text=passage)
                for i, passage in enumerate(reading.passages(found.text))
            )
            file.note, file.data = found.note, None
        db.commit()

    embedder = embeddings.get_embedder()
    while True:
        batch = db.execute(
            select(FilePassage.position, FilePassage.text)
            .where(FilePassage.file_id == file_id, FilePassage.embedding.is_(None))
            .order_by(FilePassage.position)
            .limit(embeddings.BATCH)
        ).all()
        if not batch:
            break
        masker = masker_for(db, job.proposal_id)
        vectors = embeddings.embed(
            db, embedder, [masker.mask(row.text) for row in batch], "document", job.proposal_id
        )
        if _claimed(db, job) is None:
            return
        for row, vector in zip(batch, vectors, strict=True):
            db.execute(
                update(FilePassage)
                .where(FilePassage.file_id == file_id, FilePassage.position == row.position)
                .values(embedding=vector)
            )
        db.commit()

    claimed = _claimed(db, job)
    if claimed is None:
        return
    owned, file = claimed
    if file is not None:
        file.state, file.embedding_model = FileState.READY, embedder.model
    jobs.finish(owned)
    db.commit()


def read_failed(db: Session, job: Job, error: AppError) -> None:
    claimed = _claimed(db, job)
    if claimed is None:
        return
    owned, file = claimed
    if error.retryable and job.attempts < MAX_TRIES:
        jobs.retry_later(owned, timedelta(seconds=15 * 2 ** (job.attempts - 1)), error.code)
    else:
        jobs.finish(owned, error.code)
    if file is not None and _has_text(db, file.id):
        # Good enough to use now, searched by words. The vectors come later, from a retry or the hourly tidy.
        file.state = FileState.READY
    elif file is not None and owned.status == JobStatus.FAILED:
        file.state, file.error_code, file.data = FileState.FAILED, error.code, None
        file.note = reading.UNREADABLE if error.retryable else error.message
    db.commit()


def _has_text(db: Session, file_id: uuid.UUID) -> bool:
    return db.scalar(select(FilePassage.file_id).where(FilePassage.file_id == file_id).limit(1)) is not None
