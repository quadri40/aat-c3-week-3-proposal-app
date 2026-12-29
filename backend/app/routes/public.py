"""Reached without signing in: the client's page, and webhooks that prove who sent them."""

import re
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Header, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.errors import AppError
from app.routes.deps import Db, client_ip
from app.schemas import PublicProposal, PublicSection
from app.services import tracking
from app.services.documents import Document

router = APIRouter(prefix="/api/public", tags=["public"])

MAX_WEBHOOK_BYTES = 256_000
Agent = Annotated[str, Header(alias="user-agent")]


def pdf_response(document: Document) -> Response:
    name = f"Proposal for {document.company_name}.pdf"
    plain = re.sub(r"[^A-Za-z0-9 ._-]", "_", name)
    encoded = quote(name, safe="")
    return Response(
        document.pdf(),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{encoded}"},
    )


@router.get("/proposals/{token}")
def view(token: str, request: Request, db: Db, user_agent: Agent = "") -> PublicProposal:
    delivery, document = tracking.open_link(db, token, "page", user_agent, client_ip(request))
    return PublicProposal(
        company_name=document.company_name,
        salesperson_name=document.salesperson_name,
        document_date=document.document_date,
        sections=[
            PublicSection(key=s["key"], title=s["title"], body=s["body"], verbatim=s["origin"] == "entered")
            for s in document.sections
        ],
        expires_at=delivery.link_expires_at,
    )


@router.get("/proposals/{token}/pdf")
def pdf(token: str, request: Request, db: Db, user_agent: Agent = "") -> Response:
    _, document = tracking.open_link(db, token, "download", user_agent, client_ip(request))
    return pdf_response(document)


@router.post("/webhooks/resend", status_code=204)
async def resend_webhook(
    request: Request,
    db: Db,
    svix_id: Annotated[str, Header()] = "",
    svix_timestamp: Annotated[str, Header()] = "",
    svix_signature: Annotated[str, Header()] = "",
) -> None:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_WEBHOOK_BYTES:
            raise AppError("WEBHOOK_TOO_LARGE", "Too large.", status=413, stage="webhook")
    tracking.verify(body, svix_id, svix_timestamp, svix_signature)
    await run_in_threadpool(tracking.handle, db, body, svix_id)
