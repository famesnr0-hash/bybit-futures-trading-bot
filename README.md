# Autonomous Bybit Futures Demo Trading Bot
### Quantitative Algo Trading for Crypto (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`) and Gold (`XAUUSDT`)

Refactored from `day-trader-skill` into a **100% autonomous background trading bot** targeting **Bybit Derivatives / Futures Demo (Testnet / Mainnet Demo)**. Replaces US equity Alpaca paper trading, SEC EDGAR scrapers, and manual approval gates with Bybit Unified Trading Account (UTA) v5 derivatives execution.

---

## Key Features

1. **Autonomous Execution (`auto_bot.py`)**:
   - Runs in the background on a scheduled loop (e.g., every 5, 15, or 60 minutes).
   - Fully removes the human-in-the-loop approval gate.
   - Dual logging to stdout and local file (`bot.log`).

2. **Bybit Derivatives v5 Execution Layer (`trader-broker`)**:
   - Unified Trading Account (UTA) Linear USDT Perpetual Contracts.
   - Full support for **LONG** (`Buy`) and **SHORT** (`Sell`) positions.
   - **Bracket Orders**: Direct order placement with attached Take-Profit (`takeProfit`) and Stop-Loss (`stopLoss`).
   - Auto-configures **Isolated Margin** and symbol leverage.
   - Exact precision quantizing for `qtyStep`, `minOrderQty`, and `tickSize` across both Crypto and Commodities (`XAUUSDT`).

3. **Active Position Management**:
   - Breakeven Stop Trailing: Automatically moves Stop-Loss to entry once trade achieves profit threshold (e.g., 1.0R - 1.5%).
   - Dynamic Trailing Stop updates via `set_trading_stop`.

4. **Futures Risk & Money Management (`trader-budget` & `trader-risk`)**:
   - **Capital Risk Budgeting**: Sizing based on 1–2% max account loss per trade.
   - **Liquidation Buffer Protection**: Ensures Stop-Loss is hit well before the liquidation price (> 15-20% buffer).
   - **Daily Drawdown Circuit Breaker**: Automatically halts new entries if account balance drops by more than 5% within a single day.
   - Multi-position exposure limits and duplicate order protection.

5. **24/7 Crypto & 24/5 Gold Market Scanner (`trader-scanner` & `trader-entry`)**:
   - Bybit public REST kline endpoints.
   - Eliminates New York stock exchange hours; operates 24/7 for crypto and 24/5 for Gold (`XAUUSDT`).
   - Technical setups for both directions: EMA 20/50 cross, RSI oversold/overbought recovery, 20-period breakouts/breakdowns, and trend continuation pullbacks.

6. **Crypto Derivatives Sentiment & Macro Volatility (`trader-pelosi`, `trader-analyst`, `trader-news`)**:
   - **Sentiment Tracker**: Replaces the congressional trade tracker with Bybit live Funding Rates and Open Interest (OI) dynamics.
   - **Market Analyst**: Replaces SEC 10-K filings with Classic and Fibonacci Pivot Points (S1/S2/S3, R1/R2/R3) and ATR volatility regimes.
   - **Market News & Alerts**: Replaces 8-K filings with price jump/flash dump and volume spike anomaly alerts.

---

## Directory Structure

```
day-trader-skill/
├── auto_bot.py                 # Main autonomous execution engine loop
├── test_bybit_conn.py          # Bybit API connection & demo credential tester
├── requirements.txt            # Python dependencies
├── .env.example                # Example environment configuration
├── .env                        # Local environment file
├── bot.log                     # Automated execution log
├── trader-broker/
│   └── ticket.py               # Bybit UTA v5 execution broker & CLI
├── trader-scanner/
│   └── scan.py                 # 24/7 multi-symbol market scanner
├── trader-entry/
│   └── entry.py                # Long & Short bar-by-bar entry trigger
├── trader-exit/
│   └── exit.py                 # Dynamic ATR/Swing Stop-Loss & Take-Profit planner
├── trader-budget/
│   └── size.py                 # Futures contract sizing & liquidation buffer
├── trader-risk/
│   └── check.py                # Pre-trade risk gate & daily drawdown circuit breaker
├── trader-pelosi/
│   ├── sentiment.py            # Funding rates & Open Interest sentiment tracker
│   └── ptr.py                  # Shim wrapper for backward compatibility
├── trader-analyst/
│   └── facts.py                # Support/Resistance pivot points & ATR regimes
├── trader-news/
│   └── news.py                 # Volatility expansion & flash dump alerts
└── tests/
    └── test_bybit_modules.py   # Unit test suite for all Bybit modules
```

---

## Quickstart Guide

### 1. Installation
Ensure Python 3.9+ is installed:
```bash
pip install -r requirements.txt
```

