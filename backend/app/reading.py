"""Gets the plain text out of an uploaded file, and cuts it into passages.

Uploads can't be trusted, so parsing runs in its own process with limits on time and memory, and
without our settings or keys. This module must not import app.config.
"""

import json
import re
import resource
import subprocess
import sys
import unicodedata
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath

KINDS = {".pdf": "pdf", ".docx": "docx", ".txt": "text", ".md": "text", ".markdown": "text"}
MAX_CHARS = 300_000
PASSAGE_CHARS = 1200

_SECONDS = 45
_MEMORY_BYTES = 384 * 1024 * 1024  # The worker has 512 MB in all.
_MAX_UNZIPPED = 100 * 1024 * 1024
_MIN_LETTERS = 20

UNREADABLE = "We couldn't read this file. It may be damaged. Save a fresh copy and upload that."
PROBLEMS = {
    "FILE_UNREADABLE": UNREADABLE,
    "FILE_PROTECTED": "This PDF needs a password. Save a copy without one and upload that.",
    "FILE_SCANNED": "This PDF is a scan: it holds pictures of pages, not text. "
    "Upload a version with selectable text.",
    "FILE_EMPTY": "There is no text in this file.",
    "FILE_TOO_LONG": f"This file has more than {MAX_CHARS:,} characters of text, roughly 100 pages. "
    "Upload just the parts that matter.",
}


class ReadingError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code, self.message = code, PROBLEMS[code]


@dataclass(frozen=True)
class Reading:
    text: str
    # Something the person should know, such as pages that had no text.
    note: str | None = None


def kind_of(name: str, data: bytes) -> str | None:
    """The file's type, if its name is allowed and its first bytes agree with the name."""
    kind = KINDS.get(PurePath(name).suffix.lower())
    if kind == "pdf":
        return kind if b"%PDF-" in data[:1024] else None
    if kind == "docx":
        return kind if data.startswith(b"PK\x03\x04") else None
    if kind == "text":
        utf16 = data.startswith((b"\xff\xfe", b"\xfe\xff"))
        return kind if utf16 or b"\x00" not in data else None
    return None


def read(kind: str, data: bytes) -> Reading:
    try:
        done = subprocess.run(  # noqa: S603 - fixed command, the file goes through stdin
            [sys.executable, "-m", "app.reading", kind],
            input=data,
            capture_output=True,
            timeout=_SECONDS,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
        )
    except subprocess.TimeoutExpired:
        raise ReadingError("FILE_UNREADABLE") from None
    if done.returncode:
        raise ReadingError("FILE_UNREADABLE")
    result = json.loads(done.stdout)
    if "problem" in result:
        raise ReadingError(result["problem"])
    return Reading(**result)


def passages(text: str) -> list[str]:
    """Cut at paragraphs where possible, then sentences, then words."""
    pieces = [text]
    for separator in (r"\n\s*\n", r"\n", r"(?<=[.!?])\s+", r"\s+"):
        pieces = [
            part
            for piece in pieces
            for part in (re.split(separator, piece) if len(piece) > PASSAGE_CHARS else [piece])
        ]
    pieces = [p[i : i + PASSAGE_CHARS] for p in pieces for i in range(0, len(p), PASSAGE_CHARS)]
    found: list[str] = []
    for piece in filter(None, (p.strip() for p in pieces)):
        if found and len(found[-1]) + len(piece) < PASSAGE_CHARS:
            found[-1] += "\n" + piece
        else:
            found.append(piece)
    return found


def _pdf(data: bytes) -> Reading:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ReadingError("FILE_PROTECTED")
    pages, size = [], 0
    for page in reader.pages:
        pages.append(page.extract_text())
        size += len(pages[-1])
        if size > 2 * MAX_CHARS:
            raise ReadingError("FILE_TOO_LONG")
    blank = sum(_letters(p) < _MIN_LETTERS for p in pages)
    if pages and blank == len(pages) and sum(map(_letters, pages)) < _MIN_LETTERS:
        raise ReadingError("FILE_SCANNED")
    note = (
        f"{blank} of {len(pages)} pages had little or no text we could read. They may be scans or pictures."
        if blank
        else None
    )
    return Reading("\n\n".join(pages), note)


def _docx(data: bytes) -> Reading:
    from docx import Document
    from docx.table import Table

    with zipfile.ZipFile(BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > _MAX_UNZIPPED:
            raise ReadingError("FILE_UNREADABLE")
    blocks = []
    for block in Document(BytesIO(data)).iter_inner_content():
        if isinstance(block, Table):
            rows = (" | ".join(dict.fromkeys(cell.text.strip() for cell in row.cells)) for row in block.rows)
            blocks.append("\n".join(rows))
        else:
            blocks.append(block.text)
    return Reading("\n\n".join(blocks))


def _text(data: bytes) -> Reading:
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        return Reading(data.decode(encoding))
    except UnicodeDecodeError:
        return Reading(data.decode("cp1252", errors="replace"))  # Older Windows files.


def _letters(text: str) -> int:
    return sum(c.isalnum() for c in text)


def extract(kind: str, data: bytes) -> Reading:
    found = {"pdf": _pdf, "docx": _docx, "text": _text}[kind](data)
    text = unicodedata.normalize("NFC", found.text)
    # Postgres can't store these, and none of them are words.
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]", " ", text.replace("\r\n", "\n")).strip()
    if len(text) > MAX_CHARS:
        raise ReadingError("FILE_TOO_LONG")
    if not _letters(text):
        raise ReadingError("FILE_EMPTY")
    return Reading(text, found.note)


def _main() -> None:
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (_MEMORY_BYTES, _MEMORY_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (_SECONDS, _SECONDS))
    try:
        found = extract(sys.argv[1], sys.stdin.buffer.read())
        result = {"text": found.text, "note": found.note}
    except ReadingError as error:
        result = {"problem": error.code}
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    _main()
