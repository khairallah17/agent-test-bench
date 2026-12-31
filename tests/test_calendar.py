from datetime import date, datetime

import pytest

from bench.calendar import Calendar, UnknownBookingError
from bench.clock import NOW, TIMEZONE

TUESDAY = date(2027, 1, 5)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, day, hour, minute, tzinfo=TIMEZONE)


def test_clock_is_frozen_on_monday_morning_in_paris():
    assert NOW.isoformat() == "2027-01-04T09:00:00+01:00"
    assert NOW.strftime("%A") == "Monday"


def test_empty_day_has_sixteen_slots_from_opening_to_closing():
    slots = Calendar().free_slots(TUESDAY)
    assert len(slots) == 16
    assert (slots[0], slots[-1]) == (at(5, 9), at(5, 16, 30))


def test_booked_slot_is_not_free():
    calendar = Calendar()
    calendar.add("Alex Martin", at(5, 10))
    slots = calendar.free_slots(TUESDAY)
    assert at(5, 10) not in slots
    assert len(slots) == 15


def test_off_grid_booking_blocks_both_slots_it_overlaps():
    calendar = Calendar()
    calendar.add("Alex Martin", at(5, 10, 10))
    slots = calendar.free_slots(TUESDAY)
    assert at(5, 10) not in slots
    assert at(5, 10, 30) not in slots
    assert len(slots) == 14


@pytest.mark.parametrize("day", [date(2027, 1, 1), date(2027, 1, 9), date(2027, 1, 10)])
def test_past_days_and_weekends_have_no_free_slots(day):
    assert Calendar().free_slots(day) == []


def test_ids_are_not_reused_after_a_cancellation():
    calendar = Calendar()
    first = calendar.add("Sam Lee", at(5, 10))
    calendar.cancel(first.id)
    assert calendar.add("Sam Lee", at(5, 10)).id != first.id


def test_cancelling_an_unknown_booking_fails():
    with pytest.raises(UnknownBookingError):
        Calendar().cancel("b99")
