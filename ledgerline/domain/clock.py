"""Business time. Never use datetime.now(); the Business date is frozen per Seed."""

from dataclasses import dataclass
from datetime import date, datetime, time


@dataclass(frozen=True)
class BusinessClock:
    business_date: date

    def today(self) -> date:
        return self.business_date

    def now(self) -> datetime:
        """Fixed timestamp for the Business date (09:00 local, no timezone)."""
        return datetime.combine(self.business_date, time(9, 0, 0))
