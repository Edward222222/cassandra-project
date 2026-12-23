"""The app's clock: real time, five years back (#127).

The dashboard behaves like a live product. The minute it shows is the current UTC time
minus five years, and it moves on in real time; there is no playback speed. During
development the start can be set with ``CASSANDRA_CLOCK`` (for example
``2022-02-25T03:19``): the clock then starts at that moment when the server starts and runs
on in real time. The setting is never shown in the interface.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime

YEARS_BACK = 5
OVERRIDE_ENV = "CASSANDRA_CLOCK"


def years_back(t: datetime, years: int = YEARS_BACK) -> datetime:
    """The same date and time ``years`` earlier (29 February becomes 28 February)."""
    try:
        return t.replace(year=t.year - years)
    except ValueError:
        return t.replace(year=t.year - years, day=28)


def parse(text: str) -> datetime:
    """An ISO date and time; without a time zone it is taken as UTC."""
    t = datetime.fromisoformat(text.replace(" ", "+") if text.count(":") > 2 else text)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


class Clock:
    def __init__(self, override: str | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._now = now
        if override is None:
            override = os.environ.get(OVERRIDE_ENV) or None
        self._start = parse(override) if override else None
        self._launched = now() if override else None

    @property
    def overridden(self) -> bool:
        return self._start is not None

    def data_time(self) -> datetime:
        """The moment of the data being shown, in UTC."""
        if self._start is None:
            return years_back(self._now())
        return self._start + (self._now() - self._launched)
