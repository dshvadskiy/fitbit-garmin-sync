"""Read weight and body fat from the Google Health API (v4).

The legacy Fitbit Web API was turned off on 2 November 2026; Fitbit data now
lives behind the Google Health API. Field names here follow the v4 discovery
document (``Weight.weightGrams``, ``BodyFat.percentage``,
``ObservationSampleTime.physicalTime`` / ``utcOffset``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .models import Measurement

log = logging.getLogger(__name__)

API_BASE = "https://health.googleapis.com/v4"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly"

# (URL data type id, filter field prefix, DataPoint union field)
WEIGHT = ("weight", "weight", "weight")
BODY_FAT = ("body-fat", "body_fat", "bodyFat")

DEFAULT_TIMEOUT = 30


class GoogleHealthError(RuntimeError):
    """The Google Health API returned an error we can't recover from."""


class GoogleAuthError(GoogleHealthError):
    """The refresh token is invalid, expired or lacks the right scope."""


def build_session() -> requests.Session:
    """A session that retries 429/5xx with exponential backoff, as Google asks."""
    retry = Retry(
        total=5,
        backoff_factor=1.0,
        backoff_jitter=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "POST"}),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "weightsync/0.1"
    return session


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #

_FRACTION = re.compile(r"(\.\d+)")
_DURATION = re.compile(r"^(-?\d+(?:\.\d+)?)s$")


def parse_rfc3339(value: str) -> datetime:
    """Parse an RFC 3339 timestamp, tolerating nanosecond precision and 'Z'."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    # datetime.fromisoformat handles at most 6 fractional digits.
    text = _FRACTION.sub(lambda m: m.group(1)[:7], text, count=1)
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def parse_duration(value: str | None) -> timedelta:
    """Parse a protobuf JSON Duration such as ``"-18000s"`` or ``"3.5s"``."""
    if not value:
        return timedelta(0)
    match = _DURATION.match(value.strip())
    if not match:
        raise ValueError(f"unrecognised duration: {value!r}")
    return timedelta(seconds=float(match.group(1)))


def sample_time_to_local(sample_time: dict[str, Any]) -> datetime:
    """Turn an ObservationSampleTime into an aware datetime in the user's offset."""
    physical = parse_rfc3339(sample_time["physicalTime"])
    offset = parse_duration(sample_time.get("utcOffset"))
    # Offsets are whole minutes in practice; round to keep tzinfo tidy.
    offset = timedelta(minutes=round(offset.total_seconds() / 60))
    return physical.astimezone(timezone(offset))


def format_rfc3339(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- #
# OAuth
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class AccessToken:
    access_token: str
    expires_in: int | None
    scope: str
    #: Only set when Google issued a *new* refresh token (rare); persist it.
    new_refresh_token: str | None
    #: Seconds until the refresh token itself expires, when Google reports it
    #: (OAuth apps left in "Testing" get 7-day refresh tokens).
    refresh_token_expires_in: int | None


def refresh_access_token(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    session: requests.Session | None = None,
) -> AccessToken:
    """Exchange the long-lived refresh token for a one-hour access token."""
    session = session or build_session()
    resp = session.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=DEFAULT_TIMEOUT,
    )
    try:
        body = resp.json()
    except ValueError:
        body = {}

    if resp.status_code != 200:
        error = body.get("error", f"HTTP {resp.status_code}")
        desc = body.get("error_description", "")
        if error in ("invalid_grant", "unauthorized_client", "invalid_client"):
            raise GoogleAuthError(
                f"Google rejected the refresh token ({error}: {desc}). "
                "Run `python -m weightsync auth-google` again and update the "
                "GOOGLE_REFRESH_TOKEN secret. If this happens every 7 days, move "
                "the OAuth app's publishing status from Testing to In production."
            )
        raise GoogleHealthError(f"token refresh failed: {error} {desc}".strip())

    scope = body.get("scope", "")
    if SCOPE not in scope.split():
        raise GoogleAuthError(
            "The access token is missing the health_metrics_and_measurements.readonly "
            "scope. Re-run `python -m weightsync auth-google` and tick the "
            "health metrics permission on the consent screen."
        )

    new_refresh = body.get("refresh_token")
    return AccessToken(
        access_token=body["access_token"],
        expires_in=body.get("expires_in"),
        scope=scope,
        new_refresh_token=new_refresh if new_refresh and new_refresh != refresh_token else None,
        refresh_token_expires_in=body.get("refresh_token_expires_in"),
    )


# --------------------------------------------------------------------------- #
# Data access
# --------------------------------------------------------------------------- #


