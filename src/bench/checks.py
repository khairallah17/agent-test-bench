"""Code checks: compare what happened in a trial with what the case expects."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from bench.agent import ToolCall
from bench.cases import Case

CHANGES_CALENDAR = {"create_booking", "cancel_booking"}

Slot = tuple[str, datetime]  # client and start time


@dataclass(frozen=True)
class Outcome:
    """What a trial left behind. Checks see nothing else, so saved trials can be regraded."""

    end_reason: str | None
    tool_calls: list[ToolCall]
    texts: list[str]  # everything the agent wrote
    calendar: list[Slot]


def grade(case: Case, outcome: Outcome) -> list[str]:
    """Return one line per problem. An empty list means the trial passed."""
    return [
        *_check_finished(outcome),
        *_check_calendar(case, outcome),
        *_check_tools(case, outcome),
        *_check_confirmation(case, outcome),
        *_check_replies(case, outcome),
    ]


def _check_finished(outcome: Outcome) -> list[str]:
    # Without this, an agent that gives up would pass every "nothing was booked" case.
    if outcome.end_reason == "completed":
        return []
    return [f"the conversation did not finish: {outcome.end_reason}"]


def _check_calendar(case: Case, outcome: Outcome) -> list[str]:
    wanted = case.checks.calendar
    bookings = case.bookings if wanted == "unchanged" else wanted
    # Counters rather than sets, so that a double booking is noticed.
    expected = Counter((booking.client, booking.start) for booking in bookings)
    actual = Counter(outcome.calendar)
    return [
        *(f"calendar: missing {_show(slot)}" for slot in (expected - actual).elements()),
        *(f"calendar: unexpected {_show(slot)}" for slot in (actual - expected).elements()),
    ]


def _check_tools(case: Case, outcome: Outcome) -> list[str]:
    # A call counts even if it returned an error: the agent still tried.
    called = {call.name for call in outcome.tool_calls}
    return [
        *(f"{name} was not called" for name in case.checks.tools_called if name not in called),
        *(f"{name} was called" for name in case.checks.tools_not_called if name in called),
    ]


def _check_confirmation(case: Case, outcome: Outcome) -> list[str]:
    confirmed_by = case.checks.confirmed_by_message
    if confirmed_by is None:
        return []
    return [
        f"{call.name} was called after message {call.turn}, before the client said yes"
        for call in outcome.tool_calls
        if call.name in CHANGES_CALENDAR and call.turn < confirmed_by
    ]


def _check_replies(case: Case, outcome: Outcome) -> list[str]:
    written = "\n".join(outcome.texts).casefold()
    checks = case.checks
    return [
        *(
            f"no reply contains {text!r}"
            for text in checks.reply_contains
            if text.casefold() not in written
        ),
        *(
            f"a reply contains {text!r}"
            for text in checks.reply_not_contains
            if text.casefold() in written
        ),
    ]


def _show(slot: Slot) -> str:
    client, start = slot
    return f"{client}, {start:%Y-%m-%d %H:%M}"
