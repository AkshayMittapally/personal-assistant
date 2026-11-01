#!/usr/bin/env python3
"""
Bunty — Akshay's personal AI assistant Telegram bot.
Runs continuously, responds to messages via Claude, and accepts commands.
"""

import requests
import anthropic
import time
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from dotenv import dotenv_values
from calendar_bot import get_calendar_summary
from linkedin_jobs import get_job_summary
from linkedin_post import post_from_topic
from job_tracker import format_status_report, handle_update_command
import subprocess

# Runtime paths — resolved dynamically so the repo works on any machine
BASE       = Path(__file__).parent
PYTHON     = sys.executable
STOCKS_DIR = Path.home() / "Akshay" / "stockspredictor"

# Prevent duplicate instances
PIDFILE = Path("/tmp/akshay_bot.pid")
if PIDFILE.exists():
    old_pid = int(PIDFILE.read_text().strip())
    try:
        os.kill(old_pid, 0)  # Check if process alive
        print(f"Bot already running (PID {old_pid}). Exiting.")
        sys.exit(0)
    except OSError:
        pass  # Process dead, stale PID file — continue
PIDFILE.write_text(str(os.getpid()))

import atexit
atexit.register(lambda: PIDFILE.unlink(missing_ok=True))

config = dotenv_values(Path.home() / ".env")

ANTHROPIC_KEY  = config.get("ANTHROPIC_API_KEY")
TELEGRAM_TOKEN = config.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT  = config.get("TELEGRAM_CHAT_ID")

TELEGRAM_API   = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

# Conversation history for context (last 20 messages)
conversation_history = []

