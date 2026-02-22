# Project Structure

```
fitbit-garmin-sync/
├── sync.py              # Main sync script (run once)
├── scheduler.py         # Continuous sync scheduler
├── fitbit_client.py     # Fitbit API client
├── fitbit_auth.py       # Fitbit OAuth2 authentication helper
├── test_setup.py        # Setup validation script
├── requirements.txt     # Python dependencies
├── .env.example        # Template for credentials
├── .env                # Your actual credentials (create this!)
├── .gitignore          # Git ignore rules
└── README.md           # Full documentation
```

## Quick Start

1. **Install dependencies**:
   ```bash
   uv sync
   ```

2. **Configure credentials**:
   ```bash
   cp .env.example .env
   # Edit .env with your actual credentials
   ```

3. **Authenticate with Fitbit**:
   ```bash
   uv run python fitbit_auth.py
   ```

4. **Run sync**:
   ```bash
   # One-time sync
   uv run python sync.py
   
   # Continuous sync
   uv run python scheduler.py
   ```

## Key Files

### sync.py
The main synchronization script. Contains:
- `FitbitGarminSync` class with all sync logic
- Methods to connect to Fitbit and Garmin
- Weight data retrieval and upload
- Comprehensive error handling and logging

### fitbit_client.py
Fitbit API client for fetching weight data:
- OAuth2 authentication with token persistence
- Automatic token refresh
- Weight log retrieval (single day and date ranges)

### fitbit_auth.py
Interactive authentication helper:
- Generates OAuth2 authorization URL
- Exchanges authorization code for tokens
- Saves tokens for automatic reuse

### scheduler.py
Runs the sync script on a schedule:
- Configurable interval (default: 1 hour)
- Runs continuously until stopped
- Logs each sync operation

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| FITBIT_CLIENT_ID | Your Fitbit app Client ID | Yes |
| FITBIT_CLIENT_SECRET | Your Fitbit app Client Secret | Yes |
| FITBIT_REDIRECT_URI | OAuth redirect URI (default: http://localhost:8080/callback) | No |
| GARMIN_EMAIL | Your Garmin Connect email | Yes |
| GARMIN_PASSWORD | Your Garmin Connect password | Yes |
| SYNC_INTERVAL_HOURS | Hours between syncs (default: 1) | No |
| LOG_LEVEL | Logging level (DEBUG/INFO/WARNING/ERROR) | No |

## Architecture

```
Fitbit Scale/API → Fitbit API → sync.py → Garmin Connect API → Garmin Watch
                        ↓                           ↓
                 fitbit_client.py              garminconnect
                                                 (creates FIT file)
```

The sync process:
1. Authenticates with Fitbit (using saved tokens or interactive auth)
2. Fetches latest weight measurement from Fitbit API
3. Authenticates with Garmin Connect
4. Creates FIT file with body composition data
5. Uploads FIT file to Garmin Connect
6. Your watch syncs with Garmin Connect

## Dependencies

- **requests**: HTTP library for API calls
- **garminconnect**: Interface with Garmin Connect (includes FIT file creation)
- **python-dotenv**: Load credentials from .env file

## Next Steps

See README.md for:
- Detailed usage instructions
- Android deployment options
- Troubleshooting guide
- Security best practices
