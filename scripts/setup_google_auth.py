#!/usr/bin/env python3
"""Google Workspace (Calendar & Gmail) Authentication Setup Utility.

Run this script to authorize Argus with your personal or school Google account:
    python scripts/setup_google_auth.py
"""

import json
import logging
import os
import sys
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from config import config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("GoogleAuthSetup")

SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.modify",
]


import argparse

def setup_auth():
    parser = argparse.ArgumentParser(description="Argus Google Workspace OAuth Setup Utility")
    parser.add_argument(
        "--academic",
        action="store_true",
        help="Authorize secondary academic account (e.g. Columbia LionMail @columbia.edu)",
    )
    args = parser.parse_args()

    account_type = "Academic (Columbia LionMail)" if args.academic else "Primary (Personal/Default)"
    token_file = (config.DATA_DIR / "academic_token.json") if args.academic else config.GOOGLE_TOKEN_FILE

    print("\n" + "=" * 70)
    print(f"🔐 ARGUS: GOOGLE WORKSPACE OAUTH SETUP [{account_type.upper()}]")
    print("=" * 70)

    cred_file = config.GOOGLE_CREDENTIALS_FILE

    if not cred_file.exists():
        print(f"\n⚠️  Missing credentials file at: {cred_file}")
        print("\nTo obtain your Google Cloud OAuth Client ID:")
        print("1. Go to Google Cloud Console: https://console.cloud.google.com/apis/credentials")
        print("2. Create a Project (e.g. 'Argus-AI-Control-Center').")
        print("3. Enable 'Google Calendar API' and 'Gmail API' under APIs & Services > Library.")
        print("4. Go to 'Credentials' > 'Create Credentials' > 'OAuth client ID'.")
        print("   - Application type: 'Desktop app'")
        print("   - Name: 'Argus Desktop'")
        print(f"5. Download the JSON file and save it as: {cred_file}")
        print("\nOnce saved, run this script again!\n")
        return

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        print(f"\nFound credentials file: {cred_file}")
        print(f"Authorizing account: {account_type}")
        print("Opening browser for Google Authorization...")
        print("-" * 70)
        print("⏳ Local server listening for OAuth callback...")
        print("⚠️  Sign in with your " + ("Columbia University (@columbia.edu) email!" if args.academic else "primary Google account!"))
        print("-" * 70 + "\n")

        flow = InstalledAppFlow.from_client_secrets_file(str(cred_file), SCOPES)
        creds = flow.run_local_server(
            port=0,
            success_message="✅ Authorization successful! You can safely close this browser tab and return to your terminal.",
            open_browser=True,
        )

        token_data = {
            "token": creds.token,
            "access_token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": creds.scopes,
            "account_type": "academic" if args.academic else "primary",
        }
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
        print(f"\n✅ Authorization successful! Tokens saved to: {token_file}")
        print(f"Argus now has 24/7 background access to monitor your {account_type} Calendar and Gmail.\n")

    except ImportError:
        print("\n⚠️  'google-auth-oauthlib' is required for the interactive browser flow.")
        print("Install it with: pip install google-auth-oauthlib google-api-python-client")
        print("Or set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and GOOGLE_REFRESH_TOKEN in .env directly.\n")


if __name__ == "__main__":
    setup_auth()