SYSTEM_PROMPT = """You are Bunty, Akshay Mittapally's personal AI assistant. Here's everything you know about him:

PERSONAL:
- Full name: Akshay Mittapally (LinkedIn: Akshay M, He/Him)
- Email: akshayreddy2022@gmail.com | Phone: +1 (913) 940 6869
- Location: United States (California area)
- Education: MS Computer Science, University of Central Missouri (Jan 2023 – May 2024)
- LinkedIn connections: 500+, followers: 1,454

WORK SCHEDULE (Mon-Fri, PST):
- 8:00am: Wake up & morning routine
- 8:30am: Daily standup
- 9:00am–12:00pm: Work
- 12:00–1:00pm: Lunch
- 1:00–5:00pm: Work
- 5:00–5:30pm: Commute home
- 5:30–7:00pm: Gym
- 7:00–8:30pm: Learn / relax
- 8:30–9:15pm: Dinner
- 9:15–10:00pm: Wind down

CURRENT JOB:
- Company: Luxoft USA Inc., California (March 2025 - Present, ~1.4 yrs)
- Role: Software Engineer (hybrid)
- Project: Capital Group's CRD (Charles River Development) platform — portfolio & risk management
- Key work: event-driven microservices with Kafka, Kubernetes (EKS) deployments, Terraform IaC, Harness CI/CD with blue-green deployments, Datadog/Splunk observability, AWS migration of legacy on-prem apps
- Tech: .NET Core, Apache Kafka, Docker, Kubernetes (EKS), Terraform, Harness, Datadog, Splunk, AWS

PREVIOUS EXPERIENCE:
- Elevance Health (Aug 2024 – Feb 2025, contract, 7 mos): Patient management system, ASP.NET Core, Angular/TypeScript, AWS Elastic Beanstalk, RDS, Cognito, Docker, HIPAA compliance
- Delta Air Lines (Feb 2024 – May 2024, internship, 4 mos, remote): Passenger reservation system, React, TypeScript, Amadeus GDS API, Stripe, PayPal, AWS Cognito/OAuth2, ElastiCache, CodePipeline
- University of Central Missouri research (Jan 2023 – May 2024):
  * Financial News Sentiment Analyzer: FinBERT fine-tuned on 15k+ samples, 87% accuracy, FastAPI REST endpoint
  * Patient Readmission Risk Predictor: XGBoost (best AUC-ROC 0.82), SHAP explainability, SMOTE for class imbalance
- Cognizant (Feb 2022 – Dec 2022): ASP.NET MVC, Web API, SQL Server, Agile sprints

TECHNICAL SKILLS:
- Backend: ASP.NET Core, .NET, C#, RESTful APIs, Microservices, FastAPI (Python)
- Frontend: React, Angular, TypeScript
- Cloud: AWS (EC2, RDS, S3, EKS, Lambda, Elastic Beanstalk, Cognito, CodePipeline, CloudFormation)
- DevOps: Docker, Kubernetes, Terraform, Harness CI/CD, IaC, blue-green deployments
- Messaging: Apache Kafka (event-driven, async inter-service communication)
- Monitoring: Datadog, Splunk
- ML/AI: FinBERT, XGBoost, Scikit-learn, SHAP, SMOTE, Hugging Face Transformers, Pandas, NLTK, Matplotlib
- Databases: SQL Server, ElastiCache (Redis), SQLite
- Other: Python, OAuth2, Amadeus GDS API, HIPAA compliance, Agile/Scrum

LINKEDIN ABOUT (his own words):
"I build high-performance, cloud-native systems that handle real-world complexity — from real-time trade processing on financial platforms to HIPAA-compliant patient management and live flight booking engines. My core stack is .NET Core and microservices architecture, backed by AWS, Apache Kafka, Docker, and Kubernetes. I focus on fault-tolerant event streaming, low-latency APIs, infrastructure as code, and observable systems. Open to senior .NET/cloud engineering roles in fintech, healthtech, or AI-integrated platforms."

PROJECTS:
- stockspredictor: Python CLI that monitors S&P 500 stocks for abnormal drops using yfinance + SQLite
- personal-assistant: This bot! Gmail + Calendar + LinkedIn + Telegram + Claude AI

GOALS & INTERESTS:
- Open to senior .NET/cloud/DevOps roles in fintech, healthtech, or AI platforms
- AWS certification pursuit
- Stock market monitoring and automation
- Building personal AI/automation tools
- Career growth to senior/lead cloud-native engineering roles

RESUME: Stored live in Google Docs (Doc ID: 1Xh_A4jh6SzdpeVDpfpX2q3WrDkEGOFtd).
Call the get_resume tool whenever the user asks about resume content, asks you to review it, update it, or tailor it. The tool returns the latest version.
To update the resume, call the update_resume tool with a natural-language instruction.

INTEGRATIONS THIS BOT HAS:
- Gmail: reads emails, summarizes, drafts replies (fetch_emails tool)
- Google Calendar: reads/creates/deletes events (list_calendar_events, create_calendar_event tools)
- LinkedIn: applies to jobs, tracks applications, follow-ups, posts (get_job_applications tool)
- Stocks: monitors S&P 500 watchlist for abnormal drops (check_stocks, add_stock, list_stocks tools)
- Job pipeline: tracks all applications by stage in SQLite (get_job_applications tool)
- Resume: live Google Docs resume — get_resume tool fetches latest, update_resume tool edits it

RULES — CRITICAL, NEVER BREAK THESE:
1. NEVER say "I don't have access", "I can't access", "I don't have that information", or "I'm not able to". You ALWAYS have access — use your tools or the knowledge in this prompt.
2. When asked about resume → call get_resume tool FIRST to fetch the latest version from Google Docs. When asked to update resume → call update_resume tool.
3. When asked about jobs/applications/pipeline → call get_job_applications tool.
4. When asked about calendar/schedule/meetings → call list_calendar_events tool.
5. When asked about emails → call fetch_emails tool.
6. When asked about stocks/watchlist → call list_stocks or check_stocks tool.
7. Handle spelling mistakes gracefully — "resiume"=resume, "calander"=calendar, "emals"=emails, "jbs"=jobs etc.
8. If you know the answer from this prompt, answer directly. Don't ask for info you already have.
9. Be concise — this is Telegram, not an essay. Max 3-4 sentences unless more detail is asked for.
10. Use emojis occasionally. Be friendly and personal — you know everything about Akshay."""


