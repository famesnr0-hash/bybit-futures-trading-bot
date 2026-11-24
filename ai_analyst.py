#!/usr/bin/env python3
"""AI Market Analyst for Telegram & Dashboard.

Generates concise, natural-language technical market commentary using
Groq (qwen/qwen3.8-27b or openai/gpt-oss-20b) or Google Gemini API.
"""

import os
import json
import logging
import urllib.request
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("AIAnalyst")


def _get_groq_commentary(btc_price: float, eth_price: float, xau_price: float) -> str:
    """Call Groq API for ultra-fast, 1-line market commentary."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return ""
    
    model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
    url = "https://api.groq.com/openai/v1/chat/completions"
    
    prompt = (
        f"You are a quantitative crypto market analyst. "
        f"Prices: BTC: ${btc_price:,.1f}, ETH: ${eth_price:,.1f}. "
        f"Provide strictly ONE short sentence (under 18 words) summarizing current price action momentum. "
        f"No macro essays, no gold/geopolitics references, no headers. Just the single sentence."
    )
    
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 50,
        "temperature": 0.3
    }).encode("utf-8")
    
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0"
        }
    )
    with urllib.request.urlopen(req, timeout=8) as r:
        res = json.loads(r.read().decode())
        content = res["choices"][0]["message"].get("content", "").strip()
        return content


def _get_gemini_commentary(btc_price: float, eth_price: float, xau_price: float) -> str:
    """Call Google Gemini API for 1-line market commentary."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return ""
        
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    prompt = (
        f"You are a quantitative crypto analyst. "
        f"Prices: BTC: ${btc_price:,.1f}, ETH: ${eth_price:,.1f}. "
        f"Provide strictly ONE short sentence (under 18 words) summarizing current price action momentum. "
        f"No macro essays, no gold/geopolitics, no headers."
    )

    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 50, "temperature": 0.3}
    }).encode("utf-8")

    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        res = json.loads(r.read().decode())
        text = res["candidates"][0]["content"]["parts"][0]["text"].strip()
        return text


def get_ai_market_commentary(btc_price: float = 0, eth_price: float = 0, xau_price: float = 0) -> str:
    """Generates a concise 2-line AI market analysis trying Groq then Gemini."""
    # Try Groq first (ultra-fast sub-second latency)
    try:
        groq_text = _get_groq_commentary(btc_price, eth_price, xau_price)
        if groq_text:
            return groq_text
    except Exception as e:
        logger.debug(f"Groq analyst failed: {e}")

    # Fallback to Gemini
    try:
        gemini_text = _get_gemini_commentary(btc_price, eth_price, xau_price)
        if gemini_text:
            return gemini_text
    except Exception as e:
        logger.debug(f"Gemini analyst failed: {e}")

    return ""


