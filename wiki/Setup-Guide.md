# Setup Guide

Complete setup from scratch on a new machine.

## Prerequisites

- Python 3.11+
- macOS (LaunchAgent for auto-start)
- A Telegram account and group
- Google Cloud project (for Calendar OAuth)
- Anthropic API key

## 1. Clone the Repo

```bash
git clone https://github.com/AkshayMittapally/personal-assistant.git ~/email_assistant
cd ~/email_assistant
```

## 2. Install Dependencies

```bash
pip3 install -r requirements.txt
playwright install chromium
```

**requirements.txt:**
```
anthropic>=0.40.0
requests>=2.31.0
python-dotenv>=1.0.0
playwright>=1.44.0
google-api-python-client>=2.120.0
google-auth-httplib2>=0.2.0
google-auth-oauthlib>=1.2.0
```

## 3. Configure Credentials

All secrets live in `~/.env` (chmod 600 — never commit this file):

```bash
touch ~/.env && chmod 600 ~/.env
```

Add these values:

```env
# Claude AI
ANTHROPIC_API_KEY=sk-ant-...

# Telegram
TELEGRAM_BOT_TOKEN=...        # from @BotFather
TELEGRAM_CHAT_ID=...          # your personal chat ID (from @userinfobot)
TELEGRAM_GROUP_ID=-1003...    # your group ID

# Telegram topic thread IDs (from get_topic_ids.py)
TELEGRAM_TOPIC_CHAT=11
TELEGRAM_TOPIC_EMAILS=12
TELEGRAM_TOPIC_JOBS=13
TELEGRAM_TOPIC_DAILY=14
TELEGRAM_TOPIC_STOCKS=15

# Gmail
GMAIL_ADDRESS=you@gmail.com
GMAIL_APP_PASSWORD=xxxx-xxxx-xxxx-xxxx   # from myaccount.google.com/apppasswords

# LinkedIn
LINKEDIN_EMAIL=you@gmail.com
LINKEDIN_PASSWORD=yourpassword
```

### Getting your Telegram IDs

1. Message [@userinfobot](https://t.me/userinfobot) → get your personal `TELEGRAM_CHAT_ID`
2. Add your bot to your group → run:
   ```bash
   python3 get_topic_ids.py
   ```
   This prints the group ID and all topic thread IDs.

### Creating a Telegram Bot

1. Message [@BotFather](https://t.me/BotFather) → `/newbot`
2. After creation, go to BotFather → `/setprivacy` → select your bot → **Disable**
   (Required so the bot sees all messages in the group, not just commands)

## 4. Google Calendar OAuth

1. Go to [Google Cloud Console](https://console.cloud.google.com)
2. Create a project → enable **Google Calendar API**
3. Go to APIs & Services → Credentials → **Create Credentials** → OAuth 2.0 Client ID → Desktop app
4. Download `credentials.json` → place it in `~/email_assistant/`
5. Run the auth flow:
   ```bash
   cd ~/email_assistant && python3 calendar_auth.py
   ```
   Copy the URL it prints → open in browser → sign in → approve access
6. `token.json` will be saved automatically

> **Token expiry**: If you see `invalid_grant` errors, re-run `calendar_auth.py` to refresh.

## 5. Customize for Yourself

### System prompt (`bot_server.py`)
Update `SYSTEM_PROMPT` with your own:
- Name, email, phone, location
- Current job and tech stack
- Daily schedule
- Career goals

### Resume (`resume_tailor.py`)
Update the `RESUME` constant with your actual resume text. This is used by Claude to tailor applications per job.

## 6. Run the Bot

```bash
cd ~/email_assistant && python3 bot_server.py
```

The bot sends a startup message to your Telegram Chat topic when it's online.

## 7. Auto-Start on macOS (Recommended)

Runs 24/7, survives screen lock, auto-restarts on crash:

```bash
cp ~/email_assistant/com.akshay.assistant.plist.example \
   ~/Library/LaunchAgents/com.akshay.assistant.plist
```

Edit the plist — replace `/Users/akshayreddy` with your home directory path, then:

```bash
launchctl load ~/Library/LaunchAgents/com.akshay.assistant.plist
```

The LaunchAgent uses `caffeinate -i` to keep the bot alive when the screen locks.

**Stop/restart manually:**
```bash
pkill -f bot_server.py
rm -f /tmp/akshay_bot.pid
cd ~/email_assistant && nohup python3 bot_server.py > assistant.log 2>&1 &
```

## 8. Set Up Cron Jobs

```bash
crontab -e
```

Paste:
```
# Morning briefing at 8am weekdays (PST)
0 8 * * 1-5    cd ~/email_assistant && python3 morning_briefing.py

# Priority email check every 15 min
*/15 * * * *   cd ~/email_assistant && python3 smart_email_alert.py

# Evening job summary at 6pm weekdays
0 18 * * 1-5   cd ~/email_assistant && python3 -c "from job_tracker import send_daily_summary; send_daily_summary()"

# Stock check at market open (6:30am PST = 9:30am ET) weekdays
30 6 * * 1-5   python3 ~/Akshay/stockspredictor/stock_alerts.py
```

## 9. LinkedIn Session

The first run of any LinkedIn feature will use `linkedin_auth.py` to log in and save a session:

```bash
python3 linkedin_auth.py
```

Session is saved to `linkedin_session.json` and reused on subsequent runs. If it expires, re-run `linkedin_auth.py`.

## Verify Everything Works

```bash
# Check bot is running
ps aux | grep bot_server | grep -v grep

# Watch live logs
tail -f ~/email_assistant/assistant.log

# Quick test — send /help to your bot on Telegram
```