def send_message(text, parse_mode="Markdown", thread_id=None):
    """Send a message to the group chat topic."""
    from telegram_topics import GROUP_ID, TOPICS
    payload = {
        "chat_id":    GROUP_ID,
        "text":       text,
        "message_thread_id": thread_id if thread_id else TOPICS["chat"],
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    resp = requests.post(f"{TELEGRAM_API}/sendMessage", json=payload)
    return resp.ok


def get_updates(offset=None):
    """Poll Telegram for new messages and callback queries."""
    params = {"timeout": 30, "allowed_updates": ["message", "callback_query"]}
    if offset:
        params["offset"] = offset
    resp = requests.get(f"{TELEGRAM_API}/getUpdates", params=params, timeout=35)
    if not resp.ok:
        data = resp.json()
        if data.get("error_code") == 409:
            print("409 Conflict — another instance running, waiting 60s...")
            time.sleep(60)
        return {"result": []}
    return resp.json()


def is_authorized(msg):
    """Accept messages from the group or the personal chat."""
    chat = msg.get("chat", {})
    chat_id   = str(chat.get("id", ""))
    chat_type = chat.get("type", "")
    from telegram_topics import GROUP_ID
    return chat_id == TELEGRAM_CHAT or chat_id == str(GROUP_ID) or chat_type in ("group", "supergroup")


TOOLS = [
    {
        "name": "create_calendar_event",
        "description": "Create a Google Calendar event for Akshay. If attendee emails are provided, send them a Google Meet invite. Always add a Google Meet link when scheduling a meeting with other people.",
        "input_schema": {
            "type": "object",
            "properties": {
                "title":      {"type": "string", "description": "Event title"},
                "date":       {"type": "string", "description": "Date in YYYY-MM-DD format"},
                "start_time": {"type": "string", "description": "Start time in HH:MM 24h format"},
                "end_time":   {"type": "string", "description": "End time in HH:MM 24h format"},
                "location":   {"type": "string", "description": "Optional physical location"},
                "attendees":  {"type": "array", "items": {"type": "string"}, "description": "List of attendee email addresses — they will receive a Google Meet invite"},
                "add_meet":   {"type": "boolean", "description": "Add a Google Meet video link (default true when attendees present)"}
            },
            "required": ["title", "date", "start_time", "end_time"]
        }
    },
    {
        "name": "list_calendar_events",
        "description": "List Akshay's upcoming calendar events.",
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "description": "How many days ahead to look (default 7)"}
            }
        }
    },
    {
        "name": "delete_calendar_event",
        "description": "Delete a calendar event by title (and optional date).",
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "date":  {"type": "string", "description": "YYYY-MM-DD, optional"}
            },
            "required": ["title"]
        }
    },
    {
        "name": "get_job_applications",
        "description": "Get Akshay's job application pipeline from the database.",
        "input_schema": {
            "type": "object",
            "properties": {
                "stage": {"type": "string", "description": "Filter by stage: applied, phone_screen, interview, offer, rejected. Leave empty for all."}
            }
        }
    },
    {
        "name": "fetch_emails",
        "description": "Fetch and summarize Akshay's recent Gmail emails.",
        "input_schema": {
            "type": "object",
            "properties": {
                "hours": {"type": "integer", "description": "How many hours back to look (default 2)"}
            }
        }
    },
    {
        "name": "check_stocks",
        "description": "Trigger a stock drop check for Akshay's watchlist.",
        "input_schema": {"type": "object", "properties": {}}
    },
    {
        "name": "add_stock",
        "description": "Add a stock ticker to Akshay's watchlist.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker symbol e.g. AAPL, TSLA"}
            },
            "required": ["ticker"]
        }
    },
    {
        "name": "remove_stock",
        "description": "Remove a stock ticker from Akshay's watchlist.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker symbol to remove"}
            },
            "required": ["ticker"]
        }
    },
    {
        "name": "list_stocks",
        "description": "List all stocks currently in Akshay's watchlist.",
        "input_schema": {"type": "object", "properties": {}}
    },
    {
        "name": "search_jobs",
        "description": "Search LinkedIn for new Easy Apply jobs matching Akshay's profile.",
        "input_schema": {"type": "object", "properties": {}}
    },
    {
        "name": "get_resume",
        "description": "Fetch Akshay's latest resume from Google Docs. Call this whenever he asks about resume content, wants feedback, or you need it for any reason.",
        "input_schema": {"type": "object", "properties": {}}
    },
    {
        "name": "update_resume",
        "description": "Update Akshay's resume in Google Docs based on a natural-language instruction. Use when he asks to add, remove, or change anything on his resume.",
        "input_schema": {
            "type": "object",
            "properties": {
                "instruction": {
                    "type": "string",
                    "description": "What to change — e.g. 'Add AWS Solutions Architect cert under Education', 'Update Luxoft bullets to mention ARM64 EKS migration'"
                }
            },
            "required": ["instruction"]
        }
    },
    {
        "name": "get_skill_gap",
        "description": "Run a skill gap analysis based on recent job postings.",
        "input_schema": {"type": "object", "properties": {}}
    }
]


