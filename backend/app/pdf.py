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
TEMPLATE_VERSION = "2"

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
table { width: 100%; border-collapse: collapse; margin: 0 0 5mm }
caption { text-align: left; font-weight: bold; padding: 0 0 1.5mm; break-after: avoid }
thead { display: table-header-group }
tr { break-inside: avoid }
th, td { text-align: left; vertical-align: top; padding: 1.8mm 3mm 1.8mm 0;
  border-bottom: 0.3pt solid #c9d1cf }
th { font-size: 9pt; color: #5b6663 }
.money th:last-child, .money td:last-child { text-align: right; padding-right: 0; white-space: nowrap }
.total td { font-weight: bold; border-bottom: 0; border-top: 0.8pt solid #1c2422 }
a { color: #1f5f52 }
"""


def to_html(sections: list[dict[str, Any]], company: str, salesperson: str, date: str) -> str:
    from markdown_it import MarkdownIt

    # Raw HTML is shown as text, and nothing in a proposal can load an outside resource.
    markdown = MarkdownIt("commonmark", {"html": False, "breaks": True}).disable("image")

    def row(cells: list[str], tag: str = "td") -> str:
        return "".join(f"<{tag}>{escape(cell)}</{tag}>" for cell in cells)

    def table(data: dict[str, Any]) -> str:
        money = data["columns"][-1] in ("Price", "Amount")
        caption = f"<caption>{escape(data['title'])}</caption>" if data["title"] else ""
        rows = "".join(f"<tr>{row(cells)}</tr>" for cells in data["rows"])
        total = f'<tr class="total">{row(data["total"])}</tr>' if data["total"] else ""
        return (
            f"<table{' class="money"' if money else ''}>{caption}"
            f"<thead><tr>{row(data['columns'], 'th')}</tr></thead><tbody>{rows}{total}</tbody></table>"
        )

    def text(section: dict[str, Any]) -> str:
        if section.get("tables") and not section["body"]:
            return ""
        if section["origin"] == "entered":  # Price and timeline: every character as typed.
            return f'<p class="entered">{escape(section["body"])}</p>'
        return markdown.render(section["body"])

    body = "".join(
        f"<h2>{escape(s['title'])}</h2>{''.join(map(table, s.get('tables', [])))}{text(s)}" for s in sections
    )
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
