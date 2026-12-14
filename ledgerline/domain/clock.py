"""Business time. Never use datetime.now(); the Business date is frozen per Seed."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta


def next_business_day(d: date) -> date:
    """The next weekday after d. v1 has no bank holidays."""
    d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


@dataclass(frozen=True)
class BusinessClock:
    business_date: date

    def today(self) -> date:
        return self.business_date

    def now(self) -> datetime:
        """Fixed timestamp for the Business date (09:00 local, no timezone)."""
        return datetime.combine(self.business_date, time(9, 0, 0))

    def advance_day(self) -> "BusinessClock":
        return BusinessClock(next_business_day(self.business_date))
