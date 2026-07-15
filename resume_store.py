#!/usr/bin/env python3
"""
Resume store — reads and writes Akshay's master resume from Google Docs.
Doc ID comes from RESUME_DOC_ID in ~/.env
"""

from pathlib import Path
from dotenv import dotenv_values
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
import anthropic

config        = dotenv_values(Path.home() / ".env")
RESUME_DOC_ID = config.get("RESUME_DOC_ID", "1Xh_A4jh6SzdpeVDpfpX2q3WrDkEGOFtd")
ANTHROPIC_KEY = config.get("ANTHROPIC_API_KEY")

BASE   = Path(__file__).parent
TOKEN  = BASE / "token.json"
SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/documents",
]


def _get_creds():
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN.write_text(creds.to_json())
    return creds


def get_resume() -> str:
    """Fetch resume plain text from Google Docs. Falls back to hardcoded copy if unavailable."""
    try:
        creds   = _get_creds()
        service = build("docs", "v1", credentials=creds)
        doc     = service.documents().get(documentId=RESUME_DOC_ID).execute()

        text = ""
        for elem in doc.get("body", {}).get("content", []):
            for pe in elem.get("paragraph", {}).get("elements", []):
                text += pe.get("textRun", {}).get("content", "")
        result = text.strip()
        if result:
            return result
        raise ValueError("Empty document returned")
    except Exception as e:
        print(f"[resume_store] Google Docs unavailable ({e}), using fallback")
        from resume_tailor import RESUME
        return RESUME.strip()


def update_resume(instruction: str) -> str:
    """
    Apply a natural-language instruction to the resume, save back to Google Docs.
    Example: "add AWS Solutions Architect certification under Education"
    """
    current = get_resume()

    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    resp   = client.messages.create(
        model="claude-sonnet-5",
        max_tokens=2000,
        messages=[{"role": "user", "content": (
            f"Update this resume based on the instruction below. "
            f"Keep the same format, structure, and all real experience — do NOT invent anything.\n\n"
            f"INSTRUCTION: {instruction}\n\n"
            f"CURRENT RESUME:\n{current}\n\n"
            f"Return ONLY the complete updated resume text, no commentary."
        )}]
    )
    updated = resp.content[0].text.strip()

    # Write back to Google Docs: delete all content then insert updated text
    creds   = _get_creds()
    service = build("docs", "v1", credentials=creds)

    doc       = service.documents().get(documentId=RESUME_DOC_ID).execute()
    end_index = doc["body"]["content"][-1]["endIndex"] - 1  # -1 to keep required trailing newline

    reqs = []
    if end_index > 1:
        reqs.append({"deleteContentRange": {"range": {"startIndex": 1, "endIndex": end_index}}})
    reqs.append({"insertText": {"location": {"index": 1}, "text": updated}})

    service.documents().batchUpdate(
        documentId=RESUME_DOC_ID,
        body={"requests": reqs}
    ).execute()

    return f"✅ Resume updated in Google Docs!\n\nChange applied: _{instruction}_"
