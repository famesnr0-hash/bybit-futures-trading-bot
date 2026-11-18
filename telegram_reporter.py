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


def send_hourly_report(
    balance: float,
    drawdown_pct: float = 0.0,
    open_positions: list = None,
    daily_pnl: float = 0.0,
    ai_insight: str = "",
    equity: float = None,
    closed_trades_today: list = None,
    recent_closed: list = None,
    peak_equity: float = 1212.71
):
    """Sends comprehensive, transparent hourly report with closed trades, real peak drawdown, and live positions."""
    if equity is None:
        equity = balance
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # Real Drawdown from Peak Equity (High-Water Mark)
    peak_dd_usd = equity - peak_equity
    peak_dd_pct = (peak_dd_usd / peak_equity) * 100 if peak_equity > 0 else 0.0

    if peak_dd_pct <= -15.0:
        status_txt = "⚠️ DRAWDOWN RECOVERY MODE (Path 1 Lockdown)"
    elif peak_dd_pct <= -5.0:
        status_txt = "🟡 CAUTION / REBUILDING"
    else:
        status_txt = "🟢 STABLE / NOMINAL"

    # Closed Trades Summary Today
    closed_today = closed_trades_today or []
    total_trades_today = len(closed_today)
    wins_today = sum(1 for t in closed_today if float(t.get("closedPnl", 0)) > 0)
    losses_today = sum(1 for t in closed_today if float(t.get("closedPnl", 0)) <= 0)
    win_rate = (wins_today / total_trades_today * 100) if total_trades_today > 0 else 0.0

    # Recent Closed Trades List (up to 5)
    trades_sample = recent_closed or closed_today
    if trades_sample:
        trade_lines = []
        for t in trades_sample[:5]:
            sym = t.get("symbol", "")
            pnl = float(t.get("closedPnl", 0))
            side = t.get("side", "").upper()
            icon = "🟢 TP" if pnl > 0 else "🔴 SL"
            trade_lines.append(f"• {sym} ({side}): <code>{pnl:+,.2f} USDT</code> [{icon}]")
        closed_trades_txt = "\n".join(trade_lines)
    else:
        closed_trades_txt = "• No closed trades yet"

    # Active Open Positions
    if open_positions:
        pos_lines = []
        for p in open_positions:
            sym = p.get('symbol', '')
            side = p.get('side', '')
            size = p.get('size', '')
            upnl = float(p.get('unrealisedPnl', 0.0))
            entry = p.get('avgPrice') or p.get('entryPrice') or ''
            mark = p.get('markPrice') or ''
            icon = "🟢" if upnl >= 0 else "🔴"
            price_info = f" @ ${float(entry):,.2f}" if entry else ""
            pos_lines.append(f"• {sym} ({side} {size}{price_info}): <code>{upnl:+,.2f} USDT</code> {icon}")
        pos_text = "\n".join(pos_lines)
    else:
        pos_text = "• None (Searching for high-confluence setups)"

    ai_block = ""
    # Filter out empty or error insight
    if ai_insight and "feed failure" not in ai_insight.lower() and "zero" not in ai_insight.lower():
        ai_block = f"\n<b>🤖 Market Context (AI):</b>\n<i>{ai_insight}</i>\n"

    text = (
        f"<b>📊 BYBIT AUTONOMOUS BOT — HOURLY REPORT</b>\n"
        f"<i>Time: {now_str}</i>\n\n"
        f"<b>Status:</b> {status_txt}\n"
        f"💰 <b>Total Equity:</b> <code>${equity:,.2f} USDT</code>\n"
        f"💼 <b>Wallet Balance:</b> <code>${balance:,.2f} USDT</code>\n"
        f"⛰️ <b>Peak Equity (HWM):</b> <code>${peak_equity:,.2f} USDT</code>\n"
        f"📉 <b>Drawdown from Peak:</b> <code>{peak_dd_pct:.2f}% ({peak_dd_usd:+,.2f} USDT)</code>\n"
        f"📅 <b>Today Realized PnL:</b> <code>{daily_pnl:+,.2f} USDT</code>\n\n"
        f"<b>📋 Today's Trades ({total_trades_today}):</b>\n"
        f"• Wins: {wins_today} | Losses: {losses_today} (Win Rate: {win_rate:.1f}%)\n\n"
        f"<b>🏁 Recent Closed Trades:</b>\n{closed_trades_txt}\n\n"
        f"<b>⚡ Open Positions ({len(open_positions) if open_positions else 0}):</b>\n{pos_text}\n"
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
