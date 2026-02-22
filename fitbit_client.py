"""Fitbit API Client for fetching weight data"""

import os
import json
import base64
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Dict, Any, List
import requests


class FitbitAuthError(Exception):
    """Raised when Fitbit authentication fails"""

    pass


class FitbitAPIError(Exception):
    """Raised when Fitbit API request fails"""

    pass


class FitbitClient:
    """Client for interacting with Fitbit API to fetch weight data"""

    AUTHORIZE_URL = "https://www.fitbit.com/oauth2/authorize"
    TOKEN_URL = "https://api.fitbit.com/oauth2/token"
    API_BASE = "https://api.fitbit.com/1/user/-"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str = "http://localhost:8080/callback",
        token_store_path: Optional[str] = None,
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri

        if token_store_path is None:
            token_store_path = os.path.expanduser("~/.fitbit-tokens.json")
        self.token_path = Path(token_store_path)

        self.access_token: Optional[str] = None
        self.refresh_token: Optional[str] = None
        self.token_expires_at: Optional[datetime] = None

    def _load_tokens(self) -> bool:
        """Load tokens from storage file"""
        if not self.token_path.exists():
            return False

        try:
            with open(self.token_path, "r") as f:
                data = json.load(f)

            self.access_token = data.get("access_token")
            self.refresh_token = data.get("refresh_token")
            expires_at = data.get("expires_at")

            if expires_at:
                self.token_expires_at = datetime.fromisoformat(expires_at)

            return bool(self.access_token and self.refresh_token)

        except (json.JSONDecodeError, KeyError, IOError):
            return False

    def _save_tokens(self):
        """Save tokens to storage file"""
        data = {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.token_expires_at.isoformat()
            if self.token_expires_at
            else None,
        }

        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.token_path, "w") as f:
            json.dump(data, f, indent=2)

    def get_authorization_url(self) -> str:
        """Generate the OAuth2 authorization URL"""
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "scope": "weight",
            "redirect_uri": self.redirect_uri,
        }

        query = urllib.parse.urlencode(params)
        return f"{self.AUTHORIZE_URL}?{query}"

    def exchange_code_for_token(self, auth_code: str) -> Dict[str, Any]:
        """Exchange authorization code for access token"""
        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()

        headers = {
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/x-www-form-urlencoded",
        }

        data = {
            "code": auth_code,
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
        }

        response = requests.post(self.TOKEN_URL, headers=headers, data=data)

        if response.status_code != 200:
            raise FitbitAuthError(f"Token exchange failed: {response.text}")

        token_data = response.json()

        self.access_token = token_data["access_token"]
        self.refresh_token = token_data["refresh_token"]
        expires_in = token_data.get("expires_in", 3600)
        self.token_expires_at = datetime.now() + timedelta(seconds=expires_in)

        self._save_tokens()

        return token_data

    def _refresh_access_token(self) -> bool:
        """Refresh the access token using refresh token"""
        if not self.refresh_token:
            return False

        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()

        headers = {
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/x-www-form-urlencoded",
        }

        data = {"grant_type": "refresh_token", "refresh_token": self.refresh_token}

        response = requests.post(self.TOKEN_URL, headers=headers, data=data)

        if response.status_code != 200:
            return False

        token_data = response.json()

        self.access_token = token_data["access_token"]
        if "refresh_token" in token_data:
            self.refresh_token = token_data["refresh_token"]
        expires_in = token_data.get("expires_in", 3600)
        self.token_expires_at = datetime.now() + timedelta(seconds=expires_in)

        self._save_tokens()

        return True

    def _ensure_valid_token(self) -> bool:
        """Ensure we have a valid access token"""
        if not self.access_token:
            if not self._load_tokens():
                return False

        if self.token_expires_at:
            if datetime.now() >= self.token_expires_at - timedelta(minutes=5):
                return self._refresh_access_token()

        return True

    def is_authenticated(self) -> bool:
        """Check if client is authenticated"""
        return self._ensure_valid_token()

    def _make_request(self, endpoint: str) -> Dict[str, Any]:
        """Make authenticated API request"""
        if not self._ensure_valid_token():
            raise FitbitAuthError("Not authenticated. Please authenticate first.")

        url = f"{self.API_BASE}/{endpoint}"
        headers = {"Authorization": f"Bearer {self.access_token}"}

        response = requests.get(url, headers=headers)

        if response.status_code == 401:
            if self._refresh_access_token():
                headers["Authorization"] = f"Bearer {self.access_token}"
                response = requests.get(url, headers=headers)

        if response.status_code != 200:
            raise FitbitAPIError(
                f"API request failed: {response.status_code} - {response.text}"
            )

        return response.json()

    def get_weight_log(self, date: str) -> List[Dict[str, Any]]:
        """Get weight logs for a specific date (YYYY-MM-DD format)"""
        endpoint = f"body/log/weight/date/{date}.json"
        response = self._make_request(endpoint)
        return response.get("weight", [])

    def get_weight_logs_range(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Get weight logs for a date range"""
        endpoint = f"body/log/weight/date/{start_date}/{end_date}.json"
        response = self._make_request(endpoint)
        return response.get("weight", [])
