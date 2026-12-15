"""Get a LinkedIn access token and your person URN for posting.

Run this on your own computer. It opens your browser and listens on localhost:

    python linkedin_auth.py

Before you run it:
  1. In your LinkedIn app (linkedin.com/developers/apps), open the Products tab
     and add "Share on LinkedIn" and "Sign In with LinkedIn using OpenID Connect".
  2. In the Auth tab, add this under Authorized redirect URLs:
         http://localhost:8000/callback
     (or set LINKEDIN_REDIRECT_URI to whatever you registered, exactly).
  3. Put the app's Client ID and Client Secret in your local .env file:
         LINKEDIN_CLIENT_ID=...
         LINKEDIN_CLIENT_SECRET=...
     These two are only for this script. Never commit them, and they do not
     need to be GitHub secrets.

It prints LINKEDIN_ACCESS_TOKEN and LINKEDIN_PERSON_URN, ready to paste into
.env and your GitHub secrets. Tokens last about 60 days, so run it again when
LinkedIn posting starts failing with a 401 error.
"""
import os
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from dotenv import load_dotenv

AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"

# Ask for every scope in one go: LinkedIn invalidates older tokens when a new
# token is issued for a different set of scopes.
SCOPES = "openid profile w_member_social"
DEFAULT_REDIRECT = "http://localhost:8000/callback"
WAIT_SECONDS = 300


def build_auth_url(client_id: str, redirect_uri: str, state: str) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": SCOPES,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def wait_for_callback(redirect_uri: str, timeout: int = WAIT_SECONDS) -> dict | None:
    """Listen on the redirect address until LinkedIn sends the browser back.

    Returns the query parameters (code, state, or error) as a dict, or None if
    nothing arrived before the timeout.
    """
    parsed = urlparse(redirect_uri)
    callback_path = parsed.path or "/"
    port = parsed.port or 80
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            if url.path != callback_path:
                # Browsers also ask for /favicon.ico and the like. Ignore those.
                self.send_response(404)
                self.end_headers()
                return
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            result.update(query)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<html><body style='font-family:sans-serif;padding:2rem'>"
                b"<h2>Done. You can close this tab.</h2>"
                b"<p>Go back to your terminal.</p></body></html>"
            )

        def log_message(self, *args):
            pass  # keep the terminal clean

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = 1
    deadline = time.time() + timeout
    try:
        while not result and time.time() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    return result or None


def exchange_code(code: str, client_id: str, client_secret: str, redirect_uri: str) -> dict:
    resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=30,
    )
    if not resp.ok:
        sys.exit(f"Token request failed ({resp.status_code}): {resp.text[:400]}")
    return resp.json()


def fetch_person_urn(access_token: str) -> str:
    resp = requests.get(
        USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=30,
    )
    if not resp.ok:
        sys.exit(
            f"Could not read your profile ({resp.status_code}): {resp.text[:400]}\n"
            "Check that 'Sign In with LinkedIn using OpenID Connect' is added to your app."
        )
    return f"urn:li:person:{resp.json()['sub']}"


def main() -> None:
    load_dotenv()
    client_id = os.getenv("LINKEDIN_CLIENT_ID", "").strip()
    client_secret = os.getenv("LINKEDIN_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("LINKEDIN_REDIRECT_URI", "").strip() or DEFAULT_REDIRECT
    if not client_id or not client_secret:
        sys.exit("Set LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in your .env file first.")

    state = secrets.token_urlsafe(16)
    url = build_auth_url(client_id, redirect_uri, state)

    print("Opening LinkedIn in your browser. If nothing opens, paste this link into it:\n")
    print(url + "\n")
    webbrowser.open(url)
    print(f"Waiting up to {WAIT_SECONDS // 60} minutes for you to approve...")

    params = wait_for_callback(redirect_uri)
    if not params:
        sys.exit("Timed out waiting for LinkedIn. Run the script again.")
    if "error" in params:
        sys.exit(f"LinkedIn said: {params.get('error')}: {params.get('error_description', '')}")
    if params.get("state") != state:
        sys.exit("The state value did not match, so this response was rejected. Run the script again.")
    if "code" not in params:
        sys.exit("LinkedIn did not send back a code. Run the script again.")

    token = exchange_code(params["code"], client_id, client_secret, redirect_uri)
    access_token = token["access_token"]
    person_urn = fetch_person_urn(access_token)
    days = int(token.get("expires_in", 0)) // 86400

    print("\nCopy these into your .env and your GitHub secrets:\n")
    print(f"LINKEDIN_ACCESS_TOKEN={access_token}")
    print(f"LINKEDIN_PERSON_URN={person_urn}")
    print(f"\nThe token is valid for about {days} days.")
    print("LINKEDIN_API_VERSION can stay empty: the pipeline has a default.")


if __name__ == "__main__":
    main()
