#!/usr/bin/env python3
"""
Daily Portfolio Review — runs at 8 AM PT weekdays via cron.
Fetches live prices + news, analyzes with Claude, sends to Telegram Stocks topic.

Cron: 0 8 * * 1-5  cd ~/email_assistant && python3 portfolio_review.py

Update POSITIONS and BTC_* constants whenever you trade.
"""

import yfinance as yf
import anthropic
from datetime import datetime
from pathlib import Path
from dotenv import dotenv_values

config = dotenv_values(Path.home() / ".env")
ANTHROPIC_KEY = config.get("ANTHROPIC_API_KEY")

# ── Update these whenever you buy or sell ────────────────────────────────────
POSITIONS = [
    {"symbol": "MSFT",  "shares": 0.7892,  "avg_cost": 363.70},
    {"symbol": "META",  "shares": 0.8066,  "avg_cost": 557.83},
    {"symbol": "NVDA",  "shares": 1.8633,  "avg_cost": 198.13},
    {"symbol": "GOOGL", "shares": 7.3357,  "avg_cost": 340.80},
    {"symbol": "PLTR",  "shares": 16.9405, "avg_cost": 118.06},
    {"symbol": "BOTZ",  "shares": 3.6702,  "avg_cost": 40.87},
    {"symbol": "URA",   "shares": 1.8167,  "avg_cost": 55.05},
    {"symbol": "NOK",   "shares": 0.7616,  "avg_cost": 13.03},
]

BTC_AVG_COST = 74000.0    # your average buy price per BTC
BTC_INVESTED = 12388.0    # total USD you put into BTC
BTC_QUANTITY = BTC_INVESTED / BTC_AVG_COST  # ~0.1674 BTC


def fetch_equity_data():
    """Fetch price, prev close, and top news headlines for each position."""
    data = {}
    for pos in POSITIONS:
        sym = pos["symbol"]
        try:
            t  = yf.Ticker(sym)
            fi = t.fast_info
            price = fi.get("lastPrice") or fi.get("regularMarketPrice")
            prev  = fi.get("previousClose") or fi.get("regularMarketPreviousClose")

            headlines = []
            for article in (t.news or [])[:5]:
                # yfinance news structure varies by version
                title = (
                    article.get("title") or
                    article.get("content", {}).get("title") or ""
                )
                if title:
                    headlines.append(title)
                if len(headlines) == 3:
                    break

            data[sym] = {"price": price, "prev": prev, "news": headlines}
        except Exception as e:
            print(f"  ⚠️  {sym}: {e}")
            data[sym] = {"price": None, "prev": None, "news": []}
    return data


def fetch_btc_price():
    try:
        fi = yf.Ticker("BTC-USD").fast_info
        return fi.get("lastPrice") or fi.get("regularMarketPrice")
    except Exception:
        return None


def analyze_with_claude(equity_data, btc_price):
    """Ask Claude to assess portfolio and suggest actions based on prices + news."""
    perf_lines = []
    total_value = total_cost = 0.0

    for pos in POSITIONS:
        sym   = pos["symbol"]
        d     = equity_data.get(sym, {})
        price = d.get("price")
        prev  = d.get("prev")
        if not price:
            continue
        value   = pos["shares"] * price
        cost    = pos["shares"] * pos["avg_cost"]
        pnl_pct = (price - pos["avg_cost"]) / pos["avg_cost"] * 100
        day_chg = (price - prev) / prev * 100 if prev else 0
        total_value += value
        total_cost  += cost
        perf_lines.append(
            f"{sym}: ${price:.2f}  {day_chg:+.1f}% today  {pnl_pct:+.1f}% overall"
        )

    if btc_price:
        btc_value   = BTC_QUANTITY * btc_price
        btc_pnl_pct = (btc_price - BTC_AVG_COST) / BTC_AVG_COST * 100
        total_value += btc_value
        perf_lines.append(
            f"BTC: ${btc_price:,.0f}  {btc_pnl_pct:+.1f}% vs avg ${BTC_AVG_COST:,.0f}  "
            f"(invested ${BTC_INVESTED:,.0f}, now ${btc_value:,.0f})"
        )

    equity_pnl_pct = (total_value - total_cost) / total_cost * 100 if total_cost else 0
    perf_lines.append(f"\nEquity P&L: {equity_pnl_pct:+.1f}% overall | Total portfolio: ${total_value:,.0f}")

    news_lines = []
    for pos in POSITIONS:
        sym = pos["symbol"]
        headlines = equity_data.get(sym, {}).get("news", [])
        if headlines:
            news_lines.append(f"{sym}: " + " | ".join(headlines))

    portfolio_text = "\n".join(perf_lines)
    news_text = "\n".join(news_lines) if news_lines else "No news fetched."

    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    prompt = f"""You are reviewing Akshay's personal investment portfolio. Be concise and actionable.

PORTFOLIO DATA:
{portfolio_text}

TODAY'S NEWS HEADLINES:
{news_text}

Context: Akshay is a software engineer in LA. His portfolio is 88% crypto (BTC) and 12% equities
(heavy AI/tech: NVDA, META, MSFT, GOOGL, PLTR). He also has small speculative positions in BOTZ,
URA, and NOK.

Respond in this format (use emojis, stay under 220 words):

📊 *Overview*
[1-2 sentences on overall portfolio health and today's market]

🔴 *Consider Selling / Watch Closely*
[list only real concerns — if nothing alarming, say "Nothing urgent"]

🟢 *Consider Adding / Opportunities*
[1-2 specific ideas based on today's news and price action]

💡 *Key Insight Today*
[one actionable market observation]"""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=600,
        messages=[{"role": "user", "content": prompt}]
    )
    return response.content[0].text.strip()


