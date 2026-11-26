"""Offline fakes for the Google Health API and the garminconnect client."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, ClassVar
from urllib.parse import urlparse

import pytest

from weightsync.google_health import SCOPE


class FakeResponse:
    def __init__(self, status: int, body: Any):
        self.status_code = status
        self._body = body
        self.content = json.dumps(body).encode()
        self.text = self.content.decode()

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 400

    def json(self) -> Any:
        return self._body


class FakeSession:
    """Routes requests by (method, path) to canned responses or callables."""

    def __init__(self, routes: dict[tuple[str, str], Any]):
        self.routes = routes
        self.calls: list[dict[str, Any]] = []
        self.headers: dict[str, str] = {}

    def _handle(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        path = urlparse(url).path
        record = {"method": method, "path": path, **kwargs}
        if isinstance(record.get("params"), dict):
            record["params"] = dict(record["params"])  # snapshot; callers mutate it
        self.calls.append(record)
        handler = self.routes[(method, path)]
        if callable(handler):
            return handler(**kwargs)
        if isinstance(handler, list):  # successive responses
            return handler.pop(0)
        return handler

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._handle("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._handle("POST", url, **kwargs)

    def mount(self, *args: Any) -> None:
        pass


def token_ok(**extra: Any) -> FakeResponse:
    return FakeResponse(
        200,
        {
            "access_token": "ya29.test",
            "expires_in": 3599,
            "scope": SCOPE,
            "token_type": "Bearer",
            **extra,
        },
    )


def weight_point(
    physical: str, grams: float, offset: str = "-18000s", platform: str = "FITBIT"
) -> dict:
    return {
        "name": f"users/me/dataTypes/weight/dataPoints/p{abs(hash(physical)) % 10_000}",
        "dataSource": {"recordingMethod": "PASSIVELY_MEASURED", "platform": platform},
        "weight": {
            "sampleTime": {"physicalTime": physical, "utcOffset": offset},
            "weightGrams": grams,
        },
    }


def fat_point(physical: str, pct: float, offset: str = "-18000s") -> dict:
    return {
        "dataSource": {"platform": "FITBIT"},
        "bodyFat": {
            "sampleTime": {"physicalTime": physical, "utcOffset": offset},
            "percentage": pct,
        },
    }


@dataclass
class FakeGarminClient:
    tokens: dict[str, Any] = field(
        default_factory=lambda: {"di_token": "a", "di_refresh_token": "r", "di_client_id": "c"}
    )

    def dumps(self) -> str:
        return json.dumps(self.tokens)


class FakeGarminApi:
    """Stands in for garminconnect.Garmin."""

    instances: ClassVar[list[FakeGarminApi]] = []

    def __init__(self, email: str | None = None, password: str | None = None, **_: Any):
        self.client = FakeGarminClient()
        self.weigh_ins: dict[str, Any] = {"dailyWeightSummaries": []}
        self.uploads: list[tuple[str, dict[str, Any]]] = []
        self.login_arg: str | None = None
        self.fail_upload = False
        FakeGarminApi.instances.append(self)

    def login(self, tokenstore: str | None = None) -> tuple[None, None]:
        self.login_arg = tokenstore
        return None, None

    def get_weigh_ins(self, startdate: str, enddate: str) -> dict[str, Any]:
        return self.weigh_ins

    def add_weigh_in(self, weight: float, unitKey: str = "kg", timestamp: str = "") -> dict:
        if self.fail_upload:
            raise RuntimeError("boom")
        self.uploads.append(
            ("weigh_in", {"weight": weight, "unitKey": unitKey, "timestamp": timestamp})
        )
        return {}

    def add_body_composition(
        self, timestamp: str, weight: float, percent_fat: float | None = None
    ) -> dict:
        if self.fail_upload:
            raise RuntimeError("boom")
        self.uploads.append(
            ("body_comp", {"timestamp": timestamp, "weight": weight, "percent_fat": percent_fat})
        )
        return {}


@pytest.fixture(autouse=True)
def _reset_fake_garmin():
    FakeGarminApi.instances.clear()
    yield
