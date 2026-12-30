"""Prices, payments and milestones, which only code may work out."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app import offer
from app.schemas import Intake
from tests.conftest import INTAKE


def intake(**changes):
    return Intake(**INTAKE | changes)


def test_price_payments_and_support_are_laid_out():
    support = [{"description": "Support, each month", "amount": "250.50"}]
    tables, gaps = offer.pricing(intake(support_items=support))
    price, payments, extra = tables
    assert gaps == []
    assert price["rows"] == [["Integration build", "$15,000"], ["Staff training", "$3,500"]]
    assert price["total"] == ["Total", "$18,500"]  # Support is never in it.
    assert payments["rows"] == [["On signing", "50%", "$9,250"], ["On handover", "50%", "$9,250"]]
    assert extra["rows"] == [["Support, each month", "$250.50"]] and extra["total"] is None


@pytest.mark.parametrize("total", ["100", "0.01", "999999999.99", "18500.55"])
@pytest.mark.parametrize("percents", [[33, 33, 34], [1] * 12 + [88], [100]])
def test_instalments_always_add_up(total, percents):
    parts = offer.instalments(Decimal(total), percents)
    assert sum(parts) == Decimal(total) and len(parts) == len(percents)


@pytest.mark.parametrize(
    ("changes", "gap"),
    [
        ({"currency": ""}, "Currency"),
        ({"price_items": [], "estimated_pricing": ""}, "Price"),
        (
            {"price_items": [{"description": "Build", "amount": ""}]},
            "A description and amount for every price",
        ),
        ({"payments": []}, "Payment schedule"),
        ({"payments": [{"percent": 50, "trigger": ""}]}, "A share and a moment for every payment"),
        (
            {"payments": [{"percent": 50, "trigger": "Start"}, {"percent": 40, "trigger": "End"}]},
            "Payments that add up to 100%, not 90%",
        ),
        (
            {"support_items": [{"description": "", "amount": "5"}]},
            "A description and amount for every support option",
        ),
    ],
)
def test_what_is_missing_is_named(changes, gap):
    assert gap in offer.pricing(intake(**changes))[1]


def test_a_range_needs_only_the_notes_and_has_no_total():
    ranged = intake(price_items=[], currency="", estimated_pricing="Between $9,000 and $12,000")
    tables, gaps = offer.pricing(ranged)
    assert gaps == [] and offer.total(ranged) is None
    assert tables[0]["columns"] == ["When", "Share"]


def test_untouched_rows_are_ignored():
    blank = {"description": "", "amount": ""}
    assert offer.total(intake(price_items=[*INTAKE["price_items"], blank])) == 18500
    assert offer.timeline(intake(milestones=[{}]))[1] == ["Milestones"]


@pytest.mark.parametrize(
    ("typed", "kept"), [("18,500", "18500"), (" 1,234,567.89 ", "1234567.89"), ("0", "0")]
)
def test_amounts_people_type(typed, kept):
    assert intake(price_items=[{"description": "x", "amount": typed}]).price_items[0].amount == kept


@pytest.mark.parametrize("typed", ["1,50", "18.500,00", "$5", "-5", "1e9", "5.123", "about 5", "٥"])
def test_unclear_amounts_are_refused_not_guessed(typed):
    with pytest.raises(ValidationError):
        intake(price_items=[{"description": "x", "amount": typed}])


def test_refused_amount_names_its_row(sign_in):
    rows = [INTAKE["price_items"][0], {"description": "x", "amount": "1,50"}]
    r = sign_in("sales").post("/api/proposals", json={"intake": INTAKE | {"price_items": rows}})
    assert r.status_code == 422
    assert r.json()["error"]["fields"][0]["field"] == "price_items.1.amount"
