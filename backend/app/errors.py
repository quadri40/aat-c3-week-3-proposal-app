"""One error shape for the whole backend, matching section 5 of the technical document."""

from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="")


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        stage: str = "request",
        retryable: bool = False,
        proposal_id: str | None = None,
        fields: list[dict[str, str]] | None = None,
    ):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status = status
        self.stage = stage
        self.retryable = retryable
        self.proposal_id = proposal_id
        self.fields = fields

    def envelope(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "code": self.code,
            "stage": self.stage,
            "message": self.message,
            "correlation_id": correlation_id.get(),
            "proposal_id": self.proposal_id,
            "retryable": self.retryable,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        if self.fields:
            body["fields"] = self.fields
        return {"error": body}


def not_found() -> AppError:
    return AppError("PROPOSAL_NOT_FOUND", "That proposal doesn't exist, or you can't open it.", status=404)


def stale_version(proposal_id: str) -> AppError:
    return AppError(
        "STALE_VERSION",
        "This proposal changed since you opened it. Reload to see the latest version.",
        status=409,
        proposal_id=proposal_id,
    )
