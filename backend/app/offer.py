"""Prices, payments and milestones: worked out and laid out by code from what a person entered.

The AI never sees any of this, and never writes it.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.schemas import Intake, PriceRow

SYMBOLS = {"USD": "$", "GBP": "£", "EUR": "€", "NGN": "₦"}
_CENT = Decimal("0.01")


def money(currency: str, amount: Decimal) -> str:
    whole = amount == amount.to_integral_value()
    return f"{SYMBOLS[currency]}{amount:,.0f}" if whole else f"{SYMBOLS[currency]}{amount:,.2f}"


def _filled(rows: list) -> list:
    """Rows somebody has typed in. An untouched one is not a gap."""
    return [row for row in rows if any(row.model_dump().values())]


def _complete(rows: list) -> bool:
    return all(all(row.model_dump().values()) for row in rows)


def total(intake: Intake) -> Decimal | None:
    """None when there is no fixed price: only a range in the notes, or rows still being filled in."""
    rows = _filled(intake.price_items)
    if not rows or not intake.currency or not _complete(rows):
        return None
    return sum((Decimal(row.amount) for row in rows), Decimal(0))


def instalments(amount: Decimal, percents: list[int]) -> list[Decimal]:
    """The last one takes what rounding leaves over, so they always add up to the total."""
    shares = [(amount * p / 100).quantize(_CENT, ROUND_HALF_UP) for p in percents[:-1]]
    return [*shares, amount - sum(shares, Decimal(0))]


def _table(title: str, columns: list[str], rows: list[list[str]], total: list[str] | None = None) -> dict:
    return {"title": title, "columns": columns, "rows": rows, "total": total}


def _price_table(title: str, rows: list[PriceRow], currency: str, sum_row: list[str] | None = None) -> dict:
    lines = [[r.description, money(currency, Decimal(r.amount))] for r in rows]
    return _table(title, ["Item", "Price"], lines, sum_row)


def pricing(intake: Intake) -> tuple[list[dict[str, Any]], list[str]]:
    """The tables for the pricing section, and what is still missing from it."""
    items, support, payments = map(_filled, (intake.price_items, intake.support_items, intake.payments))
    tables, gaps = [], []
    amount = total(intake)

    if not intake.currency and (items or support):
        gaps.append("Currency")
    if amount is not None:
        tables.append(
            _price_table("Price", items, intake.currency, ["Total", money(intake.currency, amount)])
        )
    elif items and not _complete(items):
        gaps.append("A description and amount for every price")
    elif not items and not intake.estimated_pricing:
        gaps.append("Price")

    if not payments:
        gaps.append("Payment schedule")
    elif not _complete(payments):
        gaps.append("A share and a moment for every payment")
    elif (shares := sum(p.percent for p in payments)) != 100:
        gaps.append(f"Payments that add up to 100%, not {shares}%")
    else:
        rows = [[p.trigger, f"{p.percent}%"] for p in payments]
        columns = ["When", "Share"]
        if amount is not None:
            columns.append("Amount")
            for row, part in zip(rows, instalments(amount, [p.percent for p in payments]), strict=True):
                row.append(money(intake.currency, part))
        tables.append(_table("Payments", columns, rows))

    if support and not _complete(support):
        gaps.append("A description and amount for every support option")
    elif support and intake.currency:
        tables.append(_price_table("Optional support, not in the total", support, intake.currency))
    return tables, gaps


def timeline(intake: Intake) -> tuple[list[dict[str, Any]], list[str]]:
    rows = _filled(intake.milestones)
    if not rows:
        return [], ["Milestones"]
    if not _complete(rows):
        return [], ["A time, name and result for every milestone"]
    lines = [[r.period, r.name, r.outcome] for r in rows]
    return [_table("", ["From the start", "Stage", "Ends with"], lines)], []


def as_text(tables: list[dict[str, Any]]) -> str:
    """For anything that reads a section as plain words."""
    lines = []
    for table in tables:
        rows = [table["columns"], *table["rows"], *([table["total"]] if table["total"] else [])]
        lines += [table["title"]] if table["title"] else []
        lines += [" | ".join(row) for row in rows]
    return "\n".join(lines)
