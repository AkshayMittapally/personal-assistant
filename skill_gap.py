#!/usr/bin/env python3
"""
Weekly Skill Gap Analyzer
- Aggregates job requirements from this week's scraped jobs
- Asks Claude to identify high-value missing skills vs Akshay's profile
- Sends report to Daily Telegram topic every Monday
"""

import sqlite3
import anthropic
from pathlib import Path
from dotenv import dotenv_values

config        = dotenv_values(Path.home() / ".env")
ANTHROPIC_KEY = config.get("ANTHROPIC_API_KEY")
DB_PATH       = Path(__file__).parent / "applied_jobs.db"

AKSHAY_SKILLS = """
Strong: .NET/C#, ASP.NET Core, Python, AWS (EC2, EKS, S3, RDS, Lambda, Cognito, CodePipeline),
        Apache Kafka, Kubernetes, Terraform, Docker, Harness CI/CD, Datadog, Splunk
Moderate: React, TypeScript, SQL Server, Redis/ElastiCache, Angular
ML/AI: scikit-learn, XGBoost, HuggingFace/FinBERT, pandas, Claude API (Anthropic)
Other: OAuth2, HIPAA compliance, Agile/Scrum
"""


def get_weekly_job_data() -> tuple[int, str]:
    """Return (count, aggregated_text) for jobs found in the last 7 days."""
    if not DB_PATH.exists():
        return 0, ""
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute("""
        SELECT title, company, tailored_resume
        FROM jobs
        WHERE found_at >= datetime('now', '-7 days')
          AND tailored_resume IS NOT NULL
    """).fetchall()
    # Also grab titles/companies even without tailored_resume
    all_rows = conn.execute("""
        SELECT title, company
        FROM jobs
        WHERE found_at >= datetime('now', '-7 days')
    """).fetchall()
    conn.close()

    total = len(all_rows)
    chunks = []
    for title, company, resume in rows:
        chunks.append(f"Job: {title} @ {company}\nKeywords from JD:\n{(resume or '')[:600]}\n")
    return total, "\n---\n".join(chunks)


def run():
    from telegram_topics import send_daily

    total, job_text = get_weekly_job_data()

    if total == 0:
        send_daily("📊 *Skill Gap Report*\nNo jobs scraped this week yet — run /autoapply first.")
        return

    if not job_text:
        send_daily(f"📊 *Skill Gap Report*\n{total} jobs found this week but no JD data stored yet.")
        return

    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    prompt = f"""Analyze these {total} job postings scraped this week for a software engineer job search.

AKSHAY'S CURRENT SKILLS:
{AKSHAY_SKILLS}

JOB DATA (titles, companies, and JD keywords Claude matched against):
{job_text[:6000]}

Identify the top 5 skills or technologies that:
1. Appear frequently across these job postings
2. Are weak, absent, or not prominently featured in Akshay's current profile

For each skill give:
- Priority: High (appears in 40%+ of relevant roles) or Medium
- One concrete action Akshay can take this week to close the gap

Format EXACTLY as:
🔴 High Priority:
• [Skill] — [why it matters] → [action]

🟡 Medium Priority:
• [Skill] — [why it matters] → [action]

No preamble, no closing remarks. Just the two sections."""

    resp = client.messages.create(
        model="claude-sonnet-5",
        max_tokens=600,
        messages=[{"role": "user", "content": prompt}]
    )
    body = resp.content[0].text.strip()
    send_daily(f"📊 *Weekly Skill Gap Report*\nBased on *{total} jobs* found this week\n\n{body}")
    print("Skill gap report sent.")


if __name__ == "__main__":
    run()
