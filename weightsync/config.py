"""Settings, read from environment variables or an ``--env-file``."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

CONFIG_DIR = Path("~/.config/weightsync").expanduser()
DEFAULT_GOOGLE_TOKEN_FILE = CONFIG_DIR / "google_refresh_token"
DEFAULT_GARMIN_TOKEN_DIR = Path("~/.garminconnect").expanduser()


class ConfigError(ValueError):
    pass


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if value <= 0:
        raise ConfigError(f"{name} must be positive")
    return value


def load_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines. No shell expansion."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key] = value
    return values


@dataclass(frozen=True)
class Config:
    google_client_id: str
    google_client_secret: str
    google_refresh_token: str
    #: Where the refresh token came from when it was read from a file (local use);
    #: a rotated token is written back there.
    google_refresh_token_file: Path | None
    garmin_tokens: str | None
    garmin_email: str | None
    garmin_password: str | None
    lookback_days: int
    max_uploads: int
    source_platforms: tuple[str, ...]
    state_file: Path | None
    dry_run: bool

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        missing = [n for n in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET") if not env.get(n)]

        refresh = (env.get("GOOGLE_REFRESH_TOKEN") or "").strip()
        token_file: Path | None = None
        if not refresh:
            token_file = Path(
                env.get("GOOGLE_REFRESH_TOKEN_FILE") or DEFAULT_GOOGLE_TOKEN_FILE
            ).expanduser()
            if token_file.is_file():
                refresh = token_file.read_text(encoding="utf-8").strip()
            else:
                missing.append("GOOGLE_REFRESH_TOKEN (or GOOGLE_REFRESH_TOKEN_FILE)")

        garmin_tokens = (env.get("GARMINTOKENS") or "").strip() or None
        if garmin_tokens is None and DEFAULT_GARMIN_TOKEN_DIR.is_dir():
            garmin_tokens = str(DEFAULT_GARMIN_TOKEN_DIR)
        email = env.get("GARMIN_EMAIL") or None
        password = env.get("GARMIN_PASSWORD") or None
        if not garmin_tokens and not (email and password):
            missing.append("GARMINTOKENS (or GARMIN_EMAIL + GARMIN_PASSWORD)")

        if missing:
            raise ConfigError("missing settings: " + ", ".join(missing))

        platforms = tuple(
            p.strip().upper()
            for p in (env.get("SYNC_SOURCE_PLATFORMS") or "").split(",")
            if p.strip()
        )
        state = env.get("SYNC_STATE_FILE")
        return cls(
            google_client_id=env["GOOGLE_CLIENT_ID"].strip(),
            google_client_secret=env["GOOGLE_CLIENT_SECRET"].strip(),
            google_refresh_token=refresh,
            google_refresh_token_file=token_file,
            garmin_tokens=garmin_tokens,
            garmin_email=email,
            garmin_password=password,
            lookback_days=_int(env, "SYNC_LOOKBACK_DAYS", 7),
            max_uploads=_int(env, "SYNC_MAX_UPLOADS", 30),
            source_platforms=platforms,
            state_file=Path(state).expanduser() if state else None,
            dry_run=_truthy(env.get("SYNC_DRY_RUN")),
        )
