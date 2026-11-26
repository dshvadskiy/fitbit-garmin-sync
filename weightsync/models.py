"""Plain data types shared by the Google and Garmin sides."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime


@dataclass(frozen=True, slots=True)
class Measurement:
    """One weigh-in read from Google Health.

    ``timestamp`` is timezone-aware and carries the UTC offset the user was in
    when the measurement was taken, so Garmin shows it at the right local time.
    """

    timestamp: datetime
    weight_kg: float
    body_fat_pct: float | None = None
    source: str | None = None
    point_id: str | None = None

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None:
            raise ValueError("Measurement.timestamp must be timezone-aware")
        if not 0 < self.weight_kg < 1000:
            raise ValueError(f"implausible weight: {self.weight_kg} kg")

    @property
    def utc(self) -> datetime:
        return self.timestamp.astimezone(UTC)

    @property
    def key(self) -> str:
        """Stable identifier used in the optional local state file."""
        return self.utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    def describe(self) -> str:
        fat = f", {self.body_fat_pct:.1f}% fat" if self.body_fat_pct is not None else ""
        return f"{self.timestamp.isoformat(timespec='minutes')} {self.weight_kg:.2f} kg{fat}"


@dataclass(frozen=True, slots=True)
class GarminWeighIn:
    """An existing Garmin weigh-in, reduced to what deduplication needs."""

    utc: datetime | None
    calendar_date: date | None
    weight_kg: float | None
