#!/usr/bin/env python3
"""Gemini AI Market Analyst for Telegram & Dashboard.

Generates concise, natural-language technical market commentary using
Google Gemini API (gemini-3.5-flash-lite / gemini-3.8-flash).
"""

import os
import json
import logging
import urllib.request
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("GeminiAnalyst")


def get_ai_market_commentary(btc_price: float = 0, eth_price: float = 0, xau_price: float = 0) -> str:
    """Generates a concise 2-line AI market analysis."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    if not api_key:
        return ""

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
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            res = json.loads(r.read().decode())
            text = res["candidates"][0]["content"]["parts"][0]["text"].strip()
            return text
    except Exception as e:
        logger.debug(f"Gemini AI analysis skipped: {e}")
        return ""


if __name__ == "__main__":
    print("Testing Gemini AI Market Analyst...")
    insight = get_ai_market_commentary(btc_price=74300, eth_price=2080, xau_price=3990)
    print("AI Insight:", insight)