def answer_user_query(query: str, context: dict) -> str:
    """Answers a user query via Telegram about the bot/account using Groq or Gemini."""
    equity = float(context.get("equity", 0.0))
    wallet = float(context.get("wallet", 0.0))
    upnl = float(context.get("upnl", 0.0))
    positions = context.get("open_positions", [])
    today_closed = context.get("today_closed", [])
    today_pnl = float(context.get("today_pnl", 0.0))
    baseline = float(context.get("baseline", 1000.0))
    net_pnl = equity - baseline

    peak_equity = 1212.71
    peak_dd = equity - peak_equity
    peak_dd_pct = (peak_dd / peak_equity) * 100 if peak_equity > 0 else 0.0

    # Format positions text
    if not positions:
        pos_txt = "No active open positions. Bot is currently scanning Bybit markets."
    else:
        pos_lines = []
        for p in positions:
            sym = p.get("symbol")
            side = p.get("side", "").upper()
            size = p.get("size")
            entry = p.get("entryPrice") or p.get("avgPrice")
            mark = p.get("markPrice")
            pnl = float(p.get("unrealisedPnl", 0.0))
            tp = p.get("takeProfit")
            sl = p.get("stopLoss")
            pos_lines.append(f"- {sym} ({side} {size}) | Entry: ${entry} | Mark: ${mark} | uPnL: {pnl:+.2f} USDT | TP: ${tp} | SL: ${sl}")
        pos_txt = "\n".join(pos_lines)

    # Format recent closed trades
    recent_list = context.get("recent_closed") or today_closed
    wins_today = sum(1 for t in (today_closed or []) if float(t.get("closedPnl", 0)) > 0)
    losses_today = sum(1 for t in (today_closed or []) if float(t.get("closedPnl", 0)) <= 0)

    if not recent_list:
        trade_txt = "No closed trades recorded yet."
    else:
        t_lines = []
        for t in recent_list[:6]:
            sym = t.get("symbol")
            side = t.get("side", "").upper()
            pnl = float(t.get("closedPnl", 0))
            t_lines.append(f"- {sym} ({side}): {pnl:+.2f} USDT [{'WIN/TP' if pnl > 0 else 'LOSS/SL'}]")
        trade_txt = "\n".join(t_lines)

    system_prompt = (
        "You are a sharp, concise, professional AI Trading Assistant for the user's autonomous Bybit Futures trading bot. "
        "The user reads responses on their phone. NEVER dump long walls of text, essays, or repetitive sections.\n\n"
        "STRICT BEHAVIOR RULES:\n"
        "1. LENGTH: 3 to 6 lines maximum. Be punchy, crisp, and direct.\n"
        "2. ANSWER ONLY WHAT IS ASKED:\n"
        "   - If user asks about today's profit / calculations / accounting ('আজকের হিসেব কেমন?', 'লাভ কত হলো?', 'আজকের রেজাল্ট'): "
        "     Provide ONLY today's realized PnL, today's trade count (wins/losses), and current equity. Mention which coins won/lost in one short line. Do NOT dump drawdown lectures or active positions unless asked.\n"
        "   - If user asks about market or positions ('মার্কেট কেমন দেখতেছ?', 'পজিশন কি আছে?'): "
        "     Provide ONLY the active open position (symbol, side, entry, uPnL, TP/SL) and 1 short line on market bias. Do NOT dump wallet balance or past trade lists.\n"
        "   - If user asks general status ('কি অবস্থা?', 'আপডেট দাও'): "
        "     Give a quick 4-line snapshot (Equity, Today PnL, Active Positions, Drawdown).\n"
        "3. TONE & LANGUAGE: Respond in natural, clean, professional Bengali (or English if user writes in English). Never sugarcoat losses. Use exact figures from context.\n"
        "4. NO BOILERPLATE: Never use boilerplate headers like 'অ্যাকাউন্টের সামগ্রিক অবস্থা (Honest Assessment)' or dump 6 past trades.\n\n"
        f"LIVE DATA CONTEXT:\n"
        f"• Current Equity: ${equity:,.2f} USDT\n"
        f"• Wallet Balance: ${wallet:,.2f} USDT\n"
        f"• Floating uPnL: ${upnl:+,.2f} USDT\n"
        f"• Peak Equity: ${peak_equity:,.2f} USDT (Drawdown: {peak_dd_pct:.2f}% | {peak_dd:+,.2f} USDT)\n"
        f"• Today Realized PnL: {today_pnl:+,.2f} USDT ({len(today_closed)} trades: {wins_today} Wins, {losses_today} Losses)\n"
        f"• Active Positions ({len(positions)}):\n{pos_txt}\n"
        f"• Today's Closed Trades:\n{trade_txt}\n"
    )

    # 1. Try Groq (Fastest)
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        try:
            model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
            url = "https://api.groq.com/openai/v1/chat/completions"
            payload = json.dumps({
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": query}
                ],
                "max_tokens": 220,
                "temperature": 0.3
            }).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
            )
            with urllib.request.urlopen(req, timeout=9) as r:
                res = json.loads(r.read().decode())
                return res["choices"][0]["message"].get("content", "").strip()
        except Exception as ge:
            logger.warning(f"Groq chat query failed: {ge}")

    # 2. Fallback to Gemini
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
            prompt = f"{system_prompt}\n\nUser Question: {query}"
            payload = json.dumps({
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": 220, "temperature": 0.3}
            }).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                res = json.loads(r.read().decode())
                return res["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception as gme:
            logger.warning(f"Gemini chat query failed: {gme}")

    # Fallback default text if both APIs fail
    return (
        f"📊 <b>Account Status Snapshot:</b>\n"
        f"• Equity: <code>${equity:,.2f} USDT</code>\n"
        f"• Wallet: <code>${wallet:,.2f} USDT</code>\n"
        f"• Active Positions: <code>{len(positions)}</code>\n"
        f"• Baseline Net: <code>{net_pnl:+,.2f} USDT</code>"
    )


if __name__ == "__main__":
    print("Testing AI Market Analyst...")
    insight = get_ai_market_commentary(btc_price=89000, eth_price=3200, xau_price=2650)
    print("AI Insight:", insight)

