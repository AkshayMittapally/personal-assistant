#!/usr/bin/env python3
"""
Smart Email Alerts
- Runs every 15 minutes via cron
- Instantly notifies on recruiter/interview/offer emails
- Skips already-seen emails using a local cache
"""

import imaplib
import email
import json
import requests
import anthropic
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dotenv import dotenv_values

config         = dotenv_values(Path.home() / ".env")
GMAIL_ADDR     = config.get("GMAIL_ADDRESS")
GMAIL_PASS     = config.get("GMAIL_APP_PASSWORD")
TELEGRAM_TOKEN = config.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT  = config.get("TELEGRAM_CHAT_ID")
ANTHROPIC_KEY  = config.get("ANTHROPIC_API_KEY")

SEEN_FILE = Path(__file__).parent / "seen_emails.json"

# Keywords that trigger an instant alert
PRIORITY_KEYWORDS = [
    "interview", "phone screen", "phone call", "video call",
    "hiring manager", "recruiter", "recruiting", "talent acquisition",
    "job offer", "offer letter", "congratulations", "next steps",
    "schedule a call", "schedule a meeting", "background check",
    "onboarding", "start date", "we'd like to", "we would like to",
    "move forward", "moving forward", "position you applied",
    "application status", "your application", "rejection", "not moving forward",
    "unfortunately", "other candidates",
]


def send_telegram(text):
    from telegram_topics import send_emails
    send_emails(text)


def load_seen():
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text()))
    return set()


def save_seen(seen):
    # Keep only last 1000 IDs to avoid bloat
    ids = list(seen)[-1000:]
    SEEN_FILE.write_text(json.dumps(ids))


def is_priority(subject, body):
    text = (subject + " " + body).lower()
    return any(kw in text for kw in PRIORITY_KEYWORDS)


def classify_with_claude(subject, sender, snippet):
    """Ask Claude to classify the email urgency and write a 1-line summary."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=150,
        messages=[{"role": "user", "content": f"""Classify this email for a job seeker. Reply with JSON only:
{{"urgent": true/false, "type": "interview_invite|offer|rejection|recruiter_outreach|application_update|other", "summary": "one line summary"}}

From: {sender}
Subject: {subject}
Body preview: {snippet[:400]}"""}]
    )
    try:
        import re
        match = re.search(r'\{.*\}', response.content[0].text, re.DOTALL)
        return json.loads(match.group()) if match else {"urgent": False, "type": "other", "summary": subject}
    except Exception:
        return {"urgent": False, "type": "other", "summary": subject}


REPLY_DRAFTS_FILE = Path(__file__).parent / "pending_replies.json"

# Email types that warrant a draft reply
REPLY_TYPES = {"interview_invite", "recruiter_outreach", "application_update", "offer"}


def load_pending_replies():
    if REPLY_DRAFTS_FILE.exists():
        return json.loads(REPLY_DRAFTS_FILE.read_text())
    return {}


def save_pending_replies(data):
    REPLY_DRAFTS_FILE.write_text(json.dumps(data, indent=2))


def draft_reply_with_claude(email_type, subject, sender, body):
    """Draft a short professional reply for recruiter/interview emails."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    sender_name = sender.split("<")[0].strip().split()[0] if sender else "there"

    prompt = f"""Draft a short, professional email reply for Akshay Mittapally (Software Engineer, Irvine CA).

Email received:
From: {sender}
Subject: {subject}
Body: {body[:800]}

Email type: {email_type}

Akshay's context:
- Software Engineer at Luxoft USA (Capital Group CRD platform), .NET/AWS/Python/Kafka
- Actively job hunting for remote senior engineer / ML / cloud roles
- Available for interviews any weekday, flexible on time zones

Write a concise reply (3-5 sentences max). Be warm but professional.
- For interview invites: confirm interest, ask for scheduling link or suggest times
- For recruiter outreach: express interest, ask about role details / comp range
- For offers: express excitement, ask for offer letter / next steps
- For application updates: thank them, reaffirm interest

Return ONLY the email body text, no subject line, no sign-off needed (will be added automatically)."""

    resp = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=300,
        messages=[{"role": "user", "content": prompt}]
    )
    return resp.content[0].text.strip()


def send_reply_via_gmail(to_address, subject, body):
    """Send a reply email via Gmail SMTP."""
    import smtplib
    from email.mime.text import MIMEText

    full_body = body + "\n\nBest regards,\nAkshay Mittapally\nakshayreddy2022@gmail.com | +1 (913) 940 6869"
    msg = MIMEText(full_body)
    msg["Subject"] = f"Re: {subject}" if not subject.lower().startswith("re:") else subject
    msg["From"]    = GMAIL_ADDR
    msg["To"]      = to_address

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(GMAIL_ADDR, GMAIL_PASS)
        smtp.send_message(msg)


