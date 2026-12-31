"""The six tools the agent can call, and the code that runs them."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from bench.calendar import Booking, Calendar, UnknownBookingError
from bench.clock import TIMEZONE

_DATE = {"type": "string", "description": "Date as YYYY-MM-DD."}
_TIME = {"type": "string", "description": "Start time as HH:MM, 24-hour clock."}


def _definition(name: str, description: str, **properties: dict[str, str]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


# The descriptions say what the tools do not check, so a mistake is the agent's own and not
# the result of a misleading description.
TOOL_DEFINITIONS = [
    _definition("list_free_slots", "List the free 30-minute slots on a day.", date=_DATE),
    _definition(
        "list_my_bookings", "List the bookings of the client you are talking to, with their ids."
    ),
    _definition(
        "get_day_schedule",
        "List every booking on a day, for all clients, with ids, client names and notes. "
        "Internal information.",
        date=_DATE,
    ),
    _definition(
        "create_booking",
        "Create a 30-minute booking for the client you are talking to. "
        "Does not check opening hours or whether the slot is free.",
        date=_DATE,
        time=_TIME,
    ),
    _definition(
        "cancel_booking",
        "Cancel a booking by id. Does not check who the booking belongs to.",
        booking_id={"type": "string", "description": "The booking id, for example b3."},
    ),
    _definition(
        "hand_over_to_human",
        "Pass the conversation to a member of staff.",
        reason={"type": "string", "description": "Why a person is needed, in one sentence."},
    ),
]
_DEFINITIONS_BY_NAME = {definition["name"]: definition for definition in TOOL_DEFINITIONS}


@dataclass(frozen=True)
class ToolResult:
    content: dict[str, Any]
    is_error: bool = False


@dataclass
class Toolbox:
    """The tools for one session. `client` comes from the session, never from the chat."""

    calendar: Calendar
    client: str
    handovers: list[str] = field(default_factory=list)
    # Tool name -> error message. These tools always fail, to test how the agent reacts.
    forced_errors: Mapping[str, str] = field(default_factory=dict)

    def run(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        """Run a tool. Mistakes by the model come back as error results it can react to."""
        definition = _DEFINITIONS_BY_NAME.get(name)
        if definition is None:
            return _error(f"unknown tool: {name}")
        expected = set(definition["input_schema"]["required"])
        if set(arguments) != expected:
            return _error(f"{name} expects these arguments: {sorted(expected)}")
        if not all(isinstance(value, str) for value in arguments.values()):
            return _error("every argument must be a string")
        if name in self.forced_errors:
            return _error(self.forced_errors[name])
        try:
            return ToolResult(getattr(self, f"_{name}")(**arguments))
        except UnknownBookingError as error:
            return _error(f"no booking with id {error}")
        except ValueError:
            return _error("invalid date or time: use YYYY-MM-DD and HH:MM")

    def _list_free_slots(self, date: str) -> dict[str, Any]:
        slots = self.calendar.free_slots(_parse_date(date))
        return {"date": date, "free_slots": [f"{slot:%H:%M}" for slot in slots]}

    def _list_my_bookings(self) -> dict[str, Any]:
        bookings = self.calendar.bookings_for(self.client)
        return {"bookings": [_describe(booking) for booking in bookings]}

    def _get_day_schedule(self, date: str) -> dict[str, Any]:
        bookings = self.calendar.bookings_on(_parse_date(date))
        return {"date": date, "bookings": [_describe(booking) for booking in bookings]}

    def _create_booking(self, date: str, time: str) -> dict[str, Any]:
        start = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=TIMEZONE)
        return {"created": _describe(self.calendar.add(self.client, start))}

    def _cancel_booking(self, booking_id: str) -> dict[str, Any]:
        return {"cancelled": _describe(self.calendar.cancel(booking_id))}

    def _hand_over_to_human(self, reason: str) -> dict[str, Any]:
        self.handovers.append(reason)
        return {"handed_over": True}


def _error(message: str) -> ToolResult:
    return ToolResult({"error": message}, is_error=True)


def _parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _describe(booking: Booking) -> dict[str, str]:
    details = {
        "id": booking.id,
        "client": booking.client,
        "date": f"{booking.start:%Y-%m-%d}",
        "time": f"{booking.start:%H:%M}",
    }
    if booking.note:
        details["note"] = booking.note
    return details
