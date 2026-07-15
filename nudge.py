#!/usr/bin/env python3
"""
Proactive Nudge Engine — runs twice daily.
Checks conditions and sends relevant reminders to Telegram without being asked.
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import dotenv_values
from telegram_topics import send_jobs, send_daily

config  = dotenv_values(Path.home() / ".env")
DB_PATH = Path(__file__).parent / "applied_jobs.db"


def _conn():
    return sqlite3.connect(DB_PATH)


def check_application_drought():
    """Nudge if no applications in the last 2 days (weekdays only)."""
    today = datetime.now().weekday()
    if today >= 5:  # skip weekends
        return
    conn = _conn()
    row = conn.execute("""
        SELECT COUNT(*) FROM jobs
        WHERE status = 'applied'
          AND applied_at >= datetime('now', '-2 days')
    """).fetchone()
    conn.close()
    if row[0] == 0:
        send_jobs(
            "⏰ *Nudge:* You haven't applied to any jobs in the last 2 days.\n"
            "Run /autoapply to get back on track!"
        )


def check_upcoming_interviews():
    """If any job is in interview stage, remind to prep."""
    conn = _conn()
    rows = conn.execute("""
        SELECT id, title, company, notes FROM jobs
        WHERE stage = 'interview'
    """).fetchall()
    conn.close()
    if not rows:
        return
    lines = ["🎯 *Interview Reminder*\nYou have active interviews — run `/prep <id>` for question prep:\n"]
    for job_id, title, company, notes in rows:
        lines.append(f"• *{title}* @ {company} — `/prep {job_id[-6:]}`")
        if notes:
            lines.append(f"  _{notes}_")
    send_jobs("\n".join(lines))


def check_stale_applications():
    """Jobs applied 14+ days ago still in 'applied' stage — suggest marking rejected."""
    conn = _conn()
    rows = conn.execute("""
        SELECT id, title, company, applied_at FROM jobs
        WHERE stage = 'applied'
          AND status = 'applied'
          AND applied_at <= datetime('now', '-14 days')
    """).fetchall()
    conn.close()
    if not rows:
        return
    lines = [f"🗂 *{len(rows)} stale application(s)* — no update in 14+ days. Consider marking rejected:\n"]
    for job_id, title, company, applied_at in rows[:8]:
        date = applied_at[:10] if applied_at else "?"
        lines.append(f"• `{job_id[-6:]}` {title[:30]} @ {company[:20]} (applied {date})")
    lines.append("\nUse `/update <id> rejected` to clean up your pipeline.")
    send_jobs("\n".join(lines))


def check_followups_due():
    """Remind about pending follow-ups (only if not already nudged by morning briefing)."""
    now_hour = datetime.now().hour
    if now_hour < 12:  # morning briefing handles early nudge; this fires afternoon
        return
    conn = _conn()
    count = conn.execute("""
        SELECT COUNT(*) FROM jobs
        WHERE status = 'applied'
          AND follow_up_sent = 0
          AND recruiter IS NOT NULL
          AND applied_at <= datetime('now', '-3 days')
    """).fetchone()[0]
    conn.close()
    if count:
        send_jobs(f"📨 *{count} follow-up(s) overdue* — run /followup to send them now.")


def check_offer_action_needed():
    """If an offer is sitting in the pipeline, remind to act."""
    conn = _conn()
    rows = conn.execute("""
        SELECT id, title, company FROM jobs WHERE stage = 'offer'
    """).fetchall()
    conn.close()
    if not rows:
        return
    lines = ["🎉 *Offer(s) pending action!*\n"]
    for job_id, title, company in rows:
        lines.append(f"• *{title}* @ {company} — respond or negotiate!")
    send_jobs("\n".join(lines))


def run():
    if not DB_PATH.exists():
        return
    check_application_drought()
    check_upcoming_interviews()
    check_stale_applications()
    check_followups_due()
    check_offer_action_needed()
    print(f"[{datetime.now().strftime('%H:%M')}] Nudge checks complete.")


if __name__ == "__main__":
    run()
