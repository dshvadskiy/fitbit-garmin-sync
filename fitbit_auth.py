#!/usr/bin/env python3
"""Fitbit OAuth2 Authentication Helper

This script helps you authenticate with Fitbit API and obtain access tokens.
Run this once to set up authentication, then the main sync script will use
the saved tokens automatically.
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

dotenv_path = Path(__file__).resolve().with_name(".env")
load_dotenv(dotenv_path=dotenv_path)

try:
    from fitbit_client import FitbitClient, FitbitAuthError
except ImportError:
    print("Error: fitbit_client.py not found in the same directory")
    sys.exit(1)


def authenticate_fitbit():
    """Guide user through Fitbit OAuth2 authentication"""

    # Get credentials from environment
    client_id = os.getenv("FITBIT_CLIENT_ID")
    client_secret = os.getenv("FITBIT_CLIENT_SECRET")
    redirect_uri = os.getenv("FITBIT_REDIRECT_URI", "http://localhost:8080/callback")

    if not client_id or client_id == "your_fitbit_client_id":
        print("Error: FITBIT_CLIENT_ID not set in .env file")
        print("\nTo get your credentials:")
        print("1. Go to https://dev.fitbit.com/apps")
        print("2. Register a new app")
        print("3. Copy Client ID and Client Secret to your .env file")
        return False

    if not client_secret or client_secret == "your_fitbit_client_secret":
        print("Error: FITBIT_CLIENT_SECRET not set in .env file")
        return False

    # Create client
    client = FitbitClient(client_id, client_secret, redirect_uri)

    # Check if already authenticated
    if client.is_authenticated():
        print("Already authenticated with Fitbit!")
        print("Tokens are stored and will be used automatically.")
        return True

    # Generate authorization URL
    auth_url = client.get_authorization_url()

    print("\n" + "=" * 60)
    print("Fitbit OAuth2 Authentication")
    print("=" * 60)
    print("\n1. Visit this URL in your browser:")
    print(f"\n   {auth_url}\n")
    print("2. Log in to Fitbit and authorize the application")
    print("3. You will be redirected to a URL like:")
    print("   http://localhost:8080/callback?code=XXXXXX")
    print("4. Copy the 'code' value from the URL")
    print()

    # Get authorization code from user
    auth_code = input("Enter the authorization code: ").strip()

    if not auth_code:
        print("Error: No authorization code provided")
        return False

    # Exchange code for token
    print("\nExchanging code for access token...")

    try:
        token_data = client.exchange_code_for_token(auth_code)
        print("Authentication successful!")
        print(
            f"Access token obtained (expires in {token_data.get('expires_in', 'unknown')} seconds)"
        )
        print("\nTokens saved to ~/.fitbit-tokens.json")
        print("You can now run the sync script.")
        return True

    except FitbitAuthError as e:
        print(f"Authentication failed: {e}")
        return False
    except Exception as e:
        print(f"Unexpected error: {e}")
        return False


if __name__ == "__main__":
    print("=" * 60)
    print("Fitbit Authentication Setup")
    print("=" * 60)

    success = authenticate_fitbit()

    print("\n" + "=" * 60)
    if success:
        print("Authentication complete!")
    else:
        print("Authentication failed. Please try again.")
    print("=" * 60)

    sys.exit(0 if success else 1)