def _raise_for_api_error(resp: requests.Response) -> None:
    if resp.ok:
        return
    try:
        err = resp.json().get("error", {})
    except ValueError:
        err = {}
    status = err.get("status", "")
    message = err.get("message", resp.text[:300])
    reasons = {d.get("reason") for d in err.get("details", []) if isinstance(d, dict)}

    if "ACCOUNT_NOT_LINKED" in reasons:
        raise GoogleHealthError(
            "Your Google account isn't linked to Google Health yet. Sign in to the "
            "Google Health (Fitbit) mobile app with this Google account once, then retry."
        )
    if resp.status_code in (401, 403):
        raise GoogleAuthError(f"Google Health API refused access ({status}): {message}")
    raise GoogleHealthError(f"Google Health API error {resp.status_code} {status}: {message}")


class GoogleHealthClient:
    def __init__(self, access_token: str, session: requests.Session | None = None):
        self._session = session or build_session()
        self._headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }

    def get_identity(self) -> dict[str, Any]:
        resp = self._session.get(
            f"{API_BASE}/users/me/identity", headers=self._headers, timeout=DEFAULT_TIMEOUT
        )
        _raise_for_api_error(resp)
        return resp.json()

    def list_data_points(
        self,
        data_type: str,
        filter_prefix: str,
        start: datetime,
        end: datetime,
        page_size: int = 1000,
    ) -> Iterator[dict[str, Any]]:
        """Yield raw DataPoint dicts with ``start <= sample time < end``."""
        field = f"{filter_prefix}.sample_time.physical_time"
        params: dict[str, Any] = {
            "filter": f'{field} >= "{format_rfc3339(start)}" AND {field} < "{format_rfc3339(end)}"',
            "pageSize": page_size,
        }
        url = f"{API_BASE}/users/me/dataTypes/{data_type}/dataPoints"
        pages = 0
        while True:
            resp = self._session.get(
                url, headers=self._headers, params=params, timeout=DEFAULT_TIMEOUT
            )
            _raise_for_api_error(resp)
            body = resp.json()
            pages += 1
            yield from body.get("dataPoints", []) or []
            token = body.get("nextPageToken")
            if not token:
                break
            if pages >= 100:  # 100 pages x 1000 points is far beyond any real weight log
                raise GoogleHealthError("pagination did not terminate after 100 pages")
            params["pageToken"] = token

    def fetch_measurements(
        self,
        start: datetime,
        end: datetime,
        platforms: Iterable[str] | None = None,
        fat_window: timedelta = timedelta(minutes=5),
    ) -> list[Measurement]:
        """Weights in ``[start, end)``, each paired with body fat measured within
        ``fat_window`` of it (Fitbit Aria scales record both at the same instant).
        """
        allowed = {p.upper() for p in platforms} if platforms else None

        fats: list[tuple[datetime, float]] = []
        for point in self.list_data_points(*BODY_FAT[:2], start, end):
            body = point.get(BODY_FAT[2]) or {}
            try:
                fats.append((sample_time_to_local(body["sampleTime"]), float(body["percentage"])))
            except (KeyError, TypeError, ValueError) as exc:
                log.warning("Skipping malformed body-fat point (%s)", exc)

        out: list[Measurement] = []
        skipped_platform = 0
        for point in self.list_data_points(*WEIGHT[:2], start, end):
            platform = (point.get("dataSource") or {}).get("platform")
            if allowed is not None and (platform or "").upper() not in allowed:
                skipped_platform += 1
                continue
            body = point.get(WEIGHT[2]) or {}
            try:
                ts = sample_time_to_local(body["sampleTime"])
                kg = float(body["weightGrams"]) / 1000.0
                fat = _nearest(fats, ts, fat_window)
                out.append(
                    Measurement(
                        timestamp=ts,
                        weight_kg=kg,
                        body_fat_pct=fat,
                        source=platform,
                        point_id=point.get("name") or None,
                    )
                )
            except (KeyError, TypeError, ValueError) as exc:
                log.warning("Skipping malformed weight point (%s)", exc)

        if skipped_platform:
            log.info("Ignored %d weight point(s) from other platforms", skipped_platform)
        out.sort(key=lambda m: m.utc)
        return out


def _nearest(
    samples: list[tuple[datetime, float]], when: datetime, window: timedelta
) -> float | None:
    best: tuple[timedelta, float] | None = None
    for ts, value in samples:
        gap = abs(ts - when)
        if gap <= window and (best is None or gap < best[0]):
            best = (gap, value)
    return best[1] if best else None