def build_message(equity_data, btc_price, analysis):
    now   = datetime.now().strftime("%a %b %d, %Y  %I:%M %p")
    lines = [f"📊 *Daily Portfolio Review*\n_{now}_\n"]

    total_value = total_cost = 0.0

    for pos in POSITIONS:
        sym   = pos["symbol"]
        d     = equity_data.get(sym, {})
        price = d.get("price")
        prev  = d.get("prev")
        if price:
            value   = pos["shares"] * price
            cost    = pos["shares"] * pos["avg_cost"]
            pnl_pct = (price - pos["avg_cost"]) / pos["avg_cost"] * 100
            day_chg = (price - prev) / prev * 100 if prev else 0
            total_value += value
            total_cost  += cost
            trend = "📈" if day_chg >= 0 else "📉"
            dot   = "🟢" if pnl_pct >= 0 else "🔴"
            lines.append(
                f"{trend} *{sym}*  ${price:.2f}  "
                f"({day_chg:+.1f}% today  {dot} {pnl_pct:+.1f}% total)  ${value:.0f}"
            )
        else:
            lines.append(f"⚠️ *{sym}* — no data")

    if btc_price:
        btc_value   = BTC_QUANTITY * btc_price
        btc_pnl_pct = (btc_price - BTC_AVG_COST) / BTC_AVG_COST * 100
        dot = "🟢" if btc_pnl_pct >= 0 else "🔴"
        lines.append(
            f"₿ *BTC*  ${btc_price:,.0f}  "
            f"({dot} {btc_pnl_pct:+.1f}% vs avg)  ${btc_value:,.0f}"
        )
        total_value += btc_value

    if total_cost > 0:
        equity_pnl = total_value - total_cost
        equity_pnl_pct = equity_pnl / total_cost * 100
        dot = "🟢" if equity_pnl >= 0 else "🔴"
        lines.append(
            f"\n{dot} *Total Portfolio*: ${total_value:,.0f}  "
            f"(equity P&L: ${equity_pnl:+,.0f} / {equity_pnl_pct:+.1f}%)"
        )

    lines.append(f"\n─────────────────\n{analysis}")
    return "\n".join(lines)


def run():
    print(f"[{datetime.now().strftime('%H:%M')}] Running daily portfolio review...")

    equity_data = fetch_equity_data()
    btc_price   = fetch_btc_price()

    print("  Analyzing with Claude...")
    analysis = analyze_with_claude(equity_data, btc_price)

    message = build_message(equity_data, btc_price, analysis)

    # Telegram 4096-char limit — trim analysis if needed
    if len(message) > 4000:
        message = message[:3950] + "\n\n_[trimmed]_"

    from telegram_topics import send_stocks
    send_stocks(message)
    print("✅ Portfolio review sent to Telegram Stocks topic.")


if __name__ == "__main__":
    run()