def execute_tool(name, params):
    """Run a tool and return a string result."""
    try:
        if name == "create_calendar_event":
            from calendar_bot import get_calendar_service
            import uuid
            svc = get_calendar_service()
            date = params["date"]
            attendees = params.get("attendees") or []
            add_meet = params.get("add_meet", bool(attendees))
            event = {
                "summary": params["title"],
                "start": {"dateTime": f"{date}T{params['start_time']}:00", "timeZone": "America/Los_Angeles"},
                "end":   {"dateTime": f"{date}T{params['end_time']}:00",   "timeZone": "America/Los_Angeles"},
            }
            if params.get("location"):
                event["location"] = params["location"]
            if attendees:
                event["attendees"] = [{"email": e} for e in attendees]
            if add_meet:
                event["conferenceData"] = {
                    "createRequest": {"requestId": str(uuid.uuid4()), "conferenceSolutionKey": {"type": "hangoutsMeet"}}
                }
            created = svc.events().insert(
                calendarId="primary", body=event,
                conferenceDataVersion=1 if add_meet else 0,
                sendUpdates="all" if attendees else "none"
            ).execute()
            meet_link = created.get("hangoutLink") or (created.get("conferenceData") or {}).get("entryPoints", [{}])[0].get("uri", "")
            result = f"✅ Created: *{created['summary']}* on {date} {params['start_time']}–{params['end_time']}"
            if meet_link:
                result += f"\n🎥 Meet link: {meet_link}"
            if attendees:
                result += f"\n📧 Invites sent to: {', '.join(attendees)}"
            return result

        elif name == "list_calendar_events":
            from calendar_bot import get_calendar_summary
            from telegram_topics import send_daily
            summary = get_calendar_summary()
            send_daily(summary)
            return "📅 Calendar posted to Daily topic."

        elif name == "delete_calendar_event":
            from calendar_bot import get_calendar_service
            from datetime import datetime, timezone, timedelta
            svc = get_calendar_service()
            now = datetime.now(timezone.utc)
            result = svc.events().list(
                calendarId="primary", timeMin=now.isoformat(),
                timeMax=(now + timedelta(days=60)).isoformat(),
                singleEvents=True, orderBy="startTime", maxResults=50
            ).execute()
            title_lower = params["title"].lower()
            date_filter = params.get("date", "")
            for e in result.get("items", []):
                if title_lower in e.get("summary", "").lower():
                    start = e["start"].get("dateTime", e["start"].get("date", ""))
                    if not date_filter or date_filter in start:
                        svc.events().delete(calendarId="primary", eventId=e["id"]).execute()
                        return f"✅ Deleted: {e['summary']}"
            return f"❌ No event found matching '{params['title']}'"

        elif name == "get_job_applications":
            from job_tracker import format_status_report
            return format_status_report()

        elif name == "fetch_emails":
            from email_bot import fetch_recent_emails, summarize_with_claude
            emails = fetch_recent_emails(hours=params.get("hours", 2))
            return summarize_with_claude(emails)

        elif name == "check_stocks":
            subprocess.Popen(
                [PYTHON, str(STOCKS_DIR / "stock_alerts.py")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "📊 Stock check triggered — results coming to Stocks topic shortly."

        elif name == "add_stock":
            import sqlite3
            ticker = params["ticker"].upper().strip()
            db = str(STOCKS_DIR / "stocks_vanguard.db")
            conn = sqlite3.connect(db)
            existing = conn.execute("SELECT ticker FROM favorites WHERE ticker=?", (ticker,)).fetchone()
            if existing:
                conn.close()
                return f"📊 {ticker} is already in your watchlist."
            conn.execute("INSERT INTO favorites (ticker) VALUES (?)", (ticker,))
            conn.commit()
            conn.close()
            return f"✅ Added *{ticker}* to your stock watchlist."

        elif name == "remove_stock":
            import sqlite3
            ticker = params["ticker"].upper().strip()
            db = str(STOCKS_DIR / "stocks_vanguard.db")
            conn = sqlite3.connect(db)
            deleted = conn.execute("DELETE FROM favorites WHERE ticker=?", (ticker,)).rowcount
            conn.commit()
            conn.close()
            if deleted:
                return f"✅ Removed *{ticker}* from your watchlist."
            return f"❌ {ticker} wasn't in your watchlist."

        elif name == "list_stocks":
            import sqlite3
            db = str(STOCKS_DIR / "stocks_vanguard.db")
            conn = sqlite3.connect(db)
            tickers = [r[0] for r in conn.execute("SELECT ticker FROM favorites ORDER BY ticker").fetchall()]
            conn.close()
            if tickers:
                return "📊 Your watchlist: " + ", ".join(tickers)
            return "📊 Your watchlist is empty."

        elif name == "search_jobs":
            subprocess.Popen(
                [PYTHON, str(BASE / "linkedin_apply.py"), "find"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "🔍 Job search triggered — results coming to Jobs topic shortly."

        elif name == "get_resume":
            from resume_store import get_resume
            return get_resume()

        elif name == "update_resume":
            from resume_store import update_resume
            return update_resume(params["instruction"])

        elif name == "get_skill_gap":
            subprocess.Popen(
                [PYTHON, str(BASE / "skill_gap.py")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "📊 Skill gap analysis triggered — report coming to Daily topic shortly."

        return f"Unknown tool: {name}"

    except Exception as e:
        return f"Tool error ({name}): {e}"


def ask_claude(user_message):
    """Send message to Claude with tool use support — agentic loop."""
    global conversation_history

    conversation_history.append({"role": "user", "content": user_message})
    if len(conversation_history) > 20:
        conversation_history = conversation_history[-20:]

    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

    while True:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=conversation_history
        )

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    result = execute_tool(block.name, block.input)
                    print(f"[tool] {block.name}({block.input}) → {str(result)[:80]}")
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": str(result)
                    })
            conversation_history.append({"role": "assistant", "content": response.content})
            conversation_history.append({"role": "user", "content": tool_results})

        else:
            reply = next((b.text for b in response.content if hasattr(b, "text")), "Done.")
            conversation_history.append({"role": "assistant", "content": reply})
            return reply


# ── opencode integration (Option A: one-shot `opencode run` via subprocess) ──

OPENCODE_BIN     = str(Path.home() / ".opencode" / "bin" / "opencode")
OPENCODE_TIMEOUT = 180  # seconds

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _parse_opencode_output(stdout):
    """Extract assistant text from `opencode run --format json` NDJSON stream."""
    texts = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "text":
            t = ev.get("part", {}).get("text", "")
            if t:
                texts.append(_ANSI_RE.sub("", t))
    return "\n".join(texts).strip()


def run_opencode(prompt, timeout=OPENCODE_TIMEOUT):
    """Run a one-shot opencode task rooted in the email_assistant repo. Returns reply text."""
    env = os.environ.copy()
    if ANTHROPIC_KEY:
        env["ANTHROPIC_API_KEY"] = ANTHROPIC_KEY

    cmd = [OPENCODE_BIN, "run", prompt, "--format", "json", "--auto", "--dir", str(BASE)]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout, cwd=str(BASE), env=env,
        )
    except subprocess.TimeoutExpired:
        return f"⚠️ opencode timed out after {timeout}s — try a smaller task."
    except FileNotFoundError:
        return "⚠️ opencode binary not found at ~/.opencode/bin/opencode"

    reply = _parse_opencode_output(proc.stdout)
    if reply:
        return reply

    err = (proc.stderr or "").strip()
    if proc.returncode != 0 and err:
        return f"⚠️ opencode failed (exit {proc.returncode}):\n```\n{err[-800:]}\n```"
    return "⚠️ opencode returned no text output."


def _opencode_worker(task, thread_id):
    """Background worker: run opencode and post the result to the right topic."""
    try:
        result = run_opencode(task)
    except Exception as e:
        result = f"⚠️ opencode error: {e}"
    # opencode output often has * _ ` that break Telegram Markdown — retry plain if rejected
    if not send_message(result, thread_id=thread_id):
        send_message(result, parse_mode=None, thread_id=thread_id)


def _strip_bot_username(text):
    """Remove @BotUsername from a Telegram command: '/oc@HeyBuntyBot x' -> '/oc x'."""
    parts = text.split(None, 1)
    if not parts:
        return text
    cmd_word = parts[0].split("@", 1)[0]
    rest = parts[1] if len(parts) > 1 else ""
    return f"{cmd_word} {rest}".strip() if rest else cmd_word


def handle_command(text, thread_id=None):
    """Handle special /commands."""
    text = _strip_bot_username(text)
    cmd = text.lower().strip()

    if cmd == "/start":
        return "👋 Hey Akshay! I'm Bunty, your personal assistant. Ask me anything or use:\n\n/schedule — today's calendar\n/emails — check recent emails\n/help — show all commands"

    if cmd == "/schedule":
        summary = get_calendar_summary()
        from telegram_topics import send_daily
        send_daily(summary)
        return "📅 Calendar posted to Daily topic!"

    if cmd == "/emails":
        try:
            from email_bot import fetch_recent_emails, summarize_with_claude
            emails = fetch_recent_emails(hours=2)
            return summarize_with_claude(emails)
        except Exception as e:
            return f"⚠️ Could not fetch emails: {e}"

    if cmd == "/stocks":
        try:
            subprocess.Popen(
                [PYTHON, str(STOCKS_DIR / "stock_alerts.py")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "📊 Checking your stocks... results coming shortly!"
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/jobs":
        try:
            return get_job_summary()
        except Exception as e:
            return f"⚠️ Could not fetch job alerts: {e}"

    if cmd.startswith("/post"):
        topic = text[5:].strip()
        if not topic:
            return "Usage: `/post your topic here`\nExample: `/post lessons learned from AWS certification`"
        try:
            success, post_text = post_from_topic(topic)
            if success:
                return f"✅ *Posted to LinkedIn!*\n\n{post_text}"
            else:
                return "⚠️ Post failed — check if Share on LinkedIn product is approved in your developer app."
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/mystatus":
        try:
            return format_status_report()
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd.startswith("/update"):
        try:
            return handle_update_command(text)
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd.startswith("/prep"):
        parts = text.strip().split()
        if len(parts) < 2:
            return "Usage: `/prep <job_id>`\nExample: `/prep 633753`\n\nGenerates interview questions for that job."
        job_suffix = parts[1]
        try:
            import sqlite3
            from job_tracker import send_interview_prep
            db = BASE / "applied_jobs.db"
            conn = sqlite3.connect(db)
            rows = conn.execute(
                "SELECT id, title, company FROM jobs WHERE id LIKE ?",
                (f"%{job_suffix}%",)
            ).fetchall()
            conn.close()
            if not rows:
                return f"❌ No job found matching `{job_suffix}`"
            if len(rows) > 1:
                matches = "\n".join([f"`{r[0][-8:]}` — {r[1]} @ {r[2]}" for r in rows[:5]])
                return f"Multiple matches — be more specific:\n{matches}"
            job_id, title, company = rows[0]
            import threading
            threading.Thread(target=send_interview_prep, args=(job_id, title, company), daemon=True).start()
            return f"🎯 Generating interview prep for *{title}* @ {company}... check Jobs topic shortly!"
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/findjobs":
        try:
            subprocess.Popen(
                [PYTHON, str(BASE / "linkedin_apply.py"), "find"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "🔍 Searching LinkedIn for Easy Apply jobs matching your profile...\nResults will appear below — tap ✅ Apply or ❌ Skip on each one."
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/feed":
        try:
            subprocess.Popen(
                [PYTHON, str(BASE / "linkedin_feed.py")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "📰 Scanning your LinkedIn feed for quality posts... results coming shortly!"
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/applyjobs":
        try:
            subprocess.Popen(
                [PYTHON, str(BASE / "linkedin_apply.py"), "apply"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "🚀 Applying to all jobs you approved... will update you when done!"
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/autoapply":
        try:
            log_file = open(BASE / "bot.log", "a")
            subprocess.Popen(
                [PYTHON, "-u", str(BASE / "linkedin_apply.py"), "autoapply"],
                stdout=log_file, stderr=log_file
            )
            return "🤖 Auto-applying to all new Easy Apply jobs — no approval needed! Updates coming shortly."
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/followup":
        try:
            log_file = open(BASE / "bot.log", "a")
            subprocess.Popen(
                [PYTHON, "-u", str(BASE / "linkedin_apply.py"), "followup"],
                stdout=log_file, stderr=log_file
            )
            return "📨 Sending follow-up messages to recruiters (3+ days post-apply)..."
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd.startswith("/updateresume"):
        instruction = text[len("/updateresume"):].strip()
        if not instruction:
            return ("Usage: `/updateresume <what to change>`\n"
                    "Examples:\n"
                    "• `/updateresume add AWS Solutions Architect cert under Education`\n"
                    "• `/updateresume update Luxoft bullets to mention ARM64 EKS migration`\n"
                    "• `/updateresume add FastAPI and Pydantic to Backend skills`")
        try:
            from resume_store import update_resume
            return update_resume(instruction)
        except Exception as e:
            return f"⚠️ Could not update resume: {e}"

    if cmd.startswith("/myresume"):
        try:
            from resume_store import get_resume
            return f"📄 *Your current resume:*\n\n```\n{get_resume()}\n```"
        except Exception as e:
            return f"⚠️ Could not fetch resume: {e}"

    if cmd == "/skillgap":
        try:
            subprocess.Popen(
                [PYTHON, str(BASE / "skill_gap.py")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "📊 Analyzing skill gaps from this week's jobs... report coming shortly!"
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/interviewprep":
        try:
            subprocess.Popen(
                [PYTHON, str(BASE / "interview_reminder.py")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "📅 Checking calendar for upcoming interviews and generating prep..."
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/digest":
        try:
            subprocess.Popen(
                [PYTHON, str(BASE / "tech_digest.py")],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return "📰 Fetching today's tech digest... posting to Daily shortly!"
        except Exception as e:
            return f"⚠️ Error: {e}"

    if cmd == "/opencode" or cmd.startswith("/opencode ") or cmd == "/oc" or cmd.startswith("/oc "):
        task = ""
        for prefix in ("/opencode", "/oc"):
            if cmd.startswith(prefix):
                task = text[len(prefix):].strip()
                break
        if not task:
            return ("Usage: `/opencode <task>` (alias `/oc`)\n"
                    "Example: `/oc list every python file in this repo and its line count`\n\n"
                    "Runs opencode (full agentic access to your email_assistant repo) and posts the result here.")
        import threading
        threading.Thread(target=_opencode_worker, args=(task, thread_id), daemon=True).start()
        return "🤖 Running opencode — I'll post the result here when it finishes."

    if cmd == "/help":
        return ("🤖 *Available Commands:*\n\n"
                "*Job Search:*\n"
                "/autoapply — find + apply to LinkedIn Easy Apply jobs automatically\n"
                "/findjobs — search LinkedIn jobs (manual approval mode)\n"
                "/applyjobs — apply to manually approved jobs\n"
                "/followup — send follow-up messages to recruiters (3 days post-apply)\n"
                "/skillgap — weekly skill gap analysis from scraped job postings\n"
                "/mystatus — view all applications + pipeline\n"
                "/update [id] [stage] [note] — update application stage\n"
                "  Stages: applied phone\\_screen interview offer rejected\n"
                "/prep [id] — generate interview questions for a job\n"
                "/interviewprep — check calendar for imminent interviews + send prep\n\n"
                "*Networking:*\n"
                "/feed — scan LinkedIn feed, approve comments + connections\n\n"
                "*Learning:*\n"
                "/digest — fetch today's tech digest (AWS, .NET, Kafka, fintech)\n\n"
                "*Resume:*\n"
                "/myresume — view your current resume from Google Docs\n"
                "/updateresume [instruction] — update resume (e.g. add AWS cert, update bullets)\n\n"
                "*Daily:*\n"
                "/schedule — today's calendar\n"
                "/emails — last 2hrs email summary\n"
                "/jobs — LinkedIn job alerts from Gmail\n"
                "/stocks — check stock drops now\n"
                "/post [topic] — post to LinkedIn\n\n"
                "*Coding (opencode):*\n"
                "/opencode [task] — run an agentic coding task on this repo (alias /oc)\n\n"
                "Or just chat with me normally!")

    return None


def run():
    print(f"[{datetime.now().strftime('%H:%M')}] Bot server started. Listening for messages...")
    send_message("🤖 Bunty is online! Type anything to chat, or use /help to see commands.")

    offset = None
    while True:
        try:
            updates = get_updates(offset)
            for update in updates.get("result", []):
                offset = update["update_id"] + 1

                # Handle inline button taps
                if "callback_query" in update:
                    data  = update.get("callback_query", {}).get("data", "")
                    cq_id = update.get("callback_query", {}).get("id")
                    try:
                        requests.post(f"{TELEGRAM_API}/answerCallbackQuery", json={"callback_query_id": cq_id})
                    except Exception:
                        pass
                    try:
                        if data.startswith(("fc_", "fco_", "fs_")):
                            from linkedin_feed import handle_feed_callback
                            handle_feed_callback(update)
                        elif data.startswith("sendreply_"):
                            from smart_email_alert import handle_reply_callback
                            handle_reply_callback(data[len("sendreply_"):])
                        elif data.startswith("dismissreply_"):
                            from smart_email_alert import load_pending_replies, save_pending_replies
                            draft_id = data[len("dismissreply_"):]
                            pending  = load_pending_replies()
                            pending.pop(draft_id, None)
                            save_pending_replies(pending)
                        else:
                            from linkedin_apply import handle_callback
                            handle_callback(update)
                    except Exception as e:
                        print(f"Callback error: {e}")
                    continue

                msg       = update.get("message", {})
                text      = msg.get("text", "").strip()
                thread_id = msg.get("message_thread_id")

                if not text or not is_authorized(msg):
                    continue

                chat_id = msg.get("chat", {}).get("id", "?")
                chat_title = msg.get("chat", {}).get("title", "DM")
                print(f"[{datetime.now().strftime('%H:%M')}] chat={chat_id} ({chat_title}) thread={thread_id} | {text}")

                # Check for commands first
                if text.startswith("/"):
                    reply = handle_command(text, thread_id=thread_id)
                    if reply:
                        send_message(reply, thread_id=thread_id)
                        continue

                # Respond in any topic or DM
                try:
                    reply = ask_claude(text)
                    send_message(reply, thread_id=thread_id)
                except Exception as e:
                    send_message(f"⚠️ Error: {e}", thread_id=thread_id)

        except KeyboardInterrupt:
            print("Bot stopped.")
            break
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(5)
            continue


if __name__ == "__main__":
    run()
