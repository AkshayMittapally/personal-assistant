#!/usr/bin/env python3
"""
One-time Google OAuth re-authorization script.
Run this to add Google Docs access to the existing Calendar token.

Usage:
    python3 ~/email_assistant/reauth.py

This opens a browser window. Sign in, grant both Calendar and Docs permissions,
then the script saves a new token.json and exits.
"""

from google_auth_oauthlib.flow import InstalledAppFlow
from pathlib import Path

SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/documents",
]

BASE  = Path(__file__).parent
CREDS = BASE / "credentials.json"
TOKEN = BASE / "token.json"

if not CREDS.exists():
    print(f"❌ credentials.json not found at {CREDS}")
    print("   Download it from Google Cloud Console → APIs & Services → Credentials")
    raise SystemExit(1)

if TOKEN.exists():
    TOKEN.unlink()
    print("🗑  Removed old token.json")

flow  = InstalledAppFlow.from_client_secrets_file(str(CREDS), SCOPES)
creds = flow.run_local_server(port=0)
TOKEN.write_text(creds.to_json())

print(f"\n✅ Re-authorization complete!")
print(f"   token.json now has Calendar + Docs access.")
print(f"   Saved to: {TOKEN}")
