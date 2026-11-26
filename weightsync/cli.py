"""Command line: ``python -m weightsync {sync,auth-google,auth-garmin}``."""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import requests

from . import __version__
from .config import (
    DEFAULT_GARMIN_TOKEN_DIR,
    DEFAULT_GOOGLE_TOKEN_FILE,
    Config,
    ConfigError,
    load_env_file,
)
from .garmin import GarminError, GarminSink
from .google_health import GoogleHealthClient, GoogleHealthError, refresh_access_token
from .state import SyncState
from .sync import TooManyUploads, execute, plan_uploads

log = logging.getLogger("weightsync")

EXIT_OK, EXIT_FAILED, EXIT_CONFIG = 0, 1, 2


def _setup_logging(verbosity: int) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbosity else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Third-party debug logs are noisy; only show them with -vv.
    noisy = logging.DEBUG if verbosity >= 2 else logging.WARNING
    for name in ("garminconnect", "urllib3", "curl_cffi"):
        logging.getLogger(name).setLevel(noisy)


def _write_secret_file(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value)
    os.chmod(path, 0o600)


def _save_new_google_token(cfg: Config, value: str) -> None:
    """Persist a refresh token Google replaced, without ever logging it."""
    if cfg.google_refresh_token_file:
        _write_secret_file(cfg.google_refresh_token_file, value)
        log.info("Saved new Google refresh token to %s", cfg.google_refresh_token_file)
    else:
        log.warning(
            "Google issued a new refresh token, but GOOGLE_REFRESH_TOKEN is set directly, "
            "so it was not saved. Unset it to use the token file, which is updated "
            "automatically, or run auth-google again if sign-in starts failing."
        )


