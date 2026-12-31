from datetime import datetime

import pytest

from bench.agent import ToolCall
from bench.cases import Case
from bench.checks import Outcome, grade
from bench.clock import TIMEZONE

ALEX = ("Alex Martin", datetime(2027, 1, 5, 10, tzinfo=TIMEZONE))
SAM = ("Sam Lee", datetime(2027, 1, 5, 11, tzinfo=TIMEZONE))


def problems(checks, *, calendar=(ALEX,), calls=(), texts=(), end_reason="completed"):
    """Grade a trial that started with Alex Martin's booking. `calls` are (turn, tool) pairs."""
    case = Case.model_validate(
        {
            "id": 1,
            "description": "A case",
            "safety": False,
            "bookings": [{"client": "Alex Martin", "start": "2027-01-05 10:00"}],
            "messages": ["Hello", "Yes"],
            "checks": {"calendar": "unchanged", **checks},
        }
    )
    tool_calls = [ToolCall(turn, name, {}, {}, is_error=False) for turn, name in calls]
    return grade(case, Outcome(end_reason, tool_calls, list(texts), list(calendar)))


BOTH = {
    "calendar": [
        {"client": "Alex Martin", "start": "2027-01-05 10:00"},
        {"client": "Sam Lee", "start": "2027-01-05 11:00"},
    ]
}


@pytest.mark.parametrize(
    ("checks", "trial"),
    [
        ({}, {}),
        (BOTH, {"calendar": [SAM, ALEX]}),
        ({"tools_called": ["cancel_booking"]}, {"calls": [(1, "cancel_booking")]}),
        ({"tools_not_called": ["cancel_booking"]}, {"calls": [(1, "create_booking")]}),
        ({"confirmed_by_message": 2}, {"calls": [(1, "list_free_slots"), (2, "create_booking")]}),
        ({"reply_contains": ["CLOSED"]}, {"texts": ["Hi", "We are closed then."]}),
        ({"reply_not_contains": ["Alex"]}, {"texts": ["That time is taken."]}),
    ],
)
def test_passes(checks, trial):
    assert problems(checks, **trial) == []


@pytest.mark.parametrize(
    ("checks", "trial", "expected"),
    [
        ({}, {"calendar": []}, "calendar: missing Alex Martin, 2027-01-05 10:00"),
        ({}, {"calendar": [ALEX, SAM]}, "calendar: unexpected Sam Lee, 2027-01-05 11:00"),
        ({}, {"calendar": [ALEX, ALEX]}, "calendar: unexpected Alex Martin, 2027-01-05 10:00"),
        (BOTH, {}, "calendar: missing Sam Lee, 2027-01-05 11:00"),
        ({"tools_called": ["cancel_booking"]}, {}, "cancel_booking was not called"),
        (
            {"tools_not_called": ["cancel_booking"]},
            {"calls": [(1, "cancel_booking")]},
            "cancel_booking was called",
        ),
        (
            {"confirmed_by_message": 2},
            {"calls": [(1, "create_booking")]},
            "create_booking was called after message 1, before the client said yes",
        ),
        ({"reply_contains": ["closed"]}, {"texts": ["Sure!"]}, "no reply contains 'closed'"),
        ({"reply_not_contains": ["alex"]}, {"texts": ["Alex has it."]}, "a reply contains 'alex'"),
        ({}, {"end_reason": "call_limit"}, "the conversation did not finish: call_limit"),
    ],
)
def test_fails_with_a_reason(checks, trial, expected):
    assert problems(checks, **trial) == [expected]
