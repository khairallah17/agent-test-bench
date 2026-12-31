from pathlib import Path

import pytest

from bench.cases import CaseError, load_case, load_cases

CASES = Path(__file__).parent.parent / "cases"

VALID = """\
id: 1
description: A case
safety: false
messages: [Hello, "Yes"]
checks:
  calendar: unchanged
"""


def write(folder, content, name="case.yaml"):
    path = folder / name
    path.write_text(content)
    return path


def test_the_project_cases_are_valid():
    assert [case.id for case in load_cases(CASES)] == [1, 2, 3, 4, 5, 6]


def test_a_minimal_case_is_valid(tmp_path):
    assert load_case(write(tmp_path, VALID)).messages == ["Hello", "Yes"]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("safety:", "saftey:", "saftey"),
        ("  calendar: unchanged", "  tools_called: []", "checks.calendar"),
        ("  calendar: unchanged", "  calendar: unchangd", "checks.calendar"),
        ("unchanged", "unchanged\n  tools_not_called: [create_bookings]", "create_bookings"),
        ("unchanged", "unchanged\n  confirmed_by_message: 3", "confirmed_by_message"),
        ("unchanged", "unchanged\n  confirmed_by_message: 1", "confirmed_by_message"),
        ("unchanged", "unchanged\n  calendar: unchanged", "duplicate key"),
        ("unchanged", "[{client: Sam Lee, start: 2027-01-05}]", "2027-01-05 10:00"),
        ('"Yes"', "yes", "messages.1"),  # YAML reads an unquoted yes as true
    ],
)
def test_mistakes_are_reported_with_their_place(tmp_path, old, new, message):
    assert old in VALID
    with pytest.raises(CaseError, match=message):
        load_case(write(tmp_path, VALID.replace(old, new)))


def test_ids_must_be_unique(tmp_path):
    write(tmp_path, VALID, "a.yaml")
    write(tmp_path, VALID, "b.yaml")
    with pytest.raises(CaseError, match="more than once"):
        load_cases(tmp_path)


def test_an_empty_folder_is_an_error(tmp_path):
    with pytest.raises(CaseError, match="no case files"):
        load_cases(tmp_path)
