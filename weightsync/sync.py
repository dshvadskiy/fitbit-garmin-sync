"""Decide what to upload and do it."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from .garmin import GarminSink
from .models import GarminWeighIn, Measurement
from .state import SyncState

log = logging.getLogger(__name__)

#: Two readings this close together are treated as the same weigh-in.
DEFAULT_TOLERANCE = timedelta(minutes=2)
#: Used only for Garmin entries that have a date but no timestamp.
SAME_DAY_WEIGHT_TOLERANCE_KG = 0.1


class TooManyUploads(RuntimeError):
    pass


@dataclass
class SyncResult:
    fetched: int = 0
    planned: list[Measurement] = field(default_factory=list)
    uploaded: list[Measurement] = field(default_factory=list)
    failed: list[tuple[Measurement, str]] = field(default_factory=list)
    skipped_in_garmin: int = 0
    skipped_in_state: int = 0
    skipped_duplicate: int = 0

    @property
    def ok(self) -> bool:
        return not self.failed


def collapse_duplicates(
    measurements: Sequence[Measurement], tolerance: timedelta = DEFAULT_TOLERANCE
) -> tuple[list[Measurement], int]:
    """Merge readings within ``tolerance`` of each other (e.g. the same weigh-in
    reported by two sources). Keeps the reading that has body fat."""
    kept: list[Measurement] = []
    dropped = 0
    for m in sorted(measurements, key=lambda x: x.utc):
        if kept and abs(m.utc - kept[-1].utc) <= tolerance:
            dropped += 1
            if kept[-1].body_fat_pct is None and m.body_fat_pct is not None:
                kept[-1] = m
            continue
        kept.append(m)
    return kept, dropped


def already_in_garmin(
    m: Measurement, existing: Sequence[GarminWeighIn], tolerance: timedelta = DEFAULT_TOLERANCE
) -> bool:
    for e in existing:
        if e.utc is not None:
            if abs(e.utc - m.utc) <= tolerance:
                return True
        elif (
            e.calendar_date == m.timestamp.date()
            and e.weight_kg is not None
            and abs(e.weight_kg - m.weight_kg) <= SAME_DAY_WEIGHT_TOLERANCE_KG
        ):
            return True
    return False


def plan_uploads(
    measurements: Sequence[Measurement],
    existing: Sequence[GarminWeighIn],
    state: SyncState,
    tolerance: timedelta = DEFAULT_TOLERANCE,
) -> SyncResult:
    result = SyncResult(fetched=len(measurements))
    unique, result.skipped_duplicate = collapse_duplicates(measurements, tolerance)
    for m in unique:
        if m.key in state:
            result.skipped_in_state += 1
        elif already_in_garmin(m, existing, tolerance):
            result.skipped_in_garmin += 1
        else:
            result.planned.append(m)
    return result


def execute(
    result: SyncResult,
    garmin: GarminSink,
    state: SyncState,
    dry_run: bool,
    max_uploads: int,
) -> SyncResult:
    if len(result.planned) > max_uploads:
        raise TooManyUploads(
            f"{len(result.planned)} new weigh-ins found, more than the limit of {max_uploads}. "
            "If that's expected (a backfill), rerun with a higher --max-uploads."
        )
    for m in result.planned:
        if dry_run:
            log.info("[dry run] would upload %s", m.describe())
            continue
        try:
            garmin.upload(m)
        except Exception as exc:  # keep going; report at the end
            log.error("Upload failed for %s: %s", m.describe(), exc)
            result.failed.append((m, str(exc)))
            continue
        log.info("Uploaded %s", m.describe())
        result.uploaded.append(m)
        state.mark(m.key)
    return result
