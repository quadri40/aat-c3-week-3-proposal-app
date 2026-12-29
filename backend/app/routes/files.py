"""Supporting files, on a proposal or in the shared library."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from app.config import get_settings
from app.errors import AppError
from app.routes.deps import CurrentUser, Db
from app.schemas import FileList
from app.services import files

router = APIRouter(tags=["files"])


@dataclass(frozen=True)
class Upload:
    name: str
    data: bytes


def _clean_name(raw: str) -> str:
    name = unicodedata.normalize("NFC", unquote(raw, errors="replace"))
    name = re.split(r"[/\\]", name)[-1]
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    stem, dot, suffix = name.rpartition(".")
    return f"{stem[:180]}{dot}{suffix[:12]}" if dot else name[:180]


async def _receive(request: Request, user: CurrentUser, x_file_name: Annotated[str, Header()]) -> Upload:
    """The file is the whole body. Stop reading as soon as it is too big, whatever size was declared."""
    limit = get_settings().max_file_bytes
    data = bytearray()
    declared = request.headers.get("content-length", "")
    too_big = declared.isdigit() and int(declared) > limit
    if not too_big:
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                too_big = True
                break
    if too_big:
        raise AppError(
            "FILE_TOO_BIG", f"Files can be up to {limit // 1024 // 1024} MB.", status=413, stage="files"
        )
    return Upload(_clean_name(x_file_name), bytes(data))


# Signing in is checked before any of the file is read.
Received = Annotated[Upload, Depends(_receive)]


@router.get("/api/proposals/{proposal_id}/files")
def proposal_files(proposal_id: UUID, user: CurrentUser, db: Db) -> FileList:
    return files.list_files(db, user, proposal_id)


@router.post("/api/proposals/{proposal_id}/files", status_code=202)
def add_proposal_file(proposal_id: UUID, user: CurrentUser, upload: Received, db: Db) -> FileList:
    return files.add(db, user, proposal_id, upload.name, upload.data)


@router.delete("/api/proposals/{proposal_id}/files/{file_id}")
def remove_proposal_file(proposal_id: UUID, file_id: UUID, user: CurrentUser, db: Db) -> FileList:
    return files.remove(db, user, proposal_id, file_id)


@router.get("/api/library")
def library(user: CurrentUser, db: Db) -> FileList:
    return files.list_files(db, user, None)


@router.post("/api/library", status_code=202)
def add_library_file(user: CurrentUser, upload: Received, db: Db) -> FileList:
    return files.add(db, user, None, upload.name, upload.data)


@router.delete("/api/library/{file_id}")
def remove_library_file(file_id: UUID, user: CurrentUser, db: Db) -> FileList:
    return files.remove(db, user, None, file_id)
