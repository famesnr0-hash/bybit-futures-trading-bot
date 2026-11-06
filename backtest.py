#!/usr/bin/env python3
"""Historical Backtester for Bybit Futures (Crypto & Gold).

Fetches historical klines from Bybit API and simulates the bot's exact
entry and exit rules bar-by-bar:
  - Strategy: EMA Trend + RSI Oversold/Overbought + Breakouts/Breakdowns
  - Risk/Reward: 1.5x ATR Stop Loss, 2.0R Take Profit
  - Supports: BTCUSDT, ETHUSDT, XAUUSDT
"""

import sys
import os
import argparse
from datetime import datetime, timezone
import pandas as pd
import numpy as np
import ta
from pybit.unified_trading import HTTP


def load_local_csv(filepath: str) -> pd.DataFrame:
    """Loads historical OHLCV data from local CSV file."""
    print(f"[*] Loading local CSV market data from: {filepath}")
    df = pd.read_csv(filepath)
    # Standardize column names
    col_map = {c: c.lower() for c in df.columns}
    df = df.rename(columns=col_map)

    # Normalize timestamp
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    elif "date" in df.columns:
        df["timestamp"] = pd.to_datetime(df["date"], utc=True)
    elif "starttime" in df.columns:
        df["timestamp"] = pd.to_datetime(df["starttime"], unit="ms", utc=True)

    for col in ["open", "high", "low", "close", "volume"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.sort_values("timestamp").reset_index(drop=True)
    print(f"    - Loaded {len(df)} bars ({df['timestamp'].iloc[0].strftime('%Y-%m-%d')} to {df['timestamp'].iloc[-1].strftime('%Y-%m-%d')})")
    return df


def fetch_historical_bars(symbol: str, interval: str = "15", total_bars: int = 5000) -> pd.DataFrame:
    """Fetches real historical bars from Bybit Mainnet public market data."""
    session = HTTP(testnet=False)  # Public market data from real Bybit exchange
    all_rows = []
    end_time = None
    batch_limit = 1000
    fetched = 0

    print(f"[*] Fetching {total_bars} real historical {interval}m bars for {symbol} from Bybit Mainnet...")

    while fetched < total_bars:
        to_fetch = min(batch_limit, total_bars - fetched)
        params = {
            "category": "linear",
            "symbol": symbol.upper(),
            "interval": str(interval),
            "limit": to_fetch,
        }
        if end_time:
            params["end"] = end_time

        resp = session.get_kline(**params)
        if resp.get("retCode") != 0:
            print(f"Error fetching data: {resp.get('retMsg')}")
            break

        klist = resp.get("result", {}).get("list", [])
        if not klist:
            break

        all_rows.extend(klist)
        fetched += len(klist)
        oldest_ts = int(klist[-1][0])
        end_time = oldest_ts - 1

        print(f"    - Downloaded {len(all_rows)} bars (Oldest bar: {datetime.fromtimestamp(oldest_ts/1000, tz=timezone.utc).strftime('%Y-%m-%d %H:%M')})...")

        if len(klist) < to_fetch:
            break

    if not all_rows:
        raise ValueError(f"No historical data received for {symbol}")

    df = pd.DataFrame(all_rows, columns=["startTime", "open", "high", "low", "close", "volume", "turnover"])
    df["startTime"] = pd.to_numeric(df["startTime"])
    df["timestamp"] = pd.to_datetime(df["startTime"], unit="ms", utc=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Sort ascending (oldest -> newest)
    df = df.sort_values("startTime").reset_index(drop=True)
    return df


def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Applies technical indicators used by entry.py & exit.py."""
    close = df["close"]
    high = df["high"]
    low = df["low"]

    df["ema_20"] = ta.trend.EMAIndicator(close=close, window=20).ema_indicator()
    df["ema_50"] = ta.trend.EMAIndicator(close=close, window=50).ema_indicator()
    df["ema_200"] = ta.trend.EMAIndicator(close=close, window=200).ema_indicator()
    df["rsi"] = ta.momentum.RSIIndicator(close=close, window=14).rsi()
    df["atr"] = ta.volatility.AverageTrueRange(high=high, low=low, close=close, window=14).average_true_range()

    df["swing_high"] = high.rolling(window=20).max()
    df["swing_low"] = low.rolling(window=20).min()
    df["vol_sma"] = df["volume"].rolling(window=20).mean()

    return df


def run_backtest(df: pd.DataFrame, symbol: str, rr_ratio: float = 2.0, atr_mult: float = 1.5):
    """Simulates trading strategy across historical bars."""
    trades = []
    active_trade = None

    # Start simulation after indicator warmup (bar 200)
    for i in range(200, len(df)):
        current_bar = df.iloc[i]
        prev_bar = df.iloc[i - 1]
        p2_bar = df.iloc[i - 2]

        # 1. Manage Active Trade if any
        if active_trade is not None:
            direction = active_trade["direction"]
            entry_p = active_trade["entry_price"]
            sl_p = active_trade["sl"]
            tp_p = active_trade["tp"]
            high_p = current_bar["high"]
            low_p = current_bar["low"]

            outcome = None
            exit_price = None

            if direction == "LONG":
                # Conservative: check stop first
                if low_p <= sl_p:
                    outcome = "LOSS"
                    exit_price = sl_p
                elif high_p >= tp_p:
                    outcome = "WIN"
                    exit_price = tp_p
            elif direction == "SHORT":
                if high_p >= sl_p:
                    outcome = "LOSS"
                    exit_price = sl_p
                elif low_p <= tp_p:
                    outcome = "WIN"
                    exit_price = tp_p

            if outcome:
                pnl_r = rr_ratio if outcome == "WIN" else -1.0
                active_trade["exit_time"] = current_bar["timestamp"]
                active_trade["exit_price"] = exit_price
                active_trade["outcome"] = outcome
                active_trade["pnl_r"] = pnl_r
                active_trade["bars_held"] = i - active_trade["entry_bar_idx"]
                trades.append(active_trade)
                active_trade = None
                continue  # Position closed, move to next bar

        # 2. Check Entry Conditions if no active position
        if active_trade is None:
            trigger = None
            atr = prev_bar["atr"]
            if pd.isna(atr) or atr <= 0:
                continue

            # Long signals:
            # A) EMA 20/50 Golden Cross + RSI > 50
            if (p2_bar["ema_20"] <= p2_bar["ema_50"]) and (prev_bar["ema_20"] > prev_bar["ema_50"]) and (prev_bar["rsi"] > 50):
                trigger = ("LONG", "EMA Golden Cross")
            # B) RSI Oversold Recovery (Cross above 35 from < 30)
            elif (p2_bar["rsi"] < 30) and (prev_bar["rsi"] >= 35):
                trigger = ("LONG", "RSI Oversold Recovery")
            # C) Breakout 20-period swing high with volume
            elif (prev_bar["close"] > p2_bar["swing_high"]) and (prev_bar["volume"] > 1.2 * prev_bar["vol_sma"]):
                trigger = ("LONG", "Swing High Breakout")

            # Short signals:
            # A) EMA 20/50 Death Cross + RSI < 50
            elif (p2_bar["ema_20"] >= p2_bar["ema_50"]) and (prev_bar["ema_20"] < prev_bar["ema_50"]) and (prev_bar["rsi"] < 50):
                trigger = ("SHORT", "EMA Death Cross")
            # B) RSI Overbought Rejection (Cross below 65 from > 70)
            elif (p2_bar["rsi"] > 70) and (prev_bar["rsi"] <= 65):
                trigger = ("SHORT", "RSI Overbought Rejection")
            # C) Breakdown 20-period swing low with volume
            elif (prev_bar["close"] < p2_bar["swing_low"]) and (prev_bar["volume"] > 1.2 * prev_bar["vol_sma"]):
                trigger = ("SHORT", "Swing Low Breakdown")

            if trigger:
                direction, reason = trigger
                entry_price = current_bar["open"]
                risk_dist = atr_mult * atr

                if direction == "LONG":
                    sl = entry_price - risk_dist
                    tp = entry_price + (risk_dist * rr_ratio)
                else:
                    sl = entry_price + risk_dist
                    tp = entry_price - (risk_dist * rr_ratio)

                active_trade = {
                    "symbol": symbol,
                    "direction": direction,
                    "reason": reason,
                    "entry_bar_idx": i,
                    "entry_time": current_bar["timestamp"],
                    "entry_price": entry_price,
                    "sl": sl,
                    "tp": tp,
                    "risk_dist": risk_dist,
                }

    return trades


def print_backtest_report(symbol: str, trades: list, df: pd.DataFrame, initial_capital: float = 1000.0, risk_pct: float = 2.0):
    """Prints a structured performance report including Capital & ROI tracking."""
    print("\n" + "=" * 70)
    print(f"             BACKTEST REPORT: {symbol.upper()}")
    print("=" * 70)
    print(f"Period            : {df['timestamp'].iloc[0].strftime('%Y-%m-%d %H:%M')} to {df['timestamp'].iloc[-1].strftime('%Y-%m-%d %H:%M')} UTC")
    print(f"Total Bars Tested : {len(df)} bars")
    print(f"Total Trades Taken: {len(trades)}")

    if not trades:
        print("[!] No trades were triggered during this backtest window.")
        return

    wins = [t for t in trades if t["outcome"] == "WIN"]
    losses = [t for t in trades if t["outcome"] == "LOSS"]
    win_rate = (len(wins) / len(trades)) * 100

    long_trades = [t for t in trades if t["direction"] == "LONG"]
    short_trades = [t for t in trades if t["direction"] == "SHORT"]

    long_wins = [t for t in long_trades if t["outcome"] == "WIN"]
    short_wins = [t for t in short_trades if t["outcome"] == "WIN"]

    long_win_rate = (len(long_wins) / len(long_trades) * 100) if long_trades else 0
    short_win_rate = (len(short_wins) / len(short_trades) * 100) if short_trades else 0

    total_r = sum(t["pnl_r"] for t in trades)
    gross_win_r = len(wins) * 2.0  # 2R target
    gross_loss_r = len(losses) * 1.0  # 1R risk
    profit_factor = (gross_win_r / gross_loss_r) if gross_loss_r > 0 else float("inf")

    # Capital simulation
    equity = float(initial_capital)
    peak_equity = equity
    max_dd_dol = 0.0
    max_dd_pct = 0.0

    for t in trades:
        risk_dollar = equity * (risk_pct / 100.0)
        pnl_dollar = risk_dollar * t["pnl_r"]
        equity += pnl_dollar
        t["equity_after"] = equity
        t["pnl_dollar"] = pnl_dollar

        if equity > peak_equity:
            peak_equity = equity
        dd_d = peak_equity - equity
        dd_p = (dd_d / peak_equity) * 100.0 if peak_equity > 0 else 0
        if dd_d > max_dd_dol:
            max_dd_dol = dd_d
        if dd_p > max_dd_pct:
            max_dd_pct = dd_p

    ending_capital = equity
    net_profit_dollar = ending_capital - initial_capital
    return_on_capital = (net_profit_dollar / initial_capital) * 100.0

    # Max Drawdown calculation in R
    cum_r = 0
    peak_r = 0
    max_dd_r = 0
    for t in trades:
        cum_r += t["pnl_r"]
        if cum_r > peak_r:
            peak_r = cum_r
        dd = peak_r - cum_r
        if dd > max_dd_r:
            max_dd_r = dd

    avg_bars_held = np.mean([t["bars_held"] for t in trades]) if trades else 0

    print("-" * 70)
    print(f"Starting Capital  : ${initial_capital:,.2f}")
    print(f"Ending Capital    : ${ending_capital:,.2f}")
    print(f"Net Profit ($)    : {net_profit_dollar:+,.2f} ({return_on_capital:+.2f}%)")
    print(f"Peak Capital ($)  : ${peak_equity:,.2f}")
    print(f"Max Capital DD    : -${max_dd_dol:,.2f} (-{max_dd_pct:.2f}%)")
    print("-" * 70)
    print(f"Risk Per Trade    : {risk_pct:.1f}% of equity (Compounding)")
    print(f"Wins / Losses     : {len(wins)} Wins / {len(losses)} Losses")
    print(f"Overall Win Rate  : {win_rate:.2f}% (Break-even at 2:1 RR is 33.3%)")
    print(f"Long Trades       : {len(long_trades)} trades (Win Rate: {long_win_rate:.1f}%)")
    print(f"Short Trades      : {len(short_trades)} trades (Win Rate: {short_win_rate:.1f}%)")
    print("-" * 70)
    print(f"Gross Profit      : +{gross_win_r:.1f} R")
    print(f"Gross Loss        : -{gross_loss_r:.1f} R")
    print(f"Net Profit (PnL)  : {total_r:+.2f} R")
    print(f"Profit Factor     : {profit_factor:.2f}")
    print(f"Max Drawdown (R)  : -{max_dd_r:.2f} R")
    print(f"Avg Bars in Trade : {avg_bars_held:.1f} bars")
    print("=" * 70)

    # Show recent 5 trades
    print("\nRecent 5 Trades Sample:")
    print(f"{'Entry Time':<18} {'Side':<6} {'Reason':<23} {'Entry':<9} {'Exit':<9} {'PnL ($)':<10} {'Balance ($)'}")
    print("-" * 90)
    for t in trades[-5:]:
        entry_t_str = t["entry_time"].strftime("%m-%d %H:%M")
        print(f"{entry_t_str:<18} {t['direction']:<6} {t['reason']:<23} {t['entry_price']:<9.2f} {t['exit_price']:<9.2f} {t['pnl_dollar']:>+9.2f} {t['equity_after']:>11.2f}")
    print("-" * 90)


def main():
    parser = argparse.ArgumentParser(description="Backtest Bybit Futures Strategy")
    parser.add_argument("--symbols", type=str, default="BTCUSDT,XAUUSDT", help="Comma-separated symbols")
    parser.add_argument("--csv", type=str, default=None, help="Path to local CSV market data file")
    parser.add_argument("--interval", type=str, default="15", help="Timeframe in minutes (5, 15, 60)")
    parser.add_argument("--bars", type=int, default=1000, help="Number of historical bars to test")
    parser.add_argument("--capital", type=float, default=1000.0, help="Initial Starting Capital in USD (default $1,000)")
    parser.add_argument("--risk-pct", type=float, default=2.0, help="Risk percent per trade (default 2.0%)")
    parser.add_argument("--rr", type=float, default=2.0, help="Risk-Reward ratio (default 2.0)")
    parser.add_argument("--atr-mult", type=float, default=1.5, help="ATR multiplier for Stop Loss (default 1.5)")
    args = parser.parse_args()

    if args.csv:
        symbol = os.path.basename(args.csv).split(".")[0]
        try:
            df = load_local_csv(args.csv)
            df = calculate_indicators(df)
            trades = run_backtest(df, symbol, rr_ratio=args.rr, atr_mult=args.atr_mult)
            print_backtest_report(symbol, trades, df, initial_capital=args.capital, risk_pct=args.risk_pct)
        except Exception as e:
            print(f"[!] Error backtesting CSV {args.csv}: {e}")
            import traceback
            traceback.print_exc()
        return

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    for sym in symbols:
        try:
            df = fetch_historical_bars(sym, interval=args.interval, total_bars=args.bars)
            df = calculate_indicators(df)
            trades = run_backtest(df, sym, rr_ratio=args.rr, atr_mult=args.atr_mult)
            print_backtest_report(sym, trades, df, initial_capital=args.capital, risk_pct=args.risk_pct)
        except Exception as e:
            print(f"[!] Error backtesting {sym}: {e}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    main()