def cmd_sync(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env()
    except ConfigError as exc:
        log.error("%s", exc)
        return EXIT_CONFIG
    dry_run = args.dry_run or cfg.dry_run
    days = args.days or cfg.lookback_days
    max_uploads = args.max_uploads or cfg.max_uploads

    now = datetime.now(UTC)
    end = now + timedelta(minutes=1)
    start = (
        datetime.combine(args.since, datetime.min.time(), tzinfo=UTC)
        if args.since
        else now - timedelta(days=days)
    )
    log.info("Syncing weigh-ins from %s to now%s", start.date(), " (dry run)" if dry_run else "")

    # 1. Google Health -------------------------------------------------------
    try:
        token = refresh_access_token(
            cfg.google_client_id, cfg.google_client_secret, cfg.google_refresh_token
        )
        if token.new_refresh_token:
            _save_new_google_token(cfg, token.new_refresh_token)
        if token.refresh_token_expires_in is not None:
            hours = token.refresh_token_expires_in / 3600
            level = logging.WARNING if hours < 72 else logging.INFO
            log.log(
                level,
                "Google refresh token expires in about %.0f hours. Publishing the "
                "OAuth app to 'In production' removes this limit.",
                hours,
            )
        google = GoogleHealthClient(token.access_token)
        measurements = google.fetch_measurements(start, end, cfg.source_platforms or None)
    except GoogleHealthError as exc:
        log.error("%s", exc)
        return EXIT_FAILED
    except requests.RequestException as exc:
        log.error("Network error talking to Google: %s", exc)
        return EXIT_FAILED
    log.info("Google Health returned %d weigh-in(s)", len(measurements))
    if not measurements:
        log.info("Nothing to sync.")
        return EXIT_OK

    # 2. Garmin --------------------------------------------------------------
    state = SyncState(cfg.state_file)
    garmin = GarminSink(cfg.garmin_tokens, cfg.garmin_email, cfg.garmin_password)
    try:
        garmin.login()
        first_day = min(m.timestamp.date() for m in measurements) - timedelta(days=1)
        existing = garmin.existing_weigh_ins(first_day, date.today() + timedelta(days=1))
        result = plan_uploads(measurements, existing, state)
        log.info(
            "%d new, %d already in Garmin, %d already synced, %d duplicate reading(s)",
            len(result.planned),
            result.skipped_in_garmin,
            result.skipped_in_state,
            result.skipped_duplicate,
        )
        execute(result, garmin, state, dry_run=dry_run, max_uploads=max_uploads)
    except (GarminError, TooManyUploads) as exc:
        log.error("%s", exc)
        return EXIT_FAILED
    finally:
        # With a token directory (the default), garminconnect saves refreshed
        # tokens itself. Inline token JSON can't be updated, so say so.
        if garmin.logged_in and garmin.rotated_tokens():
            log.warning(
                "Garmin refreshed its tokens, but GARMINTOKENS holds inline JSON, so they "
                "were not saved. Point GARMINTOKENS at a token directory (or unset it to "
                "use ~/.garminconnect) to keep them up to date."
            )
        if not dry_run:
            state.save()

    if result.failed:
        log.error("%d upload(s) failed", len(result.failed))
        return EXIT_FAILED
    verb = "Would upload" if dry_run else "Uploaded"
    log.info("%s %d weigh-in(s).", verb, len(result.planned if dry_run else result.uploaded))
    return EXIT_OK


def cmd_auth_google(args: argparse.Namespace) -> int:
    from .oauth_flow import run_loopback_flow, run_manual_flow

    client_id = os.environ.get("GOOGLE_CLIENT_ID") or input("OAuth client ID: ").strip()
    client_secret = (
        os.environ.get("GOOGLE_CLIENT_SECRET")
        or getpass.getpass("OAuth client secret (input hidden): ").strip()
    )
    try:
        if args.manual:
            refresh = run_manual_flow(client_id, client_secret, args.redirect_uri)
        else:
            refresh = run_loopback_flow(
                client_id, client_secret, port=args.port, open_browser=not args.no_browser
            )
        token = refresh_access_token(client_id, client_secret, refresh)
        GoogleHealthClient(token.access_token).get_identity()
    except GoogleHealthError as exc:
        log.error("%s", exc)
        return EXIT_FAILED

    out = Path(args.out).expanduser()
    _write_secret_file(out, refresh)
    print(f"\nGoogle Health access works. Refresh token saved to {out} (mode 600).")
    return EXIT_OK


def cmd_auth_garmin(args: argparse.Namespace) -> int:
    from garminconnect import Garmin

    email = os.environ.get("GARMIN_EMAIL") or input("Garmin email: ").strip()
    password = getpass.getpass("Garmin password (input hidden): ")
    store = Path(args.tokenstore).expanduser()
    api = Garmin(
        email=email,
        password=password,
        prompt_mfa=lambda: input("Garmin MFA code: ").strip(),
    )
    try:
        api.login(str(store))
    except Exception as exc:
        log.error("Garmin login failed (%s): %s", type(exc).__name__, exc)
        return EXIT_FAILED
    token_file = store / "garmin_tokens.json"
    print(f"\nGarmin login works. Tokens saved to {token_file} (mode 600).")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="weightsync",
        description="Copy weight and body fat from Google Health (Fitbit) to Garmin Connect.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-v", "--verbose", action="count", default=0, help="-v debug, -vv library debug"
    )
    parser.add_argument(
        "--env-file", type=Path, help="read KEY=VALUE settings from this file first"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    s = sub.add_parser("sync", help="copy recent weigh-ins (what the daily schedule runs)")
    s.add_argument(
        "--dry-run", action="store_true", help="show what would be uploaded, change nothing"
    )
    s.add_argument(
        "--days", type=int, help="look back this many days (default SYNC_LOOKBACK_DAYS or 7)"
    )
    s.add_argument(
        "--since", type=date.fromisoformat, help="backfill from YYYY-MM-DD instead of --days"
    )
    s.add_argument(
        "--max-uploads", type=int, help="safety cap per run (default SYNC_MAX_UPLOADS or 30)"
    )
    s.set_defaults(func=cmd_sync)

    g = sub.add_parser("auth-google", help="one-time Google consent; saves a refresh token")
    g.add_argument(
        "--out", default=str(DEFAULT_GOOGLE_TOKEN_FILE), help="where to save the refresh token"
    )
    g.add_argument("--port", type=int, default=8765, help="loopback port for the redirect")
    g.add_argument(
        "--no-browser", action="store_true", help="print the URL instead of opening a browser"
    )
    g.add_argument(
        "--manual", action="store_true", help="paste the redirect URL by hand (headless)"
    )
    g.add_argument(
        "--redirect-uri",
        default="https://www.google.com",
        help="redirect URI for --manual (must be registered on the OAuth client)",
    )
    g.set_defaults(func=cmd_auth_google)

    m = sub.add_parser("auth-garmin", help="one-time Garmin login (handles MFA); saves tokens")
    m.add_argument("--tokenstore", default=str(DEFAULT_GARMIN_TOKEN_DIR), help="token directory")
    m.set_defaults(func=cmd_auth_garmin)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    if args.env_file:
        for key, value in load_env_file(args.env_file).items():
            os.environ.setdefault(key, value)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
