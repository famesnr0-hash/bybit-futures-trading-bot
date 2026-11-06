#!/usr/bin/env python3
"""Telegram Reporter & Alert Dispatcher.

Handles:
1. Instant trade entry/exit alerts
2. Hourly automated status & performance summaries
3. Daily trading journal file dispatch
"""

import os
import requests
import logging
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("TelegramReporter")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()


def is_configured() -> bool:
    """Checks if Telegram credentials are set."""
    return bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID and "your_" not in TELEGRAM_BOT_TOKEN)


def send_message(text: str, parse_mode: str = "HTML") -> bool:
    """Sends a text message to Telegram."""
    if not is_configured():
        logger.debug("Telegram not configured. Skipping alert.")
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": True
    }
    try:
        resp = requests.post(url, json=payload, timeout=8)
        return resp.status_code == 200
    except Exception as e:
        logger.error(f"Failed to send Telegram message: {e}")
        return False


def send_trade_alert(symbol: str, side: str, entry_price: float, sl: float, tp: float, qty: float, reason: str = ""):
    """Sends an instant alert when a trade is executed."""
    side_emoji = "🟢 BUY (LONG)" if side.upper() in ("BUY", "LONG") else "🔴 SELL (SHORT)"
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    text = (
        f"<b>🚨 NEW TRADE EXECUTED</b>\n\n"
        f"<b>Symbol:</b> #{symbol.upper()}\n"
        f"<b>Action:</b> {side_emoji}\n"
        f"<b>Entry Price:</b> <code>${entry_price:,.2f}</code>\n"
        f"<b>Stop Loss:</b> <code>${sl:,.2f}</code>\n"
        f"<b>Take Profit:</b> <code>${tp:,.2f}</code>\n"
        f"<b>Quantity:</b> <code>{qty}</code>\n"
        f"<b>Signal Reason:</b> <i>{reason}</i>\n"
        f"<b>Timestamp:</b> {now_str}\n"
    )
    return send_message(text)


def send_hourly_report(balance: float, drawdown_pct: float, open_positions: list = None, daily_pnl: float = 0.0):
    """Sends hourly heartbeat & status summary."""
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    pos_text = "None (Flat)"
    if open_positions:
        pos_lines = [f"• {p.get('symbol')}: {p.get('side')} (Size: {p.get('size')}, PnL: {p.get('unrealisedPnl')})" for p in open_positions]
        pos_text = "\n".join(pos_lines)

    status_emoji = "🟢 HEALTHY" if drawdown_pct < 4.0 else "⚠️ ELEVATED RISK"

    text = (
        f"<b>📊 BYBIT AUTONOMOUS BOT — HOURLY REPORT</b>\n"
        f"<i>Time: {now_str}</i>\n\n"
        f"<b>Status:</b> {status_emoji}\n"
        f"<b>Wallet Balance:</b> <code>${balance:,.2f} USDT</code>\n"
        f"<b>Daily Drawdown:</b> <code>{drawdown_pct:.2f}%</code>\n"
        f"<b>Today's Net PnL:</b> <code>{daily_pnl:+,.2f} USDT</code>\n\n"
        f"<b>Open Positions:</b>\n{pos_text}\n"
    )
    return send_message(text)


def send_journal_document(file_path: str, caption: str = "Daily Trading Journal"):
    """Sends the trading_journal.csv file directly to the chat."""
    if not is_configured() or not os.path.exists(file_path):
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendDocument"
    try:
        with open(file_path, "rb") as f:
            files = {"document": f}
            data = {"chat_id": TELEGRAM_CHAT_ID, "caption": caption}
            resp = requests.post(url, data=data, files=files, timeout=15)
            return resp.status_code == 200
    except Exception as e:
        logger.error(f"Failed to send journal document: {e}")
        return False


if __name__ == "__main__":
    if is_configured():
        print("Testing Telegram connection...")
        success = send_message("🤖 <b>Bybit Autonomous Trading Bot</b> connected successfully to Telegram!")
        print("Result:", "Sent!" if success else "Failed to send.")
    else:
        print("Telegram Bot Token / Chat ID not configured in .env yet.")