### 2. Configure Environment (`.env`)
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
Edit `.env` with your Bybit Demo / Testnet API credentials:
```env
BYBIT_API_KEY=your_bybit_demo_api_key
BYBIT_API_SECRET=your_bybit_demo_api_secret
BYBIT_TESTNET=True # Set True for testnet (api-testnet.bybit.com)
BYBIT_DEMO=False   # Set True for mainnet demo trading (api-demo.bybit.com)
DEFAULT_LEVERAGE=5
MAX_CAPITAL_RISK_PERCENT=2.0
DAILY_DRAWDOWN_LIMIT_PERCENT=5.0
TRADING_SYMBOLS=BTCUSDT,ETHUSDT,XAUUSDT
TIMEFRAME=15
```

> **Note on Bybit Demo Trading**:
> Bybit offers two demo environments:
> - **Mainnet Demo Trading** (`api-demo.bybit.com`): Mirrors real market depth and prices. Use `--mode demo`.
> - **Testnet** (`api-testnet.bybit.com`): Testnet sandbox. Use `--mode testnet`.

---

### 3. Verify Connection
Run the connection test script to confirm API connectivity, market feeds, and wallet balance:
```bash
python test_bybit_conn.py --mode demo
```

Expected output:
```
=================================================================
           BYBIT DERIVATIVES V5 CONNECTION TEST             
=================================================================
[*] Target Mode     : DEMO
[*] API Key Present : YES
[+] Bybit Server Time: 2026-11-06 17:35:41 UTC (Latency OK)
[+] Checking Instrument Specifications & Kline Feeds:
    - BTCUSDT  | Status: Trading  | Price: 75745.1   | MinQty: 0.001  | Step: 0.001  | Tick: 0.10   | MinNotional: 5 USDT
    - ETHUSDT  | Status: Trading  | Price: 2227.15   | MinQty: 0.01   | Step: 0.01   | Tick: 0.01   | MinNotional: 5 USDT
    - XAUUSDT  | Status: Trading  | Price: 4068.54   | MinQty: 0.001  | Step: 0.001  | Tick: 0.01   | MinNotional: 5 USDT
>>> BYBIT DERIVATIVES CONNECTION: OPERATIONAL <<<
```

---

### 4. Run Autonomous Trading Bot

**Standard Execution (Continuous Loop):**
```bash
python auto_bot.py --mode demo --symbols BTCUSDT,XAUUSDT --timeframe 15
```

**Single-Pass Test Cycle (Dry Run without sending live orders):**
```bash
python auto_bot.py --mode demo --symbols BTCUSDT,XAUUSDT --once --dry-run
```

**Custom Risk & Polling Options:**
```bash
python auto_bot.py --mode demo --symbols BTCUSDT,ETHUSDT,XAUUSDT --timeframe 15 --risk 1.5 --leverage 5 --poll-interval 60
```

---

## Module CLI Reference

Each module can also be operated independently via CLI:

| Module | Command | Purpose |
| :--- | :--- | :--- |
| **Broker** | `python trader-broker/ticket.py balance` | Query unified account equity & available balance |
| **Broker** | `python trader-broker/ticket.py positions` | List active perpetual futures positions |
| **Broker** | `python trader-broker/ticket.py order --symbol BTCUSDT --side Buy --qty 0.01 --sl 74000 --tp 77000` | Place bracket order with TP and SL |
| **Broker** | `python trader-broker/ticket.py close --symbol BTCUSDT` | Market close position |
| **Scanner** | `python trader-scanner/scan.py --symbols BTCUSDT,XAUUSDT --timeframe 15` | Scan symbols for Long/Short setups |
| **Entry** | `python trader-entry/entry.py check BTCUSDT --timeframe 15` | Check latest bar trigger status |
| **Exit** | `python trader-exit/exit.py plan --symbol BTCUSDT --direction LONG --entry 75000 --atr 300` | Calculate SL and TP targets |
| **Budget** | `python trader-budget/size.py --symbol BTCUSDT --entry 75000 --stop 74000 --balance 10000 --risk 2.0` | Size position with liquidation check |
| **Risk** | `python trader-risk/check.py --orders trader/orders.json` | Pre-trade risk gate & circuit breaker |
| **Sentiment**| `python trader-pelosi/sentiment.py --symbols BTCUSDT,ETHUSDT` | Monitor Funding Rates & Open Interest |
| **Analyst** | `python trader-analyst/facts.py --symbols BTCUSDT,XAUUSDT` | Support/Resistance pivots & ATR volatility |
| **News** | `python trader-news/news.py --symbols BTCUSDT,ETHUSDT` | Volatility expansion & price surge alerts |

---

## Running Unit Tests

Run the full Bybit bot test suite:
```bash
python tests/test_bybit_modules.py
```

All 12 unit tests verify precision formatting, Long/Short exit calculations, position sizing, liquidation buffers, market hours (24/7 vs 24/5), and circuit breaker triggers.
