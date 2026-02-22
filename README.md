# Fitbit to Garmin Connect Weight Sync

Automatically sync weight and body composition data from Fitbit API to Garmin Connect.

## Features

- ✅ Automatic weight data sync from Fitbit API
- ✅ Supports body composition metrics (body fat %, BMI, etc.)
- ✅ Creates and uploads FIT files to Garmin Connect
- ✅ Scheduled automatic syncing
- ✅ Configurable sync intervals
- ✅ Comprehensive logging
- ✅ OAuth2 authentication with token persistence

## Prerequisites

- Python 3.12 or higher
- Fitbit account with weight data
- Fitbit Developer account (https://dev.fitbit.com)
- Garmin Connect account

## Installation

### 1. Clone or Download This Project

```bash
cd fitbit-garmin-sync
```

### 2. Install Dependencies (uv)

```bash
uv sync
```

### 3. Configure Credentials

Copy the example environment file:

```bash
cp .env.example .env
```

Edit `.env` with your credentials:

```env
# Fitbit API Credentials (get from https://dev.fitbit.com/apps)
FITBIT_CLIENT_ID=your_fitbit_client_id
FITBIT_CLIENT_SECRET=your_fitbit_client_secret
FITBIT_REDIRECT_URI=http://localhost:8080/callback

# Garmin Connect Credentials
GARMIN_EMAIL=your_garmin_email@example.com
GARMIN_PASSWORD=your_garmin_password

# Sync Settings
SYNC_INTERVAL_HOURS=1
LOG_LEVEL=INFO
```

## Usage

### One-Time Sync

Run a single sync operation:

```bash
uv run python sync.py
```

This will:
1. Authenticate with Fitbit API (first run only)
2. Retrieve the latest weight measurement from Fitbit
3. Upload it to Garmin Connect as a FIT file

### Scheduled Sync

Run continuous syncing at specified intervals:

```bash
uv run python scheduler.py
```

This will sync automatically every hour (or whatever interval you set in `.env`).

Press `Ctrl+C` to stop the scheduler.

## Android Deployment Options

### Option 1: Termux (Recommended for Background Service)

1. Install [Termux](https://f-droid.org/en/packages/com.termux/) from F-Droid
2. In Termux, run:
   ```bash
   pkg install python git
    git clone <your-repo-url>
    cd fitbit-garmin-sync
   uv sync
   ```
3. Create your `.env` file in Termux
4. Run the scheduler:
   ```bash
   uv run python scheduler.py
   ```
5. Keep Termux running in background with Termux:Boot or run manually

### Option 2: Tasker + Termux

1. Install Termux and Tasker
2. Create a Tasker profile to run the sync script at intervals
3. Example Tasker action:
   ```
   Action: Run Shell
    Command: uv run python /path/to/fitbit-garmin-sync/sync.py
   ```

### Option 3: Python Service on VPS/Cloud

Deploy this to a cloud server (AWS, Digital Ocean, etc.) and run it 24/7:

```bash
# Using screen or tmux
screen -S fitbit-sync
uv run python scheduler.py
# Detach with Ctrl+A, D

# Or using systemd (create a service file)
```

## Troubleshooting

### Fitbit Authentication Issues

- Verify your Fitbit Client ID and Client Secret are correct
- Ensure your Fitbit app is registered at https://dev.fitbit.com/apps
- Check that the redirect URI matches exactly (including http vs https)
- Try re-authenticating: `uv run python fitbit_auth.py`

### Fitbit API Issues

- Verify you have weight data in your Fitbit account
- Check Fitbit API status at https://status.fitbit.com
- Ensure your access token hasn't expired (will auto-refresh)

### Garmin Connection Issues

- Verify your Garmin Connect credentials
- Check if Garmin Connect is accessible (not down for maintenance)
- Try logging into Garmin Connect website manually first
- If using MFA, enter the code when prompted

### No Weight Data Found

- Ensure you have weight measurements in Fitbit
- Check the date range you're querying
- Verify Fitbit API permissions include 'weight' scope

## Supported Metrics

- Weight (kg or lbs)
- Body Fat %
- BMI

*Note: Available metrics depend on your Fitbit data source (scale, manual entry, etc.)*

## Security Notes

⚠️ **Important**: Your `.env` file contains sensitive credentials. 

- Never commit `.env` to version control
- Keep file permissions restrictive: `chmod 600 .env`
- Consider using a password manager or secrets manager for production use

## How It Works

1. **Authenticate**: OAuth2 flow with Fitbit API (tokens saved for reuse)
2. **Fetch**: Retrieves weight data from Fitbit API
3. **Transform**: Converts Fitbit data into Garmin-compatible format
4. **Upload**: Creates FIT file with weight data and uploads to Garmin Connect

The `garminconnect` library handles the FIT file creation and upload automatically through its `add_body_composition()` method.

## Logging

Logs show:
- Connection status to Fitbit and Garmin
- Retrieved weight data
- Upload success/failure
- Any errors encountered

Adjust log level in `.env`:
- `DEBUG`: Verbose logging
- `INFO`: Normal logging (default)
- `WARNING`: Warnings and errors only
- `ERROR`: Errors only

## Contributing

Feel free to:
- Report issues
- Suggest features
- Submit pull requests
- Improve documentation

## License

MIT License - feel free to use and modify for personal use.

## Acknowledgments

- [Fitbit Web API](https://dev.fitbit.com/build/reference/web-api) - Fitbit API documentation
- [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) - Garmin Connect API wrapper

## Disclaimer

This project is not affiliated with Fitbit or Garmin. Use at your own risk.
