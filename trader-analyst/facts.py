#!/usr/bin/env python3
"""Technical Market Analyst for Bybit Futures.

Replaces legacy SEC 10-K/8-K earnings scraper with:
  1. Support & Resistance Pivot Points (Classic & Fibonacci: P, R1, R2, R3, S1, S2, S3).
  2. ATR Volatility Regime (Low Volatility Squeeze, Normal, High Volatility Expansion).
  3. 24h High/Low Ranges & Price Position relative to key levels.
"""

import os
import sys
import argparse
import json
import logging
import pandas as pd
import ta
from dotenv import load_dotenv

# Try importing pybit
try:
    from pybit.unified_trading import HTTP
except ImportError:
    HTTP = None

logger = logging.getLogger("BybitAnalyst")


class BybitMarketAnalyst:
    """Analyzes price structure, volatility regimes, and key support/resistance levels."""

    def __init__(self, testnet=True, demo=False):
        load_dotenv()
        testnet_env = os.getenv("BYBIT_TESTNET", "True").strip().lower() in ("true", "1", "yes")
        demo_env = os.getenv("BYBIT_DEMO", "False").strip().lower() in ("true", "1", "yes")

        self.testnet = testnet if testnet is not None else testnet_env
        self.demo = demo if demo is not None else demo_env
        if self.demo:
            self.testnet = False

        if HTTP is None:
            raise RuntimeError("pybit is not installed. Run 'pip install pybit'")

        self.session = HTTP(testnet=self.testnet, demo=self.demo)

    def calculate_pivots(self, high: float, low: float, close: float) -> dict:
        """Calculates Classic and Fibonacci Pivot Support and Resistance levels."""
        p = (high + low + close) / 3.0
        range_hl = high - low

        # Classic Pivots
        r1 = (2 * p) - low
        s1 = (2 * p) - high
        r2 = p + range_hl
        s2 = p - range_hl
        r3 = high + 2 * (p - low)
        s3 = low - 2 * (high - p)

        # Fibonacci Pivots
        fib_r1 = p + (0.382 * range_hl)
        fib_r2 = p + (0.618 * range_hl)
        fib_r3 = p + (1.000 * range_hl)
        fib_s1 = p - (0.382 * range_hl)
        fib_s2 = p - (0.618 * range_hl)
        fib_s3 = p - (1.000 * range_hl)

        return {
            "pivot": round(p, 2),
            "classic": {
                "r3": round(r3, 2), "r2": round(r2, 2), "r1": round(r1, 2),
                "s1": round(s1, 2), "s2": round(s2, 2), "s3": round(s3, 2)
            },
            "fibonacci": {
                "r3": round(fib_r3, 2), "r2": round(fib_r2, 2), "r1": round(fib_r1, 2),
                "s1": round(fib_s1, 2), "s2": round(fib_s2, 2), "s3": round(fib_s3, 2)
            }
        }

    def analyze_symbol(self, symbol: str) -> dict:
        """Fetches market data and generates technical analysis metrics."""
        symbol = symbol.upper()
        # Fetch 24h ticker info
        ticker_resp = self.session.get_tickers(category="linear", symbol=symbol)
        if ticker_resp.get("retCode") != 0 or not ticker_resp["result"]["list"]:
            raise RuntimeError(f"Ticker query failed for {symbol}: {ticker_resp.get('retMsg')}")

        t = ticker_resp["result"]["list"][0]
        last_price = float(t.get("lastPrice") or 0.0)
        high_24h = float(t.get("highPrice24h") or 0.0)
        low_24h = float(t.get("lowPrice24h") or 0.0)
        prev_price_24h = float(t.get("prevPrice24h") or 0.0)
        volume_24h = float(t.get("volume24h") or 0.0)
        turnover_24h = float(t.get("turnover24h") or 0.0)

        # Fetch daily candle for yesterday's high, low, close pivots
        kline_resp = self.session.get_kline(category="linear", symbol=symbol, interval="D", limit=5)
        if kline_resp.get("retCode") == 0 and len(kline_resp["result"]["list"]) >= 2:
            prev_day = kline_resp["result"]["list"][1]  # index 1 is previous completed day
            ref_high = float(prev_day[2])
            ref_low = float(prev_day[3])
            ref_close = float(prev_day[4])
        else:
            ref_high, ref_low, ref_close = high_24h, low_24h, last_price

        pivots = self.calculate_pivots(ref_high, ref_low, ref_close)

        # Fetch 15m candles for ATR volatility regime
        kline_15m = self.session.get_kline(category="linear", symbol=symbol, interval="15", limit=50)
        volatility_regime = "NORMAL"
        atr_15m = 0.0
        if kline_15m.get("retCode") == 0 and kline_15m["result"]["list"]:
            df = pd.DataFrame(kline_15m["result"]["list"], columns=["start", "open", "high", "low", "close", "vol", "turnover"])
            df = df.iloc[::-1].reset_index(drop=True)
            for c in ["open", "high", "low", "close"]:
                df[c] = df[c].astype(float)
            atr_series = ta.volatility.AverageTrueRange(df["high"], df["low"], df["close"], window=14).average_true_range()
            atr_15m = float(atr_series.iloc[-1])
            avg_atr = float(atr_series.mean())
            if atr_15m > 1.35 * avg_atr:
                volatility_regime = "HIGH_EXPANSION"
            elif atr_15m < 0.70 * avg_atr:
                volatility_regime = "LOW_COMPRESSION_SQUEEZE"

        # Position within 24h range
        range_24h = high_24h - low_24h
        pct_in_range = ((last_price - low_24h) / range_24h) * 100 if range_24h > 0 else 50.0

        return {
            "symbol": symbol,
            "last_price": last_price,
            "high_24h": high_24h,
            "low_24h": low_24h,
            "range_24h": round(range_24h, 2),
            "pct_in_range": round(pct_in_range, 1),
            "price_change_24h_pct": round(((last_price - prev_price_24h) / prev_price_24h) * 100, 2) if prev_price_24h else 0.0,
            "volume_24h": round(volume_24h, 2),
            "turnover_24h": round(turnover_24h, 2),
            "atr_15m": round(atr_15m, 2),
            "volatility_regime": volatility_regime,
            "pivots": pivots
        }


# -------------------------------- CLI Commands --------------------------------

def main():
    parser = argparse.ArgumentParser(description="Bybit Futures Market Analyst")
    parser.add_argument("--symbols", default="BTCUSDT,ETHUSDT,XAUUSDT", help="Comma-separated symbols")
    parser.add_argument("--write", action="store_true", help="Save to trader/analyst.json")
    args = parser.parse_args()

    analyst = BybitMarketAnalyst()
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    results = {}
    for s in symbols:
        try:
            results[s] = analyst.analyze_symbol(s)
        except Exception as e:
            results[s] = {"error": str(e)}

    print(json.dumps(results, indent=2))

    if args.write:
        os.makedirs("trader", exist_ok=True)
        out_file = os.path.join("trader", "analyst.json")
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
        print(f"[+] Saved analyst metrics to {out_file}")


if __name__ == "__main__":
    main()
