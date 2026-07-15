# Architecture

## System Overview

```
┌─────────────────────────────────────────────────────────┐
│                    Telegram Group                        │
│  ┌──────────┐ ┌────────┐ ┌──────┐ ┌────────┐ ┌───────┐ │
│  │  Chat    │ │ Emails │ │ Jobs │ │Stocks  │ │ Daily │ │
│  │ (ID: 11) │ │(ID:12) │ │(ID:13│ │(ID:15) │ │(ID:14)│ │
│  └──────────┘ └────────┘ └──────┘ └────────┘ └───────┘ │
└─────────────────────────────────────────────────────────┘
           ▲                    │
           │ sends              │ receives
           │                    ▼
┌──────────────────────────────────────────────────────────┐
│                     bot_server.py                        │
│  - Long-poll Telegram updates (30s timeout)              │
│  - PID lock at /tmp/akshay_bot.pid                       │
│  - Routes commands → handle_command()                    │
│  - Routes chat → ask_claude() (agentic loop)             │
│  - Handles inline button callbacks (job approve/skip)    │
└──────────┬───────────────────────────────────────────────┘
           │
           ├──► Claude Haiku (claude-haiku-4-5-20251001)
           │    10 tools: calendar CRUD, jobs, email,
           │    stocks, LinkedIn
           │
           ├──► telegram_topics.py  (message router)
           │    send_chat / send_emails / send_jobs /
           │    send_stocks / send_daily
           │
           ├──► calendar_bot.py     (Google Calendar API v3)
           ├──► email_bot.py        (Gmail IMAP + Claude summarizer)
           ├──► linkedin_apply.py   (Playwright Easy Apply automation)
           ├──► linkedin_post.py    (LinkedIn post generator)
           ├──► job_tracker.py      (SQLite: applied_jobs.db)
           ├──► resume_tailor.py    (Claude resume rewriter)
           └──► stock_alerts.py     (subprocess → stockspredictor/)
```

## File Reference

| File | Role |
|------|------|
| `bot_server.py` | Main bot loop — polls Telegram, routes commands, runs Claude agentic loop |
| `telegram_topics.py` | Central router — `send_chat/emails/jobs/stocks/daily()` helpers |
| `calendar_bot.py` | Google Calendar API v3 — create, list, delete events; add Meet links |
| `email_bot.py` | Gmail IMAP reader + Claude summarizer |
| `smart_email_alert.py` | Priority email watcher — cron every 15 min |
| `morning_briefing.py` | Daily 8am summary — calendar + weather + jobs |
| `linkedin_apply.py` | Playwright Easy Apply — search jobs, send approve/skip buttons, auto-apply |
| `linkedin_auth.py` | LinkedIn Playwright login — saves `linkedin_session.json` |
| `linkedin_jobs.py` | LinkedIn job alert email parser |
| `linkedin_post.py` | LinkedIn post generator via Claude |
| `linkedin_feed.py` | LinkedIn feed scanner — approve comments + connections |
| `tech_digest.py` | Daily tech news digest (AWS, .NET, Kafka, fintech) |
| `job_tracker.py` | SQLite tracker — stages: applied → phone_screen → interview → offer → rejected |
| `resume_tailor.py` | Per-job resume rewriter using Claude + `RESUME` constant |
| `get_topic_ids.py` | Dev utility — prints Telegram group topic thread IDs |

## Data Flow: Chat Message

```
User sends message in Telegram
        │
        ▼
bot_server.py polls getUpdates
        │
        ├── if /command → handle_command() → send reply
        │
        └── if chat text → ask_claude()
                │
                ▼
        Claude Haiku (with SYSTEM_PROMPT + 20-msg history)
                │
                ├── stop_reason = "tool_use"
                │        │
                │        ▼
                │   execute_tool() → Calendar / Gmail / SQLite / subprocess
                │        │
                │        └── result fed back → Claude loop continues
                │
                └── stop_reason = "end_turn"
                         │
                         ▼
                   send_message() → Telegram topic
```

## Data Flow: LinkedIn Job Search

```
/findjobs or /autoapply
        │
        ▼
linkedin_apply.py (subprocess, Playwright)
        │
        ├── linkedin_auth.py — login with saved session
        ├── Scrape job cards: a[href*='/jobs/view/']
        ├── Send each job to Jobs topic with [✅ Apply] [❌ Skip] buttons
        │
        └── On ✅ callback:
                ├── resume_tailor.py — Claude rewrites resume for job
                ├── Playwright fills Easy Apply form
                ├── job_tracker.py — inserts row into applied_jobs.db
                └── Sends confirmation to Jobs topic
```

## Data Stores

| Store | Location | Contents |
|-------|----------|----------|
| `applied_jobs.db` | `~/email_assistant/` | Job applications — title, company, stage, notes, date |
| `stocks_vanguard.db` | `~/Akshay/stockspredictor/` | Favorites watchlist, price history, alerts log |
| `linkedin_session.json` | `~/email_assistant/` | Saved Playwright LinkedIn session cookies |
| `seen_emails.json` | `~/email_assistant/` | Email IDs already processed by smart_email_alert |
| `token.json` | `~/email_assistant/` | Google Calendar OAuth token |
| `credentials.json` | `~/email_assistant/` | Google OAuth client secrets |

## Claude Integration

- **Model**: `claude-haiku-4-5-20251001` (fast, cheap for chat)
- **Context**: Last 20 messages kept in `conversation_history`
- **Tools**: 10 tools registered — calendar CRUD, job lookup, email fetch, stock check/add/remove/list, job search
- **System prompt**: Full profile — name, job, schedule, skills, goals (see `SYSTEM_PROMPT` in `bot_server.py`)

## Telegram Group Structure

- **Group**: "Akshay Assistant" (`GROUP_ID = -1003841906554`)
- **Privacy mode**: OFF (set via BotFather → `/setprivacy` → Disable)
- **5 topic threads**: Chat(11), Emails(12), Jobs(13), Daily(14), Stocks(15)
