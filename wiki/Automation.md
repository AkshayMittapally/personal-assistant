# Automation

How Bunty runs automatically without manual intervention.

## LaunchAgent (macOS — Primary)

The bot runs as a macOS LaunchAgent that:
- Starts automatically on login
- Restarts automatically on crash
- Stays alive when the screen is locked (via `caffeinate -i`)
- Uses a PID lock at `/tmp/akshay_bot.pid` to prevent duplicate instances

**Location:** `~/Library/LaunchAgents/com.akshay.assistant.plist`

### Manage the LaunchAgent

```bash
# Load (start on login)
launchctl load ~/Library/LaunchAgents/com.akshay.assistant.plist

# Unload (stop auto-start)
launchctl unload ~/Library/LaunchAgents/com.akshay.assistant.plist

# Check if loaded
launchctl list | grep akshay

# Check if process is running
ps aux | grep bot_server | grep -v grep
```

### Manual restart

```bash
pkill -f bot_server.py
rm -f /tmp/akshay_bot.pid
cd ~/email_assistant && nohup python3 bot_server.py > assistant.log 2>&1 &
```

## Cron Jobs

Scheduled tasks that run independently of the bot:

| Schedule | Command | What it does |
|----------|---------|-------------|
| Mon–Fri 8:00am PST | `python3 morning_briefing.py` | Daily briefing — calendar + weather + job summary |
| Every 15 min | `python3 smart_email_alert.py` | Priority email watcher — alerts on important emails |
| Mon–Fri 6:00pm PST | `job_tracker.send_daily_summary()` | Evening job application pipeline summary |
| Mon–Fri 6:30am PST | `python3 stock_alerts.py` | Stock drop check at market open (9:30am ET) |

### View / edit cron jobs

```bash
crontab -l    # list
crontab -e    # edit
```

**Full crontab:**
```
0 8 * * 1-5    cd ~/email_assistant && python3 morning_briefing.py
*/15 * * * *   cd ~/email_assistant && python3 smart_email_alert.py
0 18 * * 1-5   cd ~/email_assistant && python3 -c "from job_tracker import send_daily_summary; send_daily_summary()"
30 6 * * 1-5   python3 ~/Akshay/stockspredictor/stock_alerts.py
```

## Log Files

| Log | Location | Contents |
|-----|----------|---------|
| Bot main log | `~/email_assistant/assistant.log` | All bot activity, tool calls, errors |
| Bot subprocess log | `~/email_assistant/bot.log` | Output from `/autoapply` subprocess |

```bash
# Watch live
tail -f ~/email_assistant/assistant.log

# Last 50 lines
tail -50 ~/email_assistant/assistant.log
```

## Duplicate Instance Prevention

`bot_server.py` writes its PID to `/tmp/akshay_bot.pid` on start. On startup it checks:
- If the PID file exists and the process is alive → exits with "already running"
- If the PID file exists but process is dead → stale file, continues normally
- Cleans up the PID file on exit via `atexit`

If the bot gets stuck showing "already running":
```bash
rm -f /tmp/akshay_bot.pid
```
