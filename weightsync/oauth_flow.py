"""One-time Google OAuth consent that produces a refresh token.

Run interactively on your own computer. Two modes:

* loopback (default): opens the browser, catches the redirect on
  http://127.0.0.1:<port>/ and exchanges the code. Works out of the box with a
  "Desktop app" OAuth client.
* manual: prints the consent URL; after approving you paste the full URL the
  browser was redirected to. Use this on a headless box, or with a "Web
  application" client whose redirect URI is e.g. https://www.google.com.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import logging
import secrets
import threading
import webbrowser
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from .google_health import AUTH_URL, DEFAULT_TIMEOUT, SCOPE, TOKEN_URL, GoogleAuthError

log = logging.getLogger(__name__)


def make_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode()


def build_auth_url(client_id: str, redirect_uri: str, state: str, code_challenge: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",  # ask for a refresh token
        "prompt": "consent",  # make Google return one even on re-consent
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def parse_redirect(url: str, expected_state: str) -> str:
    """Pull the authorization code out of the redirect URL, checking ``state``."""
    query = parse_qs(urlparse(url.strip()).query)
    if "error" in query:
        raise GoogleAuthError(f"consent was not granted: {query['error'][0]}")
    if query.get("state", [None])[0] != expected_state:
        raise GoogleAuthError("state mismatch in redirect; start the flow again")
    try:
        return query["code"][0]
    except KeyError:
        raise GoogleAuthError("no authorization code found in the redirect URL") from None


def exchange_code(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    session: requests.Session | None = None,
) -> str:
    """Exchange the authorization code; return the refresh token."""
    session = session or requests.Session()
    resp = session.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=DEFAULT_TIMEOUT,
    )
    body = resp.json() if resp.content else {}
    if resp.status_code != 200:
        raise GoogleAuthError(
            f"code exchange failed: {body.get('error')} {body.get('error_description', '')}"
        )
    if SCOPE not in body.get("scope", "").split():
        raise GoogleAuthError(
            "Consent finished without the health metrics permission. Run again and "
            "tick it on the consent screen."
        )
    refresh = body.get("refresh_token")
    if not refresh:
        raise GoogleAuthError(
            "Google returned no refresh token. Remove this app's access in your Google "
            "Account's third-party connections settings, then run again."
        )
    if body.get("refresh_token_expires_in"):
        hours = int(body["refresh_token_expires_in"]) // 3600
        log.warning(
            "This refresh token expires in about %d hours. Your OAuth app is probably "
            "still in 'Testing'; publish it to 'In production' to get a token that lasts.",
            hours,
        )
    return refresh


class _CodeCatcher(http.server.BaseHTTPRequestHandler):
    redirect_url: str | None = None

    def do_GET(self) -> None:
        type(self).redirect_url = f"http://{self.headers.get('Host')}{self.path}"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Done. You can close this tab and return to the terminal.")

    def log_message(self, *args: object) -> None:
        return


def run_loopback_flow(
    client_id: str, client_secret: str, port: int = 8765, open_browser: bool = True
) -> str:
    verifier, challenge = make_pkce_pair()
    state = secrets.token_urlsafe(16)
    redirect_uri = f"http://127.0.0.1:{port}/"
    url = build_auth_url(client_id, redirect_uri, state, challenge)

    _CodeCatcher.redirect_url = None
    server = http.server.HTTPServer(("127.0.0.1", port), _CodeCatcher)
    server.timeout = 300
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()

    print("Open this URL to grant read access to your Google Health weight data:\n")
    print(url, "\n")
    if open_browser:
        webbrowser.open(url)
    thread.join(timeout=310)
    server.server_close()
    if not _CodeCatcher.redirect_url:
        raise GoogleAuthError("timed out waiting for the browser redirect")
    code = parse_redirect(_CodeCatcher.redirect_url, state)
    return exchange_code(client_id, client_secret, code, redirect_uri, verifier)


def run_manual_flow(client_id: str, client_secret: str, redirect_uri: str) -> str:
    verifier, challenge = make_pkce_pair()
    state = secrets.token_urlsafe(16)
    url = build_auth_url(client_id, redirect_uri, state, challenge)
    print("1. Open this URL and approve access:\n")
    print(url, "\n")
    print("2. Your browser lands on the redirect URI (the page may fail to load; that's fine).")
    pasted = input("3. Paste the full URL from the address bar here: ")
    code = parse_redirect(pasted, state)
    return exchange_code(client_id, client_secret, code, redirect_uri, verifier)
