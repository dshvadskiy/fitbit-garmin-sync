# weightsync: Fitbit (Google Health) weight to Garmin Connect

Copies your weigh-ins, with body fat when the scale records it, from Fitbit to
Garmin Connect. It runs once a day on your own computer: launchd on macOS, or a
systemd timer on Linux.

```
Google Health API v4  --read-->  weightsync  --write-->  Garmin Connect
(weight, body fat)               dedupe, dry run          (weigh-in / body composition)
```

## Read this first

- **Fitbit data now comes from the Google Health API.** Google turned off the
  legacy Fitbit Web API and its OAuth endpoints on 2 November 2026. Old Fitbit
  tokens don't carry over, so you set up a Google Cloud OAuth client instead.
- **Garmin has no public write API for consumers.** This uses the widely used
  but unofficial [`garminconnect`](https://github.com/cyberjunky/python-garminconnect)
  library (0.3.x, which no longer depends on `garth`). Garmin can change its
  login and break it; pin the version and update when that happens.
- **Your tokens stay on your computer.** They're created there and kept in
  files only your user can read, outside the repo (see
  [Where things are stored](#where-things-are-stored)). Nothing here asks you
  to paste a password or token anywhere else.

## How it works

1. Refreshes a Google access token from your long-lived refresh token.
2. Lists `weight` and `body-fat` data points for the last 7 days (configurable)
   and pairs each weight with body fat measured within 5 minutes of it.
3. Logs in to Garmin with saved tokens and lists the weigh-ins already there.
4. Uploads only readings that Garmin doesn't have yet (matched by time, within
   2 minutes). Readings with body fat go up as a FIT body-composition file;
   plain weights use Garmin's weigh-in endpoint. Both keep the local time and
   time zone of the original measurement.
5. If Garmin's listing comes back in a shape the script doesn't recognise, it
   stops without uploading, so a format change can't cause daily duplicates.
   A per-run cap (30 by default) is a second guard.

## Setup

You need Python 3.12 or later (required by `garminconnect`). On a Mac,
`brew install python@3.12` or the python.org installer both work.

### 1. Google Cloud OAuth client (one time)

1. Make sure your Google account is linked to Google Health: sign in to the
   Fitbit / Google Health mobile app with it at least once. Otherwise the API
   answers `ACCOUNT_NOT_LINKED`.
2. In the Google Cloud console, create a project and enable **Google Health API**
   (APIs & Services > Library).
3. Open **Google Auth Platform**:
   - **Branding**: fill in an app name and your email.
   - **Audience**: User type **External**. Add your own Google account under
     test users.
   - **Data Access**: Add or remove scopes, search "Google Health API", tick
     `.../auth/googlehealth.health_metrics_and_measurements.readonly`.
   - **Clients**: Create client, type **Desktop app**. Keep the client ID and
     client secret.
4. Back on **Audience**, click **Publish app** so the status is **In production**.
   This matters: while the app is in *Testing*, Google's refresh tokens expire
   after 7 days and the daily sync would break every week. In production they
   don't expire unless revoked or unused for about six months. The app stays
   unverified, which Google allows for up to 100 users; at consent you'll see a
   "Google hasn't verified this app" screen. Click Advanced and continue, since
   it's your own app.

### 2. Install and authorise

Keep the checkout outside `~/Documents`, `~/Desktop` and `~/Downloads`. macOS
blocks background jobs from reading those folders, and the scheduled run would
fail with "Operation not permitted".

```bash
mkdir -p ~/src && cd ~/src
git clone <this repo's URL> fitbit-garmin-sync && cd fitbit-garmin-sync
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python -m weightsync auth-google   # prompts for client ID/secret, opens the browser
python -m weightsync auth-garmin   # prompts for email/password and MFA code if enabled
```

On a machine without a browser, use `python -m weightsync auth-google --manual`
and paste the redirect URL.

Put the OAuth client in a settings file that the scheduled job reads:

```bash
mkdir -p ~/.config/weightsync
cat > ~/.config/weightsync/env <<'EOF'
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
SYNC_STATE_FILE=~/.config/weightsync/state.json
EOF
chmod 600 ~/.config/weightsync/env
```

Try a dry run (nothing is uploaded):

```bash
python -m weightsync --env-file ~/.config/weightsync/env sync --dry-run -v
```

If it lists the weigh-ins you expect, run it once for real without `--dry-run`.

### 3. Schedule it on macOS (launchd)

launchd is the Mac's built-in scheduler. Unlike cron, a job set with
`StartCalendarInterval` runs when the Mac wakes if it was asleep at the
scheduled time. If the Mac was shut down, that day is skipped, but nothing is
lost: every run looks back 7 days, so the next run picks up missed weigh-ins.

Create `~/Library/LaunchAgents/local.weightsync.plist`. launchd doesn't expand
`~`, so replace `YOU` with your macOS user name (`whoami`) in every path:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>local.weightsync</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/YOU/src/fitbit-garmin-sync/.venv/bin/python</string>
    <string>-m</string>
    <string>weightsync</string>
    <string>--env-file</string>
    <string>/Users/YOU/.config/weightsync/env</string>
    <string>sync</string>
  </array>
  <key>WorkingDirectory</key>
  <string>/Users/YOU/src/fitbit-garmin-sync</string>
  <!-- 7:15 every morning, local time -->
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>7</integer>
    <key>Minute</key>
    <integer>15</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>/Users/YOU/Library/Logs/weightsync.log</string>
  <key>StandardErrorPath</key>
  <string>/Users/YOU/Library/Logs/weightsync.log</string>
</dict>
</plist>
```

Load it, then run it once now to check:

```bash
plutil -lint ~/Library/LaunchAgents/local.weightsync.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.weightsync.plist
launchctl kickstart -k gui/$(id -u)/local.weightsync
tail -n 20 ~/Library/Logs/weightsync.log
```

It keeps running after reboots. To change the plist, unload it first and
bootstrap it again; to stop the sync:

```bash
launchctl bootout gui/$(id -u)/local.weightsync
```

A run right after wake can fail if Wi-Fi isn't back yet. That's harmless: the
next run catches up.

### Alternative: Linux (systemd user timer)

`Persistent=true` gives the same catch-up behaviour: a run missed while the
machine was off or asleep happens at the next boot or wake.

```ini
# ~/.config/systemd/user/weightsync.service
[Unit]
Description=Sync Fitbit weight to Garmin Connect
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory=%h/src/fitbit-garmin-sync
ExecStart=%h/src/fitbit-garmin-sync/.venv/bin/python -m weightsync --env-file %h/.config/weightsync/env sync
```

```ini
# ~/.config/systemd/user/weightsync.timer
[Unit]
Description=Daily Fitbit to Garmin weight sync

[Timer]
OnCalendar=*-*-* 07:15
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now weightsync.timer
systemctl --user start weightsync.service   # run once now
journalctl --user -u weightsync.service -n 20
```

## Where things are stored

Everything personal lives in your home directory, never in the repo
(`.gitignore` also excludes these names in case one ends up there):

| File | What it holds | Written by |
| --- | --- | --- |
| `~/.config/weightsync/env` | OAuth client ID and secret, other settings | you (mode 600) |
| `~/.config/weightsync/google_refresh_token` | Google refresh token | `auth-google`; updated automatically if Google issues a new one |
| `~/.garminconnect/garmin_tokens.json` | Garmin session tokens | `auth-garmin`; `garminconnect` refreshes it on each run |
| `~/.config/weightsync/state.json` | Readings already uploaded | each sync, when `SYNC_STATE_FILE` is set |
| `~/Library/Logs/weightsync.log` | Run log (macOS) | launchd |

The token files are created with mode 600. The state file means a weigh-in you
delete in Garmin on purpose won't come back.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | required | OAuth client from step 1 |
| `GOOGLE_REFRESH_TOKEN` | from `GOOGLE_REFRESH_TOKEN_FILE` | Overrides the token file. A new token from Google can't be saved back to it, so prefer the file |
| `GOOGLE_REFRESH_TOKEN_FILE` | `~/.config/weightsync/google_refresh_token` | Used when the variable above is unset |
| `GARMINTOKENS` | `~/.garminconnect` if it exists | Token directory, or the token JSON itself (then refreshed tokens can't be saved) |
| `GARMIN_EMAIL`, `GARMIN_PASSWORD` | unset | Fallback login. Not recommended: an unattended run can't answer MFA, and Garmin blocks repeated logins |
| `SYNC_LOOKBACK_DAYS` | `7` | How far back each run looks |
| `SYNC_MAX_UPLOADS` | `30` | Refuse to upload more than this in one run |
| `SYNC_SOURCE_PLATFORMS` | all | Comma list such as `FITBIT` to ignore other sources |
| `SYNC_STATE_FILE` | unset | Local record of uploaded readings |
| `SYNC_DRY_RUN` | `false` | Same as `--dry-run` |

Any of these can go in `~/.config/weightsync/env`. Backfill older history once
with, for example,
`python -m weightsync --env-file ~/.config/weightsync/env sync --since 2026-01-01 --max-uploads 500`.

## Development

```bash
pip install -r requirements-dev.txt
pytest          # offline tests with fake Google and Garmin clients
ruff check . && ruff format --check .
```

## Troubleshooting

- **`invalid_grant` from Google**: the refresh token expired or was revoked.
  If it happens weekly, the OAuth app is still in Testing (see step 1.4). Run
  `auth-google` again.
- **`ACCOUNT_NOT_LINKED`**: sign in to the Fitbit / Google Health app with the
  same Google account once.
- **Garmin login failed / 429**: Garmin is rate-limiting or blocking the
  login. Wait, then run `auth-garmin` again. Don't schedule the sync more than
  a few times a day.
- **"Operation not permitted" in the launchd log**: the checkout is inside a
  folder macOS protects (Documents, Desktop, Downloads). Move it, for example
  to `~/src`, and update the paths in the plist.
- **Nothing in the log at all**: check `launchctl print gui/$(id -u)/local.weightsync`
  for the last exit status, and that every path in the plist is absolute.
- **"unknown weigh-in response keys"**: Garmin changed its API. Nothing was
  uploaded. Update `garminconnect` (`pip install -U garminconnect`) and check
  this project's parser in `weightsync/garmin.py`.
