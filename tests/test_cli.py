"""End-to-end runs of ``weightsync sync`` against offline fakes."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import FakeGarminApi, FakeResponse, FakeSession, fat_point, token_ok, weight_point

from weightsync import cli, garmin, google_health

TOKENS = {"di_token": "a", "di_refresh_token": "r", "di_client_id": "c"}


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(monkeypatch, tmp_path):
    for k in list(__import__("os").environ):
        if k.startswith(("GOOGLE_", "GARMIN", "SYNC_")):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "refresh")
    monkeypatch.setenv("GARMINTOKENS", json.dumps(TOKENS))
    monkeypatch.setattr(garmin, "_default_api_factory", FakeGarminApi)
    monkeypatch.setattr(garmin.time, "sleep", lambda _s: None)
    return tmp_path


def _google(monkeypatch, weights, fats=(), token=None):
    session = FakeSession(
        {
            ("POST", "/token"): token or token_ok(),
            ("GET", "/v4/users/me/dataTypes/weight/dataPoints"): FakeResponse(
                200, {"dataPoints": list(weights)}
            ),
            ("GET", "/v4/users/me/dataTypes/body-fat/dataPoints"): FakeResponse(
                200, {"dataPoints": list(fats)}
            ),
        }
    )
    monkeypatch.setattr(google_health, "build_session", lambda: session)
    return session


def test_dry_run_end_to_end(env, monkeypatch, caplog):
    yesterday = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    _google(
        monkeypatch, [weight_point(_iso(yesterday), 80_100)], [fat_point(_iso(yesterday), 20.2)]
    )
    caplog.set_level("INFO")
    assert cli.main(["sync", "--dry-run"]) == 0
    api = FakeGarminApi.instances[-1]
    assert api.uploads == []
    assert "would upload" in caplog.text


def test_real_run_uploads_and_warns_on_unsavable_garmin_tokens(env, monkeypatch, caplog):
    when = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=3)
    _google(monkeypatch, [weight_point(_iso(when), 79_900)])

    original_login = FakeGarminApi.login

    def login_and_rotate(self, tokenstore=None):
        self.client.tokens = {**TOKENS, "di_refresh_token": "rotated"}
        return original_login(self, tokenstore)

    monkeypatch.setattr(FakeGarminApi, "login", login_and_rotate)
    caplog.set_level("INFO")
    assert cli.main(["sync"]) == 0
    api = FakeGarminApi.instances[-1]
    assert [k for k, _ in api.uploads] == ["weigh_in"]
    assert "GARMINTOKENS holds inline JSON" in caplog.text
    assert "rotated" not in caplog.text  # token values are never logged


def test_existing_entries_are_not_reuploaded(env, monkeypatch):
    when = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=3)
    _google(monkeypatch, [weight_point(_iso(when), 79_900)])

    def seeded_get(self, s, e):
        return {
            "dailyWeightSummaries": [
                {
                    "allWeightMetrics": [
                        {"timestampGMT": int(when.timestamp() * 1000), "weight": 79900.0}
                    ]
                }
            ]
        }

    monkeypatch.setattr(FakeGarminApi, "get_weigh_ins", seeded_get)
    assert cli.main(["sync"]) == 0
    assert FakeGarminApi.instances[-1].uploads == []


def test_unknown_garmin_shape_aborts_without_uploading(env, monkeypatch):
    when = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=3)
    _google(monkeypatch, [weight_point(_iso(when), 79_900)])
    monkeypatch.setattr(FakeGarminApi, "get_weigh_ins", lambda self, s, e: {"weird": 1})
    assert cli.main(["sync"]) == 1
    assert FakeGarminApi.instances[-1].uploads == []


def test_new_google_token_is_saved_to_token_file(env, monkeypatch):
    token_file = env / "google_refresh_token"
    token_file.write_text("refresh")
    monkeypatch.delenv("GOOGLE_REFRESH_TOKEN")
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN_FILE", str(token_file))
    _google(monkeypatch, [], token=token_ok(refresh_token="new-google-refresh"))
    assert cli.main(["sync"]) == 0
    assert token_file.read_text() == "new-google-refresh"
    assert oct(token_file.stat().st_mode & 0o777) == "0o600"


def test_new_google_token_from_env_var_warns(env, monkeypatch, caplog):
    _google(monkeypatch, [], token=token_ok(refresh_token="new-google-refresh"))
    caplog.set_level("INFO")
    assert cli.main(["sync"]) == 0
    assert "was not saved" in caplog.text
    assert "new-google-refresh" not in caplog.text


def test_no_data_skips_garmin_login(env, monkeypatch):
    _google(monkeypatch, [])
    assert cli.main(["sync"]) == 0
    assert FakeGarminApi.instances == []


def test_missing_config_exit_code(monkeypatch, tmp_path):
    for k in list(__import__("os").environ):
        if k.startswith(("GOOGLE_", "GARMIN")):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN_FILE", str(tmp_path / "nope"))
    monkeypatch.setattr("weightsync.config.DEFAULT_GARMIN_TOKEN_DIR", tmp_path / "none")
    assert cli.main(["sync"]) == 2


def test_google_auth_failure_exit_code(env, monkeypatch):
    _google(monkeypatch, [], token=FakeResponse(400, {"error": "invalid_grant"}))
    assert cli.main(["sync"]) == 1
