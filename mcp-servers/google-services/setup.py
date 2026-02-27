#!/usr/bin/env python3
"""
One-time OAuth 2.0 setup for Google Services MCP server.

Run this script once to authorize access to Google Calendar, Gmail,
Google Docs, Google Sheets, and Google Drive:
    ~/.claude/google-services/.venv/bin/python ~/.claude/google-services/setup.py

After successful authorization, token.json is written to:
    ~/.claude/google-services/credentials/token.json
"""

import json
import os
import stat
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Path constants - all paths derived from this file's location
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent.resolve()
CREDENTIALS_DIR = BASE_DIR / "credentials"
CLIENT_SECRET_PATH = CREDENTIALS_DIR / "client_secret.json"
TOKEN_PATH = CREDENTIALS_DIR / "token.json"

# Full calendar read+write, Gmail read+send, Docs, Sheets, Drive metadata
SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/gmail.readonly",       # read + search
    "https://www.googleapis.com/auth/gmail.send",           # send only, no delete
    "https://www.googleapis.com/auth/documents",            # Docs read/write
    "https://www.googleapis.com/auth/spreadsheets",         # Sheets read/write
    "https://www.googleapis.com/auth/drive.file",  # search/list + rename files created by app
]


def set_secure_permissions(path: Path) -> None:
    """Set file permissions to owner read/write only (600)."""
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def main() -> None:
    # Validate prerequisites
    if not CLIENT_SECRET_PATH.exists():
        print(f"ERROR: client_secret.json not found at:\n  {CLIENT_SECRET_PATH}")
        print()
        print("Steps to fix:")
        print("  1. Go to https://console.cloud.google.com/")
        print("  2. APIs & Services > Credentials > + Create Credentials > OAuth client ID")
        print("  3. Application type: Desktop app")
        print("  4. Download JSON and save it to the path shown above")
        print(f"  5. Run: chmod 600 {CLIENT_SECRET_PATH}")
        sys.exit(1)

    # Late import so missing packages give a clear error
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("ERROR: Required packages not installed.")
        print("Run the bootstrap commands to set up the virtual environment first.")
        sys.exit(1)

    print("Starting Google Services OAuth authorization...")
    print()
    print("A browser window will open. Sign in and grant access to Google services.")
    print()

    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_PATH), SCOPES)

    # run_local_server opens the default browser and handles the redirect
    # port=0 lets the OS pick a free port automatically
    #
    # google-auth-oauthlib raises ScopeChanged if Google returns scopes in a
    # different order or format than requested. The token is valid — the
    # credentials are already set on the flow object, so we retrieve them there.
    try:
        creds = flow.run_local_server(port=0, prompt="consent")
    except Exception as e:
        if "Scope has changed" in str(e) and flow.credentials is not None:
            creds = flow.credentials
        else:
            raise

    # Serialize the credentials to JSON
    token_data = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes) if creds.scopes else SCOPES,
    }

    # Write with secure permissions - create with restricted mode from the start
    # Use os.open to set mode atomically on creation
    fd = os.open(str(TOKEN_PATH), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(token_data, f, indent=2)

    # Belt-and-suspenders: ensure permissions are correct even if umask interfered
    set_secure_permissions(TOKEN_PATH)

    print()
    print(f"Authorization successful! Token saved to:")
    print(f"  {TOKEN_PATH}")
    print()
    print("You can now use /google-calendar, /gmail, /google-docs, and /google-sheets")
    print("commands in Claude Code. Restart Claude Code first to load the MCP server.")


if __name__ == "__main__":
    main()
