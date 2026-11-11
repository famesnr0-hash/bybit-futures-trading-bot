#!/usr/bin/env python3
"""Telegram Reporter & Alert Dispatcher.

Handles:
1. Instant trade entry/exit alerts
2. Hourly automated status & performance summaries
3. Daily trading journal file dispatch
4. Auto-discovery of Chat ID if user sends /start to the bot
"""

import os
import requests
import logging
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("TelegramReporter")

_cached_chat_id = None


def _get_token() -> str:
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def _get_chat_id() -> str:
    global _cached_chat_id
    env_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if env_id:
        return env_id
    if _cached_chat_id:
        return _cached_chat_id

    # Try auto-discovery via getUpdates if user sent /start
    token = _get_token()
    if not token or "your_" in token:
        return ""
    try:
        resp = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=8)
        if resp.status_code == 200:
            data = resp.json()
            results = data.get("result", [])
            for item in reversed(results):
                msg = item.get("message") or item.get("my_chat_member") or {}
                chat = msg.get("chat", {})
                if chat.get("id"):
                    _cached_chat_id = str(chat["id"])
                    logger.info(f"Auto-discovered Telegram Chat ID: {_cached_chat_id}")
                    return _cached_chat_id
    except Exception as e:
        logger.debug(f"Chat ID auto-discovery failed: {e}")
    return ""


def is_configured() -> bool:
    """Checks if Telegram token is set (and chat_id is known or discoverable)."""
    token = _get_token()
    return bool(token and "your_" not in token and _get_chat_id())


def send_message(text: str, parse_mode: str = "HTML") -> bool:
    """Sends a text message to Telegram."""
    token = _get_token()
    chat_id = _get_chat_id()
    if not token or not chat_id:
        logger.debug("Telegram token or chat_id missing. Skipping alert.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=10)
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


def send_hourly_report(balance: float, drawdown_pct: float, open_positions: list = None, daily_pnl: float = 0.0, ai_insight: str = ""):
    """Sends hourly heartbeat & status summary with optional Gemini AI insights."""
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    pos_text = "None (Flat)"
    if open_positions:
        pos_lines = [
            f"• {p.get('symbol')}: {p.get('side')} (Size: {p.get('size')}, PnL: {p.get('unrealisedPnl')})"
            for p in open_positions
        ]
        pos_text = "\n".join(pos_lines)

    status_emoji = "🟢 HEALTHY" if drawdown_pct < 4.0 else "⚠️ ELEVATED RISK"

    ai_block = f"\n<b>🤖 Gemini AI Insight:</b>\n<i>{ai_insight}</i>\n" if ai_insight else ""

    text = (
        f"<b>📊 BYBIT AUTONOMOUS BOT — HOURLY REPORT</b>\n"
        f"<i>Time: {now_str}</i>\n\n"
        f"<b>Status:</b> {status_emoji}\n"
        f"<b>Wallet Balance:</b> <code>${balance:,.2f} USDT</code>\n"
        f"<b>Daily Drawdown:</b> <code>{drawdown_pct:.2f}%</code>\n"
        f"<b>Today's Net PnL:</b> <code>{daily_pnl:+,.2f} USDT</code>\n\n"
        f"<b>Open Positions:</b>\n{pos_text}\n"
        f"{ai_block}"
    )
    return send_message(text)


def send_journal_document(file_path: str, caption: str = "Daily Trading Journal"):
    """Sends the trading_journal.csv file directly to the chat."""
    token = _get_token()
    chat_id = _get_chat_id()
    if not token or not chat_id or not os.path.exists(file_path):
        return False

    url = f"https://api.telegram.org/bot{token}/sendDocument"
    try:
        with open(file_path, "rb") as f:
            files = {"document": f}
            data = {"chat_id": chat_id, "caption": caption}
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
        print("Telegram Bot Token set, waiting for user to send /start to @bybit_futurestrading_bot or set TELEGRAM_CHAT_ID.")
