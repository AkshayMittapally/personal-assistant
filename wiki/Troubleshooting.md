# Troubleshooting

## Google Calendar: `invalid_grant` / Token expired

**Symptom:** Calendar commands fail with `invalid_grant: Token has been expired or revoked`

**Fix:** Re-run the OAuth flow to get a fresh token:
```bash
cd ~/email_assistant && python3 calendar_auth.py
```
Copy the URL it prints → open in browser → sign in → approve. Saves new `token.json` automatically.

---

## Bot shows "already running" but isn't

**Symptom:** Bot exits immediately with "Bot already running (PID XXXX). Exiting."

**Fix:** Delete the stale PID file:
```bash
rm -f /tmp/akshay_bot.pid
```

---

## Telegram: Read timeout errors in logs

**Symptom:** `Error: HTTPSConnectionPool(host='api.telegram.org', port=443): Read timed out.`

**Cause:** Normal network hiccup. The bot's 30s long-poll to Telegram timed out.

**Fix:** No action needed — the bot catches this, sleeps 5s, and retries automatically.

---

## LinkedIn: Login fails or session expired

**Symptom:** LinkedIn automation errors, "element not found", or login page appears

**Fix:** Refresh the LinkedIn session:
```bash
cd ~/email_assistant && python3 linkedin_auth.py
```

**Known quirks:**
- Uses `input[type='email']` and `input[type='password']` at index `.nth(1)` — index 0 is a hidden field
- Uses `domcontentloaded` (not `networkidle`) — LinkedIn's background requests cause `networkidle` to hang

---

## LinkedIn: Job cards not loading

**Symptom:** `/findjobs` runs but sends no jobs

**Cause:** LinkedIn may have changed their HTML structure.

**What to check in `linkedin_apply.py`:**
- Job card links: `a[href*='/jobs/view/']`
- Company name: `.artdeco-entity-lockup__subtitle`

---

## Bot not responding in Telegram group

**Check 1:** Is the bot running?
```bash
ps aux | grep bot_server | grep -v grep
```

**Check 2:** Is privacy mode OFF?
- Open BotFather → `/setprivacy` → select your bot → should say **Disabled**
- If enabled, the bot only sees `/commands`, not regular messages

**Check 3:** Check the logs for errors:
```bash
tail -50 ~/email_assistant/assistant.log
```

---

## `/post` command fails

**Symptom:** "Post failed — check if Share on LinkedIn product is approved"

**Fix:** In your LinkedIn Developer App:
- Go to [linkedin.com/developers](https://www.linkedin.com/developers/apps)
- Select your app → Products tab → request access to **Share on LinkedIn**

---

## Morning briefing not running

**Check cron is active:**
```bash
crontab -l
```

**Check if the script works manually:**
```bash
cd ~/email_assistant && python3 morning_briefing.py
```

**Check cron logs (macOS):**
```bash
log show --predicate 'subsystem == "com.apple.xpc.launchd"' --last 1h | grep cron
```

---

## `409 Conflict` in logs

**Symptom:** `409 Conflict — another instance running, waiting 60s...`

**Cause:** Two instances of the bot are running simultaneously.

**Fix:**
```bash
pkill -f bot_server.py
rm -f /tmp/akshay_bot.pid
# Wait a few seconds, then restart
cd ~/email_assistant && python3 bot_server.py
```
