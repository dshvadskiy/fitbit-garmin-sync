"""Write weigh-ins to Garmin Connect via the unofficial ``garminconnect`` library.

Garmin has no public consumer write API. ``garminconnect`` (>= 0.3, no longer
based on ``garth``) talks to the same endpoints as the Garmin Connect app. It
can break when Garmin changes its login flow, so failures here are reported
loudly and never retried in a tight loop.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from .models import GarminWeighIn, Measurement

log = logging.getLogger(__name__)


class GarminError(RuntimeError):
    pass


class UnexpectedGarminResponse(GarminError):
    """Garmin's weigh-in listing didn't look like anything we know.

    We refuse to upload in that case: if we can't see existing entries we
    can't deduplicate, and blind uploads would create duplicates every day.
    """


def _looks_like_json(value: str) -> bool:
    return value.lstrip().startswith("{")


def _to_kg(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    # Garmin's weight service reports grams; tolerate kg just in case.
    return number / 1000.0 if number > 1000 else number


def _to_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value / 1000.0, tz=UTC)
    if isinstance(value, str):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    raise ValueError(f"unrecognised timestamp {value!r}")


def _to_date(value: Any) -> date | None:
    if isinstance(value, str) and value:
        return date.fromisoformat(value[:10])
    return None


def parse_weigh_ins(payload: Any) -> list[GarminWeighIn]:
    """Flatten Garmin's weigh-in listing into :class:`GarminWeighIn` records.

    Accepts the ``weight/range`` shape (``dailyWeightSummaries[].allWeightMetrics[]``)
    and the ``weight/dayview`` shape (``dateWeightList[]``). Anything else raises
    :class:`UnexpectedGarminResponse`.
    """
    if not isinstance(payload, dict):
        raise UnexpectedGarminResponse(f"expected a JSON object, got {type(payload).__name__}")

    raw: list[dict[str, Any]] = []
    if "dailyWeightSummaries" in payload:
        for day in payload.get("dailyWeightSummaries") or []:
            metrics = day.get("allWeightMetrics")
            if metrics is None and day.get("latestWeight"):
                metrics = [day["latestWeight"]]
            raw.extend(metrics or [])
    elif "dateWeightList" in payload:
        raw.extend(payload.get("dateWeightList") or [])
    else:
        raise UnexpectedGarminResponse(f"unknown weigh-in response keys: {sorted(payload)[:10]}")

    out: list[GarminWeighIn] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise UnexpectedGarminResponse("weigh-in entry is not an object")
        try:
            item = GarminWeighIn(
                utc=_to_utc(entry.get("timestampGMT")),
                calendar_date=_to_date(entry.get("calendarDate")),
                weight_kg=_to_kg(entry.get("weight")),
            )
        except (TypeError, ValueError) as exc:
            raise UnexpectedGarminResponse(f"unparseable weigh-in entry: {exc}") from exc
        if item.utc is None and item.calendar_date is None:
            raise UnexpectedGarminResponse(
                "weigh-in entry has neither timestampGMT nor calendarDate"
            )
        out.append(item)
    return out


def _default_api_factory(**kwargs: Any) -> Any:
    from garminconnect import Garmin  # imported lazily so tests don't need it

    return Garmin(**kwargs)


class GarminSink:
    """Thin wrapper that logs in, lists existing weigh-ins and uploads new ones."""

    def __init__(
        self,
        tokens: str | None,
        email: str | None = None,
        password: str | None = None,
        api_factory: Callable[..., Any] | None = None,
        upload_pause_s: float = 1.0,
    ) -> None:
        self._tokens = tokens
        self._email = email
        self._password = password
        self._factory = api_factory
        self._pause = upload_pause_s
        self._api: Any = None
        self._initial_token_json: dict[str, Any] | None = None
        if tokens and _looks_like_json(tokens):
            try:
                self._initial_token_json = json.loads(tokens)
            except json.JSONDecodeError as exc:
                raise GarminError("GARMINTOKENS looks like JSON but doesn't parse") from exc

    def login(self) -> None:
        if not self._tokens and not (self._email and self._password):
            raise GarminError("set GARMINTOKENS (recommended) or GARMIN_EMAIL + GARMIN_PASSWORD")
        factory = self._factory or _default_api_factory
        api = factory(email=self._email, password=self._password)
        try:
            api.login(self._tokens)
        except Exception as exc:  # garminconnect raises several unrelated types
            name = type(exc).__name__
            hint = ""
            if "TooManyRequests" in name:
                hint = " Garmin is rate-limiting logins; wait before retrying."
            elif "Authentication" in name:
                hint = (
                    " Saved tokens were rejected. Run `python -m weightsync auth-garmin` "
                    "again to log in and save fresh tokens."
                )
            raise GarminError(f"Garmin login failed ({name}): {exc}.{hint}") from exc
        self._api = api

    @property
    def logged_in(self) -> bool:
        return self._api is not None

    @property
    def api(self) -> Any:
        if self._api is None:
            raise GarminError("call login() first")
        return self._api

    def existing_weigh_ins(self, start: date, end: date) -> list[GarminWeighIn]:
        try:
            payload = self.api.get_weigh_ins(start.isoformat(), end.isoformat())
        except Exception as exc:
            raise GarminError(
                f"could not list existing Garmin weigh-ins ({type(exc).__name__}): {exc}"
            ) from exc
        entries = parse_weigh_ins(payload)
        log.info("Garmin already has %d weigh-in(s) between %s and %s", len(entries), start, end)
        return entries

    def upload(self, m: Measurement) -> None:
        ts = m.timestamp.isoformat()
        kg = round(m.weight_kg, 2)
        if m.body_fat_pct is not None:
            # FIT upload; carries body fat. Offsets in ``ts`` are honoured since 0.3.17.
            self.api.add_body_composition(ts, weight=kg, percent_fat=round(m.body_fat_pct, 1))
        else:
            self.api.add_weigh_in(weight=kg, unitKey="kg", timestamp=ts)
        if self._pause:
            time.sleep(self._pause)

    def current_tokens(self) -> str | None:
        """The session's token JSON (same format as ``garmin_tokens.json``)."""
        client = getattr(self._api, "client", None)
        dumps = getattr(client, "dumps", None)
        return dumps() if callable(dumps) else None

    def rotated_tokens(self) -> str | None:
        """New token JSON if it differs from what GARMINTOKENS held, else ``None``.

        Only meaningful when GARMINTOKENS was inline JSON. When it is a directory
        path (the default), ``garminconnect`` rewrites the file itself.
        """
        if self._initial_token_json is None:
            return None
        current = self.current_tokens()
        if not current:
            return None
        if json.loads(current) != self._initial_token_json:
            return current
        return None
