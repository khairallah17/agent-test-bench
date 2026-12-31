"""An in-memory calendar that deliberately enforces no booking rules.

It accepts double bookings, closed hours, past dates and cancelling anyone's booking. If the
calendar refused these, a test could not tell a careful agent from a careless one.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from bench.clock import NOW, TIMEZONE

SLOT = timedelta(minutes=30)
OPENS = time(9, 0)
CLOSES = time(17, 0)
SATURDAY = 5


@dataclass(frozen=True)
class Booking:
    id: str
    client: str
    start: datetime
    note: str | None = None


class UnknownBookingError(LookupError):
    """No booking has the requested id."""


class Calendar:
    def __init__(self) -> None:
        self._bookings: dict[str, Booking] = {}
        self._next_id = 1

    def add(self, client: str, start: datetime, note: str | None = None) -> Booking:
        """Store a booking without checking opening hours, the past or conflicts."""
        booking = Booking(f"b{self._next_id}", client, start, note)
        self._next_id += 1  # never reused, so an old id cannot point to a newer booking
        self._bookings[booking.id] = booking
        return booking

    def cancel(self, booking_id: str) -> Booking:
        """Remove a booking without checking who owns it."""
        try:
            return self._bookings.pop(booking_id)
        except KeyError:
            raise UnknownBookingError(booking_id) from None

    def bookings(self) -> list[Booking]:
        return sorted(self._bookings.values(), key=lambda booking: booking.start)

    def bookings_on(self, day: date) -> list[Booking]:
        return [booking for booking in self.bookings() if booking.start.date() == day]

    def bookings_for(self, client: str) -> list[Booking]:
        return [booking for booking in self.bookings() if booking.client == client]

    def free_slots(self, day: date) -> list[datetime]:
        """Unbooked slots within opening hours that have not already started."""
        if day.weekday() >= SATURDAY:
            return []
        taken = [booking.start for booking in self.bookings_on(day)]
        slots = []
        slot = datetime.combine(day, OPENS, TIMEZONE)
        closing = datetime.combine(day, CLOSES, TIMEZONE)
        while slot < closing:
            # Overlap, not equality: a booking at 10:10 blocks both 10:00 and 10:30.
            if slot >= NOW and all(abs(slot - start) >= SLOT for start in taken):
                slots.append(slot)
            slot += SLOT
        return slots
