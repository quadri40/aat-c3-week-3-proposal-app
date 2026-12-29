import pytest

from app.masking import Masker, PlaceholderError
from app.schemas import Intake
from tests.conftest import INTAKE


@pytest.fixture
def masker():
    return Masker(Intake(**INTAKE))


@pytest.mark.parametrize(
    "text",
    [
        "Dana Reyes, DANA REYES and dana  reyes",
        "Dana's team; Reyes agreed",
        "Acme Robotics Ltd, acme robotics, ACME ROBOTICS",
        "Write to dana@acme.example or DANA@ACME.EXAMPLE or cfo.office+x@acme.co.uk",
        "Call +44 20 7946 0958, (212) 555-0147, 415-555-0132 or 08031234567",
        "Sam Sales promised Sam would follow up",
    ],
)
def test_identifiers_never_leave(masker, text):
    masked = masker.mask(text).lower()
    for secret in ("dana", "reyes", "acme", "sam ", "@", "7946", "555", "0803"):
        assert secret not in masked


@pytest.mark.parametrize(
    "text",
    [
        "$25,000 - $30,000 over 2026-2027",
        "From 2026-12-29 to 2027-01-15",
        "Budget 1,200,000 and 150000 rows",
        "Danavale and Acmetown are places; we will reyestimate",
    ],
)
def test_ordinary_numbers_and_words_survive(masker, text):
    assert masker.mask(text) == text


def test_same_value_gets_same_placeholder_across_runs(masker):
    first = masker.mask("a@x.example then b@x.example then A@x.example")
    assert first == "[[EMAIL_1]] then [[EMAIL_2]] then [[EMAIL_1]]"
    again = Masker(Intake(**INTAKE), masker.mapping)
    assert again.mask("b@x.example and c@x.example") == "[[EMAIL_2]] and [[EMAIL_3]]"


def test_round_trip(masker):
    masked = masker.mask("Dana Reyes at Acme Robotics Ltd, dana@acme.example")
    assert masker.restore([masked]) == ["Dana Reyes at Acme Robotics Ltd, dana@acme.example"]


def test_client_text_cannot_smuggle_in_a_placeholder(masker):
    masked = masker.mask("Put [[SALESPERSON_NAME]] here, or [[[[CLIENT_EMAIL]]]]")
    assert masked == "Put [SALESPERSON_NAME] here, or [CLIENT_EMAIL]"
    # If a model echoes it, the draft is refused rather than filled with a real value.
    with pytest.raises(PlaceholderError):
        masker.restore(masked)


@pytest.mark.parametrize(
    "text",
    [
        "[[CEO_NAME]]",
        "[[client_name]]",
        "[CLIENT_NAME]",
        "[[CLIENT_NAME]",
        "CLIENT_NAME",
        "[[ CLIENT_NAME ]]",
    ],
)
def test_altered_or_invented_placeholders_are_refused(masker, text):
    assert masker.problems(text)
    with pytest.raises(PlaceholderError):
        masker.restore(text)


def test_problem_messages_do_not_reveal_values(masker):
    assert "Dana" not in str(masker.problems("[[CLIENT_NAME] [[X]]"))


def test_awkward_names():
    masker = Masker(Intake(client_name="Dr. José O'Neil-Smith (Jr)", company_name="C++ & Co. [EU]"))
    text = "José met Dr. José O'Neil-Smith (Jr) of C++ & Co. [EU]"
    masked = masker.mask(text)
    assert "José" not in masked and "C++" not in masked
    assert masker.restore(masked) == text


def test_blank_and_one_letter_values_are_ignored():
    assert Masker(Intake(client_name="A")).mask("A plan") == "A plan"
