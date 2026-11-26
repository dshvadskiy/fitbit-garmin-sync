from datetime import UTC, datetime, timedelta

import pytest
from conftest import FakeResponse, FakeSession, fat_point, token_ok, weight_point

from weightsync.google_health import (
    GoogleAuthError,
    GoogleHealthClient,
    GoogleHealthError,
    parse_duration,
    parse_rfc3339,
    refresh_access_token,
    sample_time_to_local,
)

WEIGHT_PATH = "/v4/users/me/dataTypes/weight/dataPoints"
FAT_PATH = "/v4/users/me/dataTypes/body-fat/dataPoints"
START = datetime(2026, 11, 19, tzinfo=UTC)
END = datetime(2026, 11, 26, tzinfo=UTC)


def test_parse_rfc3339_handles_nanos_and_z():
    dt = parse_rfc3339("2026-11-20T12:34:56.123456789Z")
    assert dt == datetime(2026, 11, 20, 12, 34, 56, 123456, tzinfo=UTC)
    assert parse_rfc3339("2026-11-20T12:34:56Z").tzinfo is not None


@pytest.mark.parametrize(
    ("raw", "seconds"), [("-18000s", -18000), ("3.5s", 3.5), ("0s", 0), (None, 0), ("", 0)]
)
def test_parse_duration(raw, seconds):
    assert parse_duration(raw) == timedelta(seconds=seconds)


def test_parse_duration_rejects_garbage():
    with pytest.raises(ValueError):
        parse_duration("5 minutes")


def test_sample_time_keeps_local_offset():
    local = sample_time_to_local({"physicalTime": "2026-11-20T12:00:00Z", "utcOffset": "-18000s"})
    assert local.hour == 7
    assert local.utcoffset() == timedelta(hours=-5)
    assert local.astimezone(UTC) == datetime(2026, 11, 20, 12, tzinfo=UTC)


def test_refresh_ok():
    session = FakeSession({("POST", "/token"): token_ok()})
    tok = refresh_access_token("id", "secret", "refresh", session=session)
    assert tok.access_token == "ya29.test"
    assert tok.new_refresh_token is None
    assert session.calls[0]["data"]["grant_type"] == "refresh_token"


def test_refresh_reports_rotated_token_and_expiry():
    session = FakeSession(
        {("POST", "/token"): token_ok(refresh_token="new-refresh", refresh_token_expires_in=604800)}
    )
    tok = refresh_access_token("id", "secret", "old-refresh", session=session)
    assert tok.new_refresh_token == "new-refresh"
    assert tok.refresh_token_expires_in == 604800


def test_refresh_same_token_is_not_rotation():
    session = FakeSession({("POST", "/token"): token_ok(refresh_token="refresh")})
    assert refresh_access_token("id", "s", "refresh", session=session).new_refresh_token is None


def test_refresh_invalid_grant_gives_actionable_error():
    session = FakeSession(
        {
            ("POST", "/token"): FakeResponse(
                400, {"error": "invalid_grant", "error_description": "expired"}
            )
        }
    )
    with pytest.raises(GoogleAuthError, match="auth-google"):
        refresh_access_token("id", "secret", "refresh", session=session)


def test_refresh_without_health_scope_fails():
    session = FakeSession(
        {("POST", "/token"): FakeResponse(200, {"access_token": "x", "scope": "openid"})}
    )
    with pytest.raises(GoogleAuthError, match="scope"):
        refresh_access_token("id", "secret", "refresh", session=session)


def test_list_paginates_and_builds_filter():
    pages = [
        FakeResponse(
            200,
            {"dataPoints": [weight_point("2026-11-20T12:00:00Z", 80000)], "nextPageToken": "t2"},
        ),
        FakeResponse(200, {"dataPoints": [weight_point("2026-11-21T12:00:00Z", 79900)]}),
    ]
    session = FakeSession({("GET", WEIGHT_PATH): pages})
    client = GoogleHealthClient("tok", session=session)
    points = list(client.list_data_points("weight", "weight", START, END))
    assert len(points) == 2
    first, second = session.calls
    assert first["params"]["filter"] == (
        'weight.sample_time.physical_time >= "2026-11-19T00:00:00Z" AND '
        'weight.sample_time.physical_time < "2026-11-26T00:00:00Z"'
    )
    assert "pageToken" not in first["params"]
    assert second["params"]["pageToken"] == "t2"
    assert first["headers"]["Authorization"] == "Bearer tok"


def test_fetch_measurements_pairs_body_fat_and_filters_platform():
    session = FakeSession(
        {
            ("GET", FAT_PATH): FakeResponse(
                200, {"dataPoints": [fat_point("2026-11-20T12:00:01Z", 21.4)]}
            ),
            ("GET", WEIGHT_PATH): FakeResponse(
                200,
                {
                    "dataPoints": [
                        weight_point("2026-11-21T12:00:00Z", 79_800),  # no fat nearby
                        weight_point("2026-11-20T12:00:00Z", 80_050),  # fat 1 s later
                        weight_point("2026-11-22T12:00:00Z", 79_500, platform="HEALTH_CONNECT"),
                    ]
                },
            ),
        }
    )
    client = GoogleHealthClient("tok", session=session)
    ms = client.fetch_measurements(START, END, platforms=["fitbit"])
    assert [round(m.weight_kg, 2) for m in ms] == [80.05, 79.8]  # sorted by time
    assert ms[0].body_fat_pct == 21.4
    assert ms[1].body_fat_pct is None
    assert ms[0].timestamp.utcoffset() == timedelta(hours=-5)
    assert ms[0].source == "FITBIT"
    # body-fat filter uses the snake_case prefix
    assert session.calls[0]["params"]["filter"].startswith("body_fat.sample_time.physical_time")


def test_fetch_skips_malformed_points():
    session = FakeSession(
        {
            ("GET", FAT_PATH): FakeResponse(200, {}),
            ("GET", WEIGHT_PATH): FakeResponse(
                200,
                {
                    "dataPoints": [
                        {"weight": {"weightGrams": 1}},
                        weight_point("2026-11-20T12:00:00Z", 81000),
                    ]
                },
            ),
        }
    )
    ms = GoogleHealthClient("tok", session=session).fetch_measurements(START, END)
    assert len(ms) == 1


def test_account_not_linked_message():
    body = {
        "error": {
            "code": 400,
            "status": "FAILED_PRECONDITION",
            "message": "not linked",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                    "reason": "ACCOUNT_NOT_LINKED",
                }
            ],
        }
    }
    session = FakeSession({("GET", WEIGHT_PATH): FakeResponse(400, body)})
    client = GoogleHealthClient("tok", session=session)
    with pytest.raises(GoogleHealthError, match="mobile app"):
        list(client.list_data_points("weight", "weight", START, END))


def test_403_is_auth_error():
    body = {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "nope"}}
    session = FakeSession({("GET", WEIGHT_PATH): FakeResponse(403, body)})
    with pytest.raises(GoogleAuthError):
        list(
            GoogleHealthClient("t", session=session).list_data_points(
                "weight", "weight", START, END
            )
        )
