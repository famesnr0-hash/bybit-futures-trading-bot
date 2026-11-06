#!/usr/bin/env python3
"""Crypto & Macro Market Volatility Alerts for Bybit Futures.

Replaces legacy SEC 8-K corporate filing monitor with live derivatives alerts:
  1. Price Spike / Flash Dump Alerts (> 1.5% in 15m).
  2. Volume Surge Alerts (> 2.0x 20-period moving average).
  3. Extreme Funding Rate Hazards (> +0.03% or < -0.03%).
  4. High Volatility Expansion Regime alerts.
"""

import os
import sys
import argparse
import json
import logging
from datetime import datetime, timezone
import pandas as pd
import ta
from dotenv import load_dotenv

# Try importing pybit
try:
    from pybit.unified_trading import HTTP
except ImportError:
    HTTP = None

logger = logging.getLogger("BybitNews")


class BybitMarketAlertMonitor:
    """Monitors live volatility events and price anomalies across symbols."""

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

    def scan_symbol_alerts(self, symbol: str) -> list[dict]:
        """Detects market anomalies and volatility shocks on a symbol."""
        symbol = symbol.upper()
        alerts = []

        try:
            # 1. Check Kline bars (15m)
            kline_resp = self.session.get_kline(category="linear", symbol=symbol, interval="15", limit=30)
            if kline_resp.get("retCode") == 0 and kline_resp["result"]["list"]:
                raw = kline_resp["result"]["list"]
                df = pd.DataFrame(raw, columns=["start", "open", "high", "low", "close", "vol", "turnover"])
                df = df.iloc[::-1].reset_index(drop=True)
                for col in ["open", "high", "low", "close", "vol"]:
                    df[col] = df[col].astype(float)

                c = df.iloc[-1]
                p = df.iloc[-2]

                # Price Jump / Dump in last 15m
                bar_move_pct = ((c["close"] - p["close"]) / p["close"]) * 100
                if bar_move_pct >= 1.5:
                    alerts.append({
                        "type": "PRICE_SURGE_ALERT",
                        "severity": "HIGH",
                        "symbol": symbol,
                        "headline": f"{symbol} surged +{bar_move_pct:.2f}% in the last 15m candle",
                        "price": c["close"]
                    })
                elif bar_move_pct <= -1.5:
                    alerts.append({
                        "type": "FLASH_DUMP_ALERT",
                        "severity": "HIGH",
                        "symbol": symbol,
                        "headline": f"{symbol} flash dumped {bar_move_pct:.2f}% in the last 15m candle",
                        "price": c["close"]
                    })

                # Volume Surge
                vol_avg = df["vol"].tail(20).mean()
                if vol_avg > 0 and c["vol"] > 2.0 * vol_avg:
                    surge_ratio = c["vol"] / vol_avg
                    alerts.append({
                        "type": "VOLUME_SURGE_ALERT",
                        "severity": "MEDIUM",
                        "symbol": symbol,
                        "headline": f"{symbol} volume is {surge_ratio:.1f}x higher than 20-period average",
                        "volume": c["vol"]
                    })

                # ATR Expansion
                atr = ta.volatility.AverageTrueRange(df["high"], df["low"], df["close"], window=14).average_true_range()
                if atr.iloc[-1] > 1.4 * atr.mean():
                    alerts.append({
                        "type": "VOLATILITY_EXPANSION_ALERT",
                        "severity": "MEDIUM",
                        "symbol": symbol,
                        "headline": f"{symbol} 14-period ATR expanded to {atr.iloc[-1]:.2f} (high volatility regime)"
                    })

            # 2. Check Funding Rate Extremes
            fr_resp = self.session.get_funding_rate_history(category="linear", symbol=symbol, limit=1)
            if fr_resp.get("retCode") == 0 and fr_resp["result"]["list"]:
                rate = float(fr_resp["result"]["list"][0]["fundingRate"])
                if rate > 0.0003:
                    alerts.append({
                        "type": "EXTREME_FUNDING_ALERT",
                        "severity": "CRITICAL",
                        "symbol": symbol,
                        "headline": f"{symbol} funding rate is extremely high ({rate*100:.3f}%). Long liquidation risk!"
                    })
                elif rate < -0.0003:
                    alerts.append({
                        "type": "EXTREME_FUNDING_ALERT",
                        "severity": "CRITICAL",
                        "symbol": symbol,
                        "headline": f"{symbol} funding rate is extremely negative ({rate*100:.3f}%). Short squeeze risk!"
                    })

        except Exception as e:
            logger.error(f"Error scanning alerts for {symbol}: {e}")

        return alerts

    def scan_all_symbols(self, symbols: list[str]) -> list[dict]:
        all_alerts = []
        for s in symbols:
            s_alerts = self.scan_symbol_alerts(s)
            all_alerts.extend(s_alerts)
        return all_alerts


# -------------------------------- CLI Commands --------------------------------

def main():
    parser = argparse.ArgumentParser(description="Bybit Market Volatility & News Alerts")
    parser.add_argument("--symbols", default="BTCUSDT,ETHUSDT,XAUUSDT", help="Comma-separated symbols")
    parser.add_argument("--write", action="store_true", help="Save alerts to trader/alerts.json")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    monitor = BybitMarketAlertMonitor()

    print(f"[*] Scanning market alerts for {', '.join(symbols)}...")
    alerts = monitor.scan_all_symbols(symbols)

    print(json.dumps(alerts, indent=2))

    if args.write:
        os.makedirs("trader", exist_ok=True)
        out_file = os.path.join("trader", "alerts.json")
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(alerts, f, indent=2)
        print(f"[+] Saved {len(alerts)} alerts to {out_file}")


if __name__ == "__main__":
    main()
