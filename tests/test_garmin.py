import json
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from conftest import FakeGarminApi

from weightsync.garmin import GarminError, GarminSink, UnexpectedGarminResponse, parse_weigh_ins
from weightsync.models import Measurement

EST = timezone(timedelta(hours=-5))


def test_parse_range_shape():
    payload = {
        "dailyWeightSummaries": [
            {
                "summaryDate": "2026-11-20",
                "allWeightMetrics": [
                    {
                        "samplePk": 1,
                        "calendarDate": "2026-11-20",
                        "weight": 80050.0,
                        "timestampGMT": 1763640000000,
                        "sourceType": "MANUAL",
                    },
                ],
            },
            {
                "summaryDate": "2026-11-21",
                "latestWeight": {"calendarDate": "2026-11-21", "weight": 79800.0},
            },
        ],
        "totalAverage": {},
    }
    items = parse_weigh_ins(payload)
    assert len(items) == 2
    assert items[0].utc == datetime.fromtimestamp(1763640000, tz=UTC)
    assert items[0].weight_kg == pytest.approx(80.05)
    assert items[1].utc is None and items[1].calendar_date == date(2026, 11, 21)


def test_parse_dayview_shape_and_iso_timestamps():
    items = parse_weigh_ins(
        {"dateWeightList": [{"timestampGMT": "2026-11-20T12:00:00.0", "weight": 80000}]}
    )
    assert items[0].utc == datetime(2026, 11, 20, 12, tzinfo=UTC)


def test_parse_empty_is_fine():
    assert parse_weigh_ins({"dailyWeightSummaries": [], "totalAverage": None}) == []


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"somethingElse": []},
        {"dailyWeightSummaries": [{"allWeightMetrics": [{"weight": 80000}]}]},  # no time/date
        {"dateWeightList": ["x"]},
    ],
)
def test_parse_unknown_shapes_fail_closed(payload):
    with pytest.raises(UnexpectedGarminResponse):
        parse_weigh_ins(payload)


def _sink(tokens='{"di_token": "a", "di_refresh_token": "r", "di_client_id": "c"}'):
    sink = GarminSink(tokens, api_factory=FakeGarminApi, upload_pause_s=0)
    sink.login()
    return sink, FakeGarminApi.instances[-1]


def test_login_passes_inline_tokens():
    sink, api = _sink()
    assert api.login_arg.startswith("{")
    assert sink.logged_in


def test_login_requires_some_credentials():
    with pytest.raises(GarminError):
        GarminSink(None, api_factory=FakeGarminApi).login()


def test_login_failure_is_wrapped():
    class Boom(FakeGarminApi):
        def login(self, tokenstore=None):
            raise type("GarminConnectAuthenticationError", (Exception,), {})("bad token")

    with pytest.raises(GarminError, match="auth-garmin"):
        GarminSink('{"di_token": "a"}', api_factory=Boom).login()


def test_upload_uses_body_composition_when_fat_present():
    sink, api = _sink()
    sink.upload(Measurement(datetime(2026, 11, 20, 7, 0, tzinfo=EST), 80.054, 21.44))
    kind, kwargs = api.uploads[0]
    assert kind == "body_comp"
    assert kwargs == {
        "timestamp": "2026-11-20T07:00:00-05:00",
        "weight": 80.05,
        "percent_fat": 21.4,
    }


def test_upload_plain_weigh_in_otherwise():
    sink, api = _sink()
    sink.upload(Measurement(datetime(2026, 11, 20, 7, 0, tzinfo=EST), 79.8))
    assert api.uploads[0] == (
        "weigh_in",
        {"weight": 79.8, "unitKey": "kg", "timestamp": "2026-11-20T07:00:00-05:00"},
    )


def test_rotated_tokens_detected():
    sink, api = _sink()
    assert sink.rotated_tokens() is None
    api.client.tokens["di_refresh_token"] = "r2"
    assert json.loads(sink.rotated_tokens())["di_refresh_token"] == "r2"


def test_rotation_ignored_for_path_tokenstore(tmp_path):
    sink = GarminSink(str(tmp_path), api_factory=FakeGarminApi, upload_pause_s=0)
    sink.login()
    FakeGarminApi.instances[-1].client.tokens["di_token"] = "changed"
    assert sink.rotated_tokens() is None  # garminconnect rewrites the file itself


def test_listing_errors_are_wrapped():
    sink, api = _sink()

    def broken(*_):
        raise ConnectionError("down")

    api.get_weigh_ins = broken
    with pytest.raises(GarminError, match="existing"):
        sink.existing_weigh_ins(date(2026, 11, 1), date(2026, 11, 2))
