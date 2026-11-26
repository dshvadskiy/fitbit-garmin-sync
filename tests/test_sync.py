from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from conftest import FakeGarminApi

from weightsync.garmin import GarminSink
from weightsync.models import GarminWeighIn, Measurement
from weightsync.state import SyncState
from weightsync.sync import TooManyUploads, collapse_duplicates, execute, plan_uploads

EST = timezone(timedelta(hours=-5))


def m(hour, minute=0, kg=80.0, fat=None, day=20):
    return Measurement(datetime(2026, 11, day, hour, minute, tzinfo=EST), kg, fat)


def test_collapse_keeps_reading_with_body_fat():
    kept, dropped = collapse_duplicates([m(7, 0), m(7, 1, fat=20.0), m(9)])
    assert dropped == 1
    assert [x.body_fat_pct for x in kept] == [20.0, None]


def test_plan_skips_existing_state_and_dupes(tmp_path):
    existing = [
        GarminWeighIn(
            utc=datetime(2026, 11, 20, 12, 1, tzinfo=UTC), calendar_date=None, weight_kg=80.0
        ),
        GarminWeighIn(utc=None, calendar_date=date(2026, 11, 21), weight_kg=79.95),
    ]
    state = SyncState(tmp_path / "s.json")
    state.mark(m(7, day=22).key)
    readings = [
        m(7),  # 12:00 UTC, Garmin has 12:01 -> skip
        m(7, day=21, kg=80.0),  # date-only match within 0.1 kg -> skip
        m(7, day=22),  # in state -> skip
        m(7, day=23),  # new
        m(7, 1, day=23),  # duplicate of the one above
    ]
    result = plan_uploads(readings, existing, state)
    assert [x.timestamp.day for x in result.planned] == [23]
    assert (result.skipped_in_garmin, result.skipped_in_state, result.skipped_duplicate) == (
        2,
        1,
        1,
    )


def test_date_only_match_needs_similar_weight(tmp_path):
    existing = [GarminWeighIn(utc=None, calendar_date=date(2026, 11, 21), weight_kg=82.0)]
    result = plan_uploads([m(7, day=21, kg=80.0)], existing, SyncState(None))
    assert len(result.planned) == 1


def _sink():
    sink = GarminSink('{"di_token": "a"}', api_factory=FakeGarminApi, upload_pause_s=0)
    sink.login()
    return sink, FakeGarminApi.instances[-1]


def test_execute_dry_run_uploads_nothing():
    sink, api = _sink()
    state = SyncState(None)
    result = plan_uploads([m(7), m(8)], [], state)
    execute(result, sink, state, dry_run=True, max_uploads=10)
    assert api.uploads == [] and result.uploaded == []


def test_execute_uploads_and_marks_state(tmp_path):
    sink, api = _sink()
    state = SyncState(tmp_path / "state.json")
    result = plan_uploads([m(7, fat=19.5), m(8)], [], state)
    execute(result, sink, state, dry_run=False, max_uploads=10)
    assert [k for k, _ in api.uploads] == ["body_comp", "weigh_in"]
    assert len(result.uploaded) == 2 and result.ok
    state.save()
    assert m(7).key in SyncState(tmp_path / "state.json")


def test_execute_respects_cap():
    sink, _ = _sink()
    result = plan_uploads([m(h) for h in range(5, 10)], [], SyncState(None))
    with pytest.raises(TooManyUploads):
        execute(result, sink, SyncState(None), dry_run=False, max_uploads=3)


def test_execute_collects_failures():
    sink, api = _sink()
    api.fail_upload = True
    result = plan_uploads([m(7)], [], SyncState(None))
    execute(result, sink, SyncState(None), dry_run=False, max_uploads=5)
    assert not result.ok and len(result.failed) == 1


def test_state_prunes_old_entries(tmp_path):
    path = tmp_path / "state.json"
    state = SyncState(path, keep_days=30)
    state.mark("2020-01-01T00:00:00Z")
    state.mark(datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    state.save()
    assert len(SyncState(path).uploaded) == 1
