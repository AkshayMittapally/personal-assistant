# Bunty — Personal AI Assistant

Bunty is a 24/7 Telegram bot powered by Claude AI that acts as Akshay's personal assistant. It handles Gmail, Google Calendar, LinkedIn job search & auto-apply, stock alerts, and open AI chat — all routed into organized Telegram topic threads.

## Quick Links

| Page | Description |
|------|-------------|
| [Architecture](Architecture) | System design, components, and data flow |
| [Setup Guide](Setup-Guide) | Full installation from scratch |
| [Commands Reference](Commands-Reference) | All slash commands and what they do |
| [Automation](Automation) | Cron jobs, LaunchAgent, scheduled tasks |
| [Troubleshooting](Troubleshooting) | Known issues and fixes |

## What It Does

- **Chat** — Talk to Claude AI with full context about Akshay's work, schedule, and goals
- **Gmail** — Summarizes recent emails; priority watcher alerts on important messages every 15 min
- **Google Calendar** — Create, list, and delete events via natural language; daily morning briefing
- **LinkedIn Jobs** — Search Easy Apply jobs, approve/skip via Telegram buttons, auto-apply with tailored resume
- **Stock Alerts** — Monitors S&P 500 watchlist for abnormal price drops
- **LinkedIn Posts** — Generate and publish posts on any topic via `/post`

## Bot Status

The bot runs continuously via a macOS LaunchAgent:

```bash
# Check if running
ps aux | grep bot_server | grep -v grep

# View live logs
tail -f ~/email_assistant/assistant.log
```

## GitHub Repo

[github.com/AkshayMittapally/personal-assistant](https://github.com/AkshayMittapally/personal-assistant)
