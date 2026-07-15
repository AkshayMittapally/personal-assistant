#!/usr/bin/env python3
from google_auth_oauthlib.flow import InstalledAppFlow
from pathlib import Path
import webbrowser
import threading

SCOPES = ["https://www.googleapis.com/auth/calendar"]
BASE   = Path(__file__).parent

flow = InstalledAppFlow.from_client_secrets_file(BASE / "credentials.json", SCOPES)

auth_url, _ = flow.authorization_url(
    prompt="consent",
    access_type="offline",
    redirect_uri="http://localhost:8080/"
)

print("\nOpen this URL in your browser:")
print("=" * 60)
print(auth_url)
print("=" * 60)

threading.Timer(1, lambda: webbrowser.open(auth_url)).start()

creds = flow.run_local_server(port=8080, open_browser=False)

with open(BASE / "token.json", "w") as f:
    f.write(creds.to_json())

print("✅ token.json saved.")