def handle_reply_callback(draft_id):
    """Called when user taps ✅ Send Reply in Telegram — sends the stored draft."""
    pending = load_pending_replies()
    draft = pending.get(draft_id)
    if not draft:
        send_telegram(f"⚠️ Reply draft `{draft_id}` not found (already sent or expired).")
        return

    try:
        send_reply_via_gmail(draft["to"], draft["subject"], draft["body"])
        del pending[draft_id]
        save_pending_replies(pending)
        send_telegram(f"✅ Reply sent to *{draft['to_name']}*!")
    except Exception as e:
        send_telegram(f"⚠️ Failed to send reply: {e}")


def check_priority_emails():
    seen = load_seen()
    new_seen = set()
    alerts = []

    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login(GMAIL_ADDR, GMAIL_PASS)
        mail.select("inbox")

        since = (datetime.now() - timedelta(hours=1)).strftime("%d-%b-%Y")
        _, data = mail.search(None, f'(SINCE {since} UNSEEN)')

        ids = data[0].split() if data[0] else []
        for eid in ids[-30:]:
            try:
                _, msg_data = mail.fetch(eid, "(RFC822)")
                msg = email.message_from_bytes(msg_data[0][1])
                msg_id  = msg.get("Message-ID", str(eid))
                subject = msg.get("Subject", "(no subject)")
                sender  = msg.get("From", "")

                if msg_id in seen:
                    continue
                new_seen.add(msg_id)

                body = ""
                if msg.is_multipart():
                    for part in msg.walk():
                        if part.get_content_type() == "text/plain":
                            try:
                                body = part.get_payload(decode=True).decode("utf-8", errors="ignore")
                                break
                            except Exception:
                                pass
                else:
                    try:
                        body = msg.get_payload(decode=True).decode("utf-8", errors="ignore")
                    except Exception:
                        pass

                try:
                    date_str = msg.get("Date", "")
                    msg_dt = parsedate_to_datetime(date_str)
                    if msg_dt.tzinfo is None:
                        msg_dt = msg_dt.replace(tzinfo=timezone.utc)
                    cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
                    if msg_dt < cutoff:
                        continue
                except Exception:
                    pass

                if is_priority(subject, body):
                    result = classify_with_claude(subject, sender, body)
                    alerts.append((result, subject, sender, body, msg_id))

            except Exception:
                continue

        mail.logout()
    except Exception as e:
        print(f"IMAP error: {e}")
        return

    seen.update(new_seen)
    save_seen(seen)

    TYPE_EMOJI = {
        "interview_invite":    "🎯",
        "offer":               "🎉",
        "rejection":           "❌",
        "recruiter_outreach":  "👋",
        "application_update":  "📋",
        "other":               "📧",
    }

    pending = load_pending_replies()

    for result, subject, sender, body, msg_id in alerts:
        email_type = result.get("type", "other")
        emoji      = TYPE_EMOJI.get(email_type, "📧")
        urgency    = "🚨 *URGENT* " if result.get("urgent") else ""

        alert_msg = (
            f"{urgency}{emoji} *{email_type.replace('_', ' ').title()}*\n\n"
            f"*From:* {sender[:60]}\n"
            f"*Subject:* {subject[:80]}\n\n"
            f"_{result.get('summary', '')}_"
        )

        # Draft a reply for actionable email types
        if email_type in REPLY_TYPES:
            try:
                draft_body = draft_reply_with_claude(email_type, subject, sender, body)
                draft_id   = msg_id.replace("<", "").replace(">", "")[-20:]
                to_address = sender.split("<")[-1].rstrip(">") if "<" in sender else sender
                to_name    = sender.split("<")[0].strip() or sender

                pending[draft_id] = {
                    "to": to_address, "to_name": to_name,
                    "subject": subject, "body": draft_body,
                }
                save_pending_replies(pending)

                alert_msg += (
                    f"\n\n✉️ *Draft Reply:*\n_{draft_body[:300]}_"
                    f"\n\n_Tap ✅ to send or ✏️ to edit_"
                )

                from telegram_topics import TOPICS, GROUP_ID, TOKEN as TG_TOKEN
                payload = {
                    "chat_id": GROUP_ID,
                    "text": alert_msg,
                    "parse_mode": "Markdown",
                    "message_thread_id": TOPICS["emails"],
                    "reply_markup": json.dumps({"inline_keyboard": [[
                        {"text": "✅ Send Reply", "callback_data": f"sendreply_{draft_id}"},
                        {"text": "🗑 Dismiss",    "callback_data": f"dismissreply_{draft_id}"},
                    ]]})
                }
                requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", json=payload)
                print(f"Alert + draft sent: {subject[:50]}")
                continue
            except Exception as e:
                print(f"Draft reply error: {e}")

        send_telegram(alert_msg)
        print(f"Alert sent: {subject[:50]}")

    if not alerts:
        print(f"[{datetime.now().strftime('%H:%M')}] No priority emails found.")


if __name__ == "__main__":
    check_priority_emails()
