#!/usr/bin/env python3
"""
Bunty on Slack — the personal assistant, powered by a FREE AI model.

Uses Slack Socket Mode (no public URL / server needed) and a free-tier LLM:
  - Groq   (default) — https://console.groq.com/keys    → GROQ_API_KEY
  - Gemini           — https://aistudio.google.com/apikey → GEMINI_API_KEY

Pick the provider with FREE_AI_PROVIDER=groq|gemini in ~/.env.
If FREE_AI_PROVIDER is unset, whichever key is present is used (Groq first).

Talk to the bot in a DM, or @mention it in a channel. Send any of these words
as the whole message (Slack swallows messages starting with "/", so no slash):
  reset    — clear conversation memory for this channel
  schedule — today's Google Calendar
  mystatus — job application pipeline
  help     — show commands
"""

import re
from collections import defaultdict
from pathlib import Path

import requests
from dotenv import dotenv_values
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from persona import SYSTEM_PROMPT

config = dotenv_values(Path.home() / ".env")

SLACK_BOT_TOKEN   = config.get("SLACK_BOT_TOKEN")    # xoxb-...
SLACK_APP_TOKEN   = config.get("SLACK_APP_TOKEN")    # xapp-... (Socket Mode)
SLACK_ALLOWED_USER = config.get("SLACK_ALLOWED_USER_ID")  # optional: lock bot to your user ID

# Free OpenAI-compatible chat endpoints and their default models
PROVIDERS = {
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "key": config.get("GROQ_API_KEY"),
        "model": config.get("GROQ_MODEL") or "llama-3.3-70b-versatile",
    },
    "gemini": {
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "key": config.get("GEMINI_API_KEY"),
        "model": config.get("GEMINI_MODEL") or "gemini-2.5-flash",
    },
}


def _pick_provider():
    name = (config.get("FREE_AI_PROVIDER") or "").strip().lower()
    if name:
        if name not in PROVIDERS:
            raise SystemExit(f"FREE_AI_PROVIDER must be one of {list(PROVIDERS)}, got '{name}'")
        if not PROVIDERS[name]["key"]:
            raise SystemExit(f"FREE_AI_PROVIDER={name} but its API key is missing in ~/.env")
        return name
    for name, p in PROVIDERS.items():
        if p["key"]:
            return name
    raise SystemExit("No free AI key found — set GROQ_API_KEY or GEMINI_API_KEY in ~/.env")


PROVIDER = _pick_provider()

SLACK_PROMPT = SYSTEM_PROMPT.replace("this is Telegram", "this is Slack") + (
    "\n\nYou are chatting on Slack right now. You do NOT have live tool access here, so for "
    "calendar or job-pipeline questions tell Akshay to send `schedule` or `mystatus`. "
    "Format with Slack mrkdwn (*bold*, _italic_, `code`)."
)

# Per-channel conversation memory (last 20 messages)
history = defaultdict(list)


def ask_free_ai(channel, user_message):
    """Send the conversation to the free-tier model and return its reply."""
    msgs = history[channel]
    msgs.append({"role": "user", "content": user_message})
    del msgs[:-20]

    p = PROVIDERS[PROVIDER]
    resp = requests.post(
        p["url"],
        headers={"Authorization": f"Bearer {p['key']}"},
        json={
            "model": p["model"],
            "messages": [{"role": "system", "content": SLACK_PROMPT}] + msgs,
            "max_tokens": 1024,
        },
        timeout=60,
    )
    if resp.status_code == 429:
        msgs.pop()
        return "⏳ Free-tier rate limit hit — give it a minute and try again."
    resp.raise_for_status()
    reply = resp.json()["choices"][0]["message"]["content"] or "Done."
    msgs.append({"role": "assistant", "content": reply})
    return reply


def handle_command(channel, text):
    """Return a reply for /commands, or None if text isn't a command."""
    cmd = text.strip().lower().lstrip("/!")

    if cmd in ("help", "start"):
        return (
            f"👋 I'm Bunty, running on *{PROVIDER}* ({PROVIDERS[PROVIDER]['model']}) — free tier.\n"
            "Just chat with me, or send:\n"
            "`schedule` — today's calendar\n"
            "`mystatus` — job pipeline\n"
            "`reset` — clear my memory of this chat"
        )
    if cmd == "reset":
        history.pop(channel, None)
        return "🧹 Memory cleared."
    if cmd == "schedule":
        try:
            from calendar_bot import get_calendar_summary
            return get_calendar_summary()
        except Exception as e:
            return f"⚠️ Could not fetch calendar: {e}"
    if cmd == "mystatus":
        try:
            from job_tracker import format_status_report
            return format_status_report()
        except Exception as e:
            return f"⚠️ Error: {e}"
    return None


app = App(token=SLACK_BOT_TOKEN)


def _respond(event, say):
    user = event.get("user")
    if SLACK_ALLOWED_USER and user != SLACK_ALLOWED_USER:
        return
    channel = event["channel"]
    # Strip the "<@BOTID>" mention so the model sees just the question
    text = re.sub(r"<@[A-Z0-9]+>", "", event.get("text") or "").strip()
    if not text:
        return
    # Reply in a thread when mentioned inside a channel thread
    thread_ts = event.get("thread_ts")

    try:
        reply = handle_command(channel, text)
        if reply is None:
            reply = ask_free_ai(channel, text)
    except Exception as e:
        reply = f"⚠️ Error: {e}"
    say(text=reply, thread_ts=thread_ts)
    print(f"[slack] {user}: {text[:60]} → {reply[:60]}")


@app.event("app_mention")
def on_mention(event, say):
    _respond(event, say)


@app.event("message")
def on_message(event, say):
    # Only DMs here — channel messages arrive via app_mention.
    # Skip bot messages and edits/deletes (they carry a subtype).
    if event.get("channel_type") != "im" or event.get("subtype") or event.get("bot_id"):
        return
    _respond(event, say)


if __name__ == "__main__":
    if not SLACK_BOT_TOKEN or not SLACK_APP_TOKEN:
        raise SystemExit("Set SLACK_BOT_TOKEN (xoxb-...) and SLACK_APP_TOKEN (xapp-...) in ~/.env")
    print(f"⚡ Bunty Slack bot running — AI: {PROVIDER} / {PROVIDERS[PROVIDER]['model']}")
    SocketModeHandler(app, SLACK_APP_TOKEN).start()
