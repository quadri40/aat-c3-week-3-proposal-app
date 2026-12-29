"""Makes the client PDF from a locked proposal. Nothing here is saved.

Rendering runs in its own short-lived process, so a slow or crashing document can be stopped
without taking the API down with it.
"""

import json
import subprocess
import sys
import threading
from html import escape
from typing import Any

from app.config import get_settings
from app.errors import AppError

# Recorded with each approval. Raise it whenever the look or layout below changes.
TEMPLATE_VERSION = "1"

# Each render needs its own process and memory, so only a couple run at once.
_slots = threading.BoundedSemaphore(2)
_WAIT_SECONDS = 10

_STYLE = """
@page { size: A4; margin: 22mm 20mm 24mm;
  @bottom-left { content: "Koya Talent"; font: 8pt sans-serif; color: #5b6663 }
  @bottom-right { content: "Page " counter(page) " of " counter(pages);
    font: 8pt sans-serif; color: #5b6663 } }
body { font: 10.5pt/1.55 "Liberation Sans", "DejaVu Sans", sans-serif; color: #1c2422;
  overflow-wrap: anywhere }
h1 { font-size: 22pt; line-height: 1.2; margin: 0 0 3mm }
.meta { color: #5b6663; margin: 0 0 10mm }
h2 { font-size: 13pt; margin: 8mm 0 2mm; break-after: avoid }
h3, h4, h5, h6 { font-size: 11pt; margin: 4mm 0 1mm; break-after: avoid }
p, ul, ol { margin: 0 0 3mm; orphans: 2; widows: 2 }
ul, ol { padding-left: 6mm }
li { margin-bottom: 1mm }
.entered { white-space: pre-wrap }
a { color: #1f5f52 }
"""


def to_html(sections: list[dict[str, Any]], company: str, salesperson: str, date: str) -> str:
    from markdown_it import MarkdownIt

    # Raw HTML is shown as text, and nothing in a proposal can load an outside resource.
    markdown = MarkdownIt("commonmark", {"html": False, "breaks": True}).disable("image")

    def text(section: dict[str, Any]) -> str:
        if section["origin"] == "entered":  # Price and timeline: every character as typed.
            return f'<p class="entered">{escape(section["body"])}</p>'
        return markdown.render(section["body"])

    body = "".join(f"<h2>{escape(s['title'])}</h2>{text(s)}" for s in sections)
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>Proposal for {escape(company)}</title><style>{_STYLE}</style></head><body>"
        f"<h1>Proposal for {escape(company)}</h1>"
        f'<p class="meta">Prepared by {escape(salesperson)}, Koya Talent<br>{escape(date)}</p>'
        f"{body}</body></html>"
    )


def render(sections: list[dict[str, Any]], company: str, salesperson: str, date: str) -> bytes:
    if not _slots.acquire(timeout=_WAIT_SECONDS):
        raise AppError(
            "PDF_BUSY",
            "Too many PDFs are being made right now. Try again in a moment.",
            status=503,
            stage="pdf",
            retryable=True,
        )
    try:
        return _render(sections, company, salesperson, date)
    finally:
        _slots.release()


def _render(sections: list[dict[str, Any]], company: str, salesperson: str, date: str) -> bytes:
    payload = {"sections": sections, "company": company, "salesperson": salesperson, "date": date}
    try:
        done = subprocess.run(  # noqa: S603 - fixed command, input goes through stdin
            [sys.executable, "-m", "app.pdf"],
            input=json.dumps(payload).encode(),
            capture_output=True,
            timeout=get_settings().pdf_timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        done = None
    if done is None or done.returncode or not done.stdout.startswith(b"%PDF-"):
        raise AppError(
            "PDF_FAILED",
            "We couldn't make the PDF. Try again.",
            status=500,
            stage="pdf",
            retryable=True,
        )
    return done.stdout


def _main() -> None:
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher

    html = to_html(**json.load(sys.stdin))
    sys.stdout.buffer.write(HTML(string=html, url_fetcher=URLFetcher(allowed_protocols=[])).write_pdf())


if __name__ == "__main__":
    _main()
