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
    """Call Groq API for ultra-fast commentary."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return ""
    
    model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
    url = "https://api.groq.com/openai/v1/chat/completions"
    
    prompt = (
        f"You are an expert quantitative crypto and gold market analyst. "
        f"Current prices: BTC: ${btc_price:,.1f}, ETH: ${eth_price:,.1f}, Gold (XAU): ${xau_price:,.1f}. "
        f"Provide a 2-sentence crisp macro and price-action insight in English. No markdown headers, just the sentences."
    )
    
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 250,
        "temperature": 0.4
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
    """Call Google Gemini API for market commentary."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return ""
        
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    prompt = (
        f"You are an expert crypto and commodities quantitative analyst. "
        f"Current prices: BTC: ${btc_price:,.1f}, ETH: ${eth_price:,.1f}, Gold (XAU): ${xau_price:,.1f}. "
        f"Provide a 2-sentence crisp macro and price-action insight in English. No markdown headers, just the sentences."
    )

    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 100, "temperature": 0.4}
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


if __name__ == "__main__":
    print("Testing AI Market Analyst...")
    insight = get_ai_market_commentary(btc_price=89000, eth_price=3200, xau_price=2650)
    print("AI Insight:", insight)

