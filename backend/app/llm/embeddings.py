"""Turns text into vectors for search. Callers mask the text first."""

import hashlib
import logging
import math
import re
import time
import uuid
from decimal import Decimal
from typing import Protocol

import httpx2
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm.gateway import check_budget
from app.models import EMBEDDING_SIZE, AiUsage

log = logging.getLogger(__name__)

URL = "https://api.voyageai.com/v1/embeddings"
# USD per million tokens. Voyage's free allowance is ignored, so our limit is on the safe side.
PRICE = Decimal("0.06")
BATCH = 100
_TRIES = 3


# Reasons to search by words instead. The spending limit is not one of them.
UNAVAILABLE = {
    "EMBEDDING_UNAVAILABLE",
    "EMBEDDING_AUTH_FAILED",
    "EMBEDDING_REJECTED",
    "FILES_NOT_CONFIGURED",
}
# Someone is waiting for a draft, and there is a backup, so don't wait long for a query.
_QUERY_SECONDS = 10


class Embedder(Protocol):
    # Saved with each file. Vectors from different models can't be compared.
    model: str

    def embed(self, texts: list[str], kind: str) -> tuple[list[list[float]], int]:
        """Returns one vector per text, and the tokens used. `kind` is "document" or "query"."""
        ...


def _error(code: str, message: str, *, retryable: bool) -> AppError:
    return AppError(code, message, status=502, stage="search", retryable=retryable)


class VoyageEmbedder:
    def __init__(self, api_key: str, model: str, timeout: float):
        self.model = model
        self._timeout = timeout
        self._client = httpx2.Client(timeout=timeout, headers={"Authorization": f"Bearer {api_key}"})

    def embed(self, texts: list[str], kind: str) -> tuple[list[list[float]], int]:
        body = {
            "input": texts,
            "model": self.model,
            "input_type": kind,
            "truncation": False,
            "output_dimension": EMBEDDING_SIZE,
        }
        timeout = min(self._timeout, _QUERY_SECONDS) if kind == "query" else self._timeout
        for attempt in range(1, _TRIES + 1):
            try:
                reply = self._client.post(URL, json=body, timeout=timeout)
                status = reply.status_code
            except httpx2.HTTPError:
                status = 0
            if status == 200:
                return self._read(reply, len(texts))
            log.warning("embedding call failed", extra={"status": status, "attempt": attempt})
            if status and status != 429 and status < 500:
                # Waiting won't fix this. Searching by words hides it from users, so make it loud here.
                log.error("embedding provider refused us, an admin must act", extra={"status": status})
                break
            if attempt < _TRIES:
                time.sleep(2 ** (attempt - 1))
        if status in (401, 403):
            raise _error(
                "EMBEDDING_AUTH_FAILED",
                "The search provider rejected our key. Tell an admin.",
                retryable=False,
            )
        if status and status != 429 and status < 500:
            raise _error(
                "EMBEDDING_REJECTED",
                "The search provider rejected this request. Tell an admin.",
                retryable=False,
            )
        raise _error(
            "EMBEDDING_UNAVAILABLE",
            "The service that searches your files isn't answering. Try again in a minute.",
            retryable=True,
        )

    @staticmethod
    def _read(reply: httpx2.Response, expected: int) -> tuple[list[list[float]], int]:
        try:
            body = reply.json()
            rows = sorted(body["data"], key=lambda row: row["index"])
            vectors = [row["embedding"] for row in rows]
            tokens = int(body["usage"]["total_tokens"])
        except (ValueError, KeyError, TypeError):
            vectors, tokens = [], 0
        if len(vectors) != expected or any(len(v) != EMBEDDING_SIZE for v in vectors):
            raise _error(
                "EMBEDDING_UNAVAILABLE",
                "The service that searches your files gave an unusable answer. Try again.",
                retryable=True,
            )
        return vectors, tokens


class SimulatedEmbedder:
    """Matches on shared words, without a network. Blocked in production."""

    model = "simulated"

    def embed(self, texts: list[str], kind: str) -> tuple[list[list[float]], int]:
        return [self._vector(text) for text in texts], 0

    @staticmethod
    def _vector(text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_SIZE
        vector[0] = 0.1  # So text without words still has a direction.
        for word in re.findall(r"\w{4,}", text.lower()):
            digest = hashlib.sha256(word[:6].encode()).digest()
            vector[1 + int.from_bytes(digest[:4]) % (EMBEDDING_SIZE - 1)] += 1
        length = math.sqrt(sum(x * x for x in vector))
        return [x / length for x in vector]


def enabled() -> bool:
    return get_settings().embeddings_mode != "disabled"


def get_embedder() -> Embedder:
    settings = get_settings()
    if settings.embeddings_mode == "simulated":
        return SimulatedEmbedder()
    if settings.embeddings_mode == "voyage" and settings.voyage_api_key:
        return VoyageEmbedder(
            settings.voyage_api_key.get_secret_value(),
            settings.embedding_model,
            settings.embedding_timeout_seconds,
        )
    raise _error(
        "FILES_NOT_CONFIGURED", "Supporting files aren't set up yet. Tell an admin.", retryable=False
    )


def embed(
    db: Session, embedder: Embedder, masked: list[str], kind: str, proposal_id: uuid.UUID | None
) -> list[list[float]]:
    """One call to the provider, counted towards the spending limits. Commits what is pending."""
    check_budget(db)
    db.commit()  # Don't hold a transaction open during a slow network call.
    # Failed calls aren't counted, unlike the gateway's. They could cost a fraction of a cent at most, while
    # estimates for every retry in a long outage would add up and block drafts for no reason.
    vectors, tokens = embedder.embed(masked, kind)
    db.add(
        AiUsage(
            proposal_id=proposal_id,
            task=f"embedding_{kind}",
            provider="simulated" if embedder.model == "simulated" else "voyage",
            model=embedder.model,
            input_tokens=tokens,
            output_tokens=0,
            cost_usd=PRICE * tokens / 1_000_000,
            outcome="ok",
        )
    )
    db.commit()
    return vectors
