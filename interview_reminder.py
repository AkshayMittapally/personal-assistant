#!/usr/bin/env python3
"""
Calendar-triggered interview prep.
Runs every 30 minutes — detects upcoming interview events and auto-sends prep questions.
"""

import json
import sqlite3
import anthropic
from datetime import datetime, timezone, timedelta
from pathlib import Path
from dotenv import dotenv_values
from zoneinfo import ZoneInfo

config        = dotenv_values(Path.home() / ".env")
ANTHROPIC_KEY = config.get("ANTHROPIC_API_KEY")
LOCAL_TZ      = ZoneInfo("America/Los_Angeles")
DB_PATH       = Path(__file__).parent / "applied_jobs.db"
SENT_FILE     = Path(__file__).parent / "interview_prep_sent.json"

INTERVIEW_KEYWORDS = [
    "interview", "phone screen", "technical screen", "screening call",
    "recruiter call", "hiring manager", "onsite", "virtual interview",
    "video interview", "zoom interview", "teams call", "google meet",
    "take-home", "coding challenge", "technical assessment",
]


# ── Sent-tracker ──────────────────────────────────────────────────────────────

def load_sent() -> set:
    if SENT_FILE.exists():
        return set(json.loads(SENT_FILE.read_text()))
    return set()


def mark_sent(event_id: str):
    sent = load_sent()
    sent.add(event_id)
    # Keep only last 200 entries
    SENT_FILE.write_text(json.dumps(list(sent)[-200:]))


# ── Calendar ──────────────────────────────────────────────────────────────────

def fetch_imminent_events(minutes_ahead: int = 90) -> list:
    """Return calendar events starting within the next `minutes_ahead` minutes."""
    try:
        from calendar_bot import get_calendar_service
        service = get_calendar_service()
        now   = datetime.now(timezone.utc)
        until = now + timedelta(minutes=minutes_ahead)
        result = service.events().list(
            calendarId="primary",
            timeMin=now.isoformat(),
            timeMax=until.isoformat(),
            singleEvents=True,
            orderBy="startTime",
        ).execute()
        return result.get("items", [])
    except Exception as e:
        print(f"Calendar fetch error: {e}")
        return []


def is_interview_event(title: str) -> bool:
    return any(kw in title.lower() for kw in INTERVIEW_KEYWORDS)


def minutes_until(event) -> int:
    start_str = event["start"].get("dateTime", event["start"].get("date", ""))
    try:
        dt = datetime.fromisoformat(start_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = dt - datetime.now(timezone.utc)
        return max(0, int(delta.total_seconds() / 60))
    except Exception:
        return 999


# ── Company extraction ────────────────────────────────────────────────────────

def extract_company(title: str, description: str) -> str:
    """Ask Claude to pull the company name out of the calendar event text."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    prompt = f"""Extract the company name from this calendar event. Return ONLY the company name, nothing else. If unclear, return 'Unknown'.

Event title: {title}
Description: {(description or '')[:300]}"""
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=20,
            messages=[{"role": "user", "content": prompt}]
        )
        return resp.content[0].text.strip()
    except Exception:
        # Fallback: naive parse ("Interview with Google" → "Google")
        for sep in [" with ", " at ", " @ ", " - ", " — ", ":"]:
            if sep in title:
                return title.split(sep, 1)[-1].strip()
        return "Unknown"


# ── Job lookup ────────────────────────────────────────────────────────────────

def find_job_for_company(company: str) -> dict | None:
    """Find the most recent applied/interview-stage job matching this company."""
    if not DB_PATH.exists() or company.lower() in ("unknown", ""):
        return None
    try:
        conn = sqlite3.connect(DB_PATH)
        # Fuzzy match — company name may differ slightly
        rows = conn.execute("""
            SELECT id, title, company, tailored_resume, url
            FROM jobs
            WHERE (stage IN ('applied', 'interview', 'phone_screen'))
              AND lower(company) LIKE ?
            ORDER BY applied_at DESC
            LIMIT 1
        """, (f"%{company.lower()[:20]}%",)).fetchall()
        conn.close()
        if rows:
            r = rows[0]
            return {"id": r[0], "title": r[1], "company": r[2],
                    "tailored_resume": r[3], "url": r[4]}
    except Exception as e:
        print(f"DB lookup error: {e}")
    return None


# ── Prep sender ───────────────────────────────────────────────────────────────

def send_prep_for_event(event_title: str, company: str, job: dict | None, mins: int):
    """Generate and send interview prep to the Jobs Telegram topic."""
    from telegram_topics import send_jobs

    if job:
        # Use stored JD context
        from job_tracker import send_interview_prep
        import threading
        threading.Thread(
            target=send_interview_prep,
            args=(job["id"], job["title"], job["company"]),
            daemon=True
        ).start()
        send_jobs(
            f"⏰ *{mins} min until interview!*\n"
            f"*{event_title}*\n\n"
            f"Generating prep questions for *{job['title']}* @ *{job['company']}*... "
            f"check below shortly."
        )
    else:
        # No matching job in DB — generate generic prep from event title alone
        client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
        prompt = f"""Generate 6 likely interview questions for: "{event_title}"
Company: {company}

Candidate: Akshay Mittapally — Software Engineer, .NET/C#/Python/AWS/Kafka/Kubernetes, 3yr exp.

Format each as:
N. *Question?*
   → One-line talking point using Akshay's experience

Return ONLY the numbered list."""
        try:
            resp = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=600,
                messages=[{"role": "user", "content": prompt}]
            )
            body = resp.content[0].text.strip()
        except Exception as e:
            body = f"Could not generate questions: {e}"

        send_jobs(
            f"⏰ *{mins} min until interview!*\n"
            f"*{event_title}*\n\n"
            f"🎯 *Quick Prep — {company}*\n\n{body}"
        )


# ── Main ──────────────────────────────────────────────────────────────────────

def run():
    events = fetch_imminent_events(minutes_ahead=90)
    sent   = load_sent()
    found  = 0

    for event in events:
        event_id = event.get("id", "")
        title    = event.get("summary", "")
        desc     = event.get("description", "")

        if not is_interview_event(title):
            continue
        if event_id in sent:
            continue

        mins    = minutes_until(event)
        company = extract_company(title, desc)
        job     = find_job_for_company(company)

        print(f"Interview detected: '{title}' in {mins} min (company: {company})")
        send_prep_for_event(title, company, job, mins)
        mark_sent(event_id)
        found += 1

    if found == 0:
        print(f"[{datetime.now().strftime('%H:%M')}] No imminent interviews found.")
    else:
        print(f"[{datetime.now().strftime('%H:%M')}] Sent prep for {found} interview(s).")


if __name__ == "__main__":
    run()
