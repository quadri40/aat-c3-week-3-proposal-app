"""Finds the passages of supporting files that are worth giving to the AI.

By meaning, using vectors from Voyage, or by shared words in Postgres for anything that can't be
searched that way right now. Files that fit in full are given in full, with no search at all.
"""

import logging
import uuid
from dataclasses import dataclass, field
from itertools import chain, zip_longest
from typing import Any

from sqlalchemy import Row, Select, Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.orm import Session

from app.errors import AppError
from app.llm import embeddings
from app.models import FilePassage, FileState, Proposal, SourceFile
from app.services.files import OWN_CHARS, in_pool, masker_for, text_size

log = logging.getLogger(__name__)

LIBRARY_CHARS = 5_000
_MOST_ROWS = 50


@dataclass
class Found:
    # (tag, text), still unmasked.
    documents: list[tuple[str, str]] = field(default_factory=list)
    items: list[dict[str, Any]] = field(default_factory=list)
    # True when some passages were picked by shared words, so better ones may have been missed.
    limited: bool = False

    def sources(self, earlier: dict[str, Any] | None = None) -> dict[str, Any]:
        """What to save with the draft, on top of what earlier versions of it used."""
        before = (earlier or {}).get("items", [])
        return {
            "items": before + [item for item in self.items if item not in before],
            "limited": self.limited or (earlier or {}).get("limited", False),
        }


def _passages(pool: uuid.UUID | None) -> Select:
    return (
        select(SourceFile.id, SourceFile.name, FilePassage.position, FilePassage.text)
        .join(FilePassage, FilePassage.file_id == SourceFile.id)
        .where(in_pool(pool), SourceFile.state == FileState.READY)
    )


def _by_meaning(db: Session, pool: uuid.UUID | None, vectors: list[list[float]], model: str) -> list[Row]:
    distance = func.least(*(FilePassage.embedding.cosine_distance(v) for v in vectors))
    query = _passages(pool).where(SourceFile.embedding_model == model)
    return list(
        db.execute(query.order_by(distance, SourceFile.id, FilePassage.position).limit(_MOST_ROWS)).all()
    )


def _by_words(db: Session, pool: uuid.UUID | None, questions: list[str], skip_model: str | None) -> list[Row]:
    """Runs inside our own database, so nothing needs hiding. Any shared word counts, not all of them."""
    every = func.plainto_tsquery("english", "\n".join(questions))
    wanted = cast(func.replace(cast(every, Text), " & ", " | "), TSQUERY)
    query = _passages(pool).where(FilePassage.words.op("@@")(wanted))
    if skip_model:
        query = query.where(SourceFile.embedding_model.is_distinct_from(skip_model))
    # The 1 stops long passages winning just by having more words.
    score = func.ts_rank(FilePassage.words, wanted, 1).desc()
    return list(
        db.execute(query.order_by(score, SourceFile.id, FilePassage.position).limit(_MOST_ROWS)).all()
    )


def _whole(db: Session, pool: uuid.UUID | None, room: int) -> list[Row] | None:
    """Everything in the pool, if it fits."""
    return list(db.execute(_passages(pool)).all()) if text_size(db, pool) <= room else None


def _vectors(
    db: Session, proposal: Proposal, questions: list[str]
) -> tuple[list[list[float]] | None, str | None]:
    try:
        embedder = embeddings.get_embedder()
        masker = masker_for(db, proposal.id)
        vectors = embeddings.embed(db, embedder, [masker.mask(q) for q in questions], "query", proposal.id)
        return vectors, embedder.model
    except AppError as error:
        if error.code not in embeddings.UNAVAILABLE:
            raise  # The spending limit still stops everything.
        log.warning("searching files by words instead", extra={"code": error.code})
        return None, None


def search(db: Session, proposal: Proposal, questions: list[str]) -> Found:
    found = Found()
    questions = [q for q in questions if q.strip()]
    pools = [("client_files", proposal.id, OWN_CHARS), ("company_library", None, LIBRARY_CHARS)]
    # The client's own files are always relevant. The library may not be, so it is always searched.
    whole = _whole(db, proposal.id, OWN_CHARS)
    library = db.scalar(_passages(None).with_only_columns(SourceFile.id).limit(1))
    vectors, model = None, None
    if questions and (whole is None or library):
        vectors, model = _vectors(db, proposal, questions)
    for tag, pool, room in pools:
        if pool is not None and whole is not None:
            rows = whole
        elif questions:
            near = _by_meaning(db, pool, vectors, model) if vectors and model else []
            shared = _by_words(db, pool, questions, model)
            # Scores of the two kinds can't be compared, so take turns.
            ranked = [row for row in chain.from_iterable(zip_longest(near, shared)) if row]
            rows = _that_fit(ranked, room)
            if shared or (vectors is None and _any(db, pool)):
                found.limited = True
        else:
            rows = []
        if rows:
            rows.sort(key=lambda row: (row.id, row.position))  # Neighbours make sense together.
            found.documents.append((tag, "\n---\n".join(row.text for row in rows)))
            names = dict.fromkeys((row.id, row.name) for row in rows)
            found.items += [{"name": name, "library": pool is None} for _, name in names]
    return found


def _any(db: Session, pool: uuid.UUID | None) -> bool:
    return db.scalar(_passages(pool).with_only_columns(SourceFile.id).limit(1)) is not None


def _that_fit(rows: list[Row], room: int) -> list[Row]:
    chosen = []
    for row in rows:
        room -= len(row.text)
        if room < 0:
            break
        chosen.append(row)
    return chosen
