"""The frozen clock. Nothing the agent or the calendar sees may depend on the real time.

If "now" moved, "tomorrow" would mean a different day in every run and two runs could not
be compared.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("Europe/Paris")
NOW = datetime(2027, 1, 4, 9, 0, tzinfo=TIMEZONE)  # a Monday
