#!/usr/bin/env python3
"""FastAPI Web Server for Render Keep-Alive, Public Kline Proxy & Live Dashboard.

Provides:
- Pro Lightweight Charts Engine with Live On-Chart Trade Markers (🔵 Entry, 🟢 TP, 🔴 SL)
- Technical Indicators: 20-period EMA Overlay & 14-period RSI Sub-Pane (30/70 bands)
- Timeframe Switcher ([ 15m ] [ 1H ] [ 4H ]) & Live Crosshair OHLC Legend
- 100% Full-Width Chart Layout with Slide-Over Drawer ([ 💼 Account & Stats ])
- 6 Dedicated Tabs in StockNow-style vertical icon dock:
  1. 💼 Portfolio (Today vs All-Time separated calculation)
  2. 📊 Active Trade (Live Entry, TP, SL, Mark & Unrealized PnL)
  3. 🏢 Watchlist (All 6 symbols with 24h live Bybit tickers)
  4. ⚙️ Bot Engine & Safety (2.2x ATR, Best 3 Ranked, Frankfurt Cloud)
  5. 🪙 BTC & Gold Dual Stats (StockNow DSEX-style stats cards)
  6. 📖 Trading Journal (Closed history & one-click CSV export)
"""

import os
import sys
import json
import csv
import io
import urllib.request
from datetime import datetime, timezone
from collections import defaultdict
from fastapi import FastAPI, Response
from fastapi.responses import HTMLResponse, JSONResponse

# Add repo root and broker to sys.path
REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
broker_dir = os.path.join(REPO_ROOT, "trader-broker")
if broker_dir not in sys.path:
    sys.path.insert(0, broker_dir)

app = FastAPI(title="Bybit Trading Bot Live Dashboard", docs_url=None, redoc_url=None)

_broker_instance = None


def get_broker():
    """Lazily initializes Bybit broker once to fetch account data."""
    global _broker_instance
    if _broker_instance is not None:
        return _broker_instance

    api_key = os.getenv("BYBIT_API_KEY", "").strip()
    api_secret = os.getenv("BYBIT_API_SECRET", "").strip()
    is_testnet = os.getenv("BYBIT_TESTNET", "False").strip().lower() in ("true", "1", "yes")
    is_demo = os.getenv("BYBIT_DEMO", "True").strip().lower() in ("true", "1", "yes")

    if not api_key or not api_secret:
        return None

    try:
        from ticket import BybitBroker
        _broker_instance = BybitBroker(
            api_key=api_key,
            api_secret=api_secret,
            testnet=is_testnet,
            demo=is_demo
        )
        return _broker_instance
    except Exception as e:
        print(f"Error initializing broker for web dashboard: {e}", file=sys.stderr)
        return None


def fetch_live_tickers():
    """Fetches real-time Bybit linear 24h ticker data for all active assets."""
    try:
        url = "https://api.bybit.com/v5/market/tickers?category=linear"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as res:
            d = json.loads(res.read().decode())
            target_syms = {"BTCUSDT", "XAUUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "DOGEUSDT"}
            return {
                t["symbol"]: t for t in d.get("result", {}).get("list", [])
                if t.get("symbol") in target_syms
            }
    except Exception as e:
        print(f"Error fetching tickers: {e}", file=sys.stderr)
        return {}


def get_dashboard_data():
    """Fetches real-time equity, positions, tickers, and separated closed trades from Bybit."""
    broker = get_broker()
    tickers = fetch_live_tickers()
    if not broker:
        return {
            "equity": 0.0,
            "wallet": 0.0,
            "upnl": 0.0,
            "positions": [],
            "closed_trades": [],
            "today_closed": [],
            "tickers": tickers,
            "status": "Broker not configured"
        }

    try:
        balance_info = broker.get_wallet_balance()
        equity = float(balance_info.get("totalEquity", balance_info.get("equity", 0.0)))
        wallet = float(balance_info.get("walletBalance", balance_info.get("wallet", 0.0)))
        upnl = float(balance_info.get("unrealisedPnl", balance_info.get("upnl", 0.0)))

        positions = broker.get_positions()
        closed_trades = []
        try:
            resp = broker.session.get_closed_pnl(category="linear", limit=100)
            closed_trades = resp.get("result", {}).get("list", [])
        except Exception as ce:
            print(f"Error fetching closed trades: {ce}", file=sys.stderr)

        today_midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        today_closed = [
            t for t in closed_trades
            if (int(t.get("updatedTime", 0)) / 1000) >= today_midnight
        ]

        return {
            "equity": equity,
            "wallet": wallet,
            "upnl": upnl,
            "positions": positions,
            "closed_trades": closed_trades,
            "today_closed": today_closed,
            "tickers": tickers,
            "status": "Online"
        }
    except Exception as e:
        return {
            "equity": 0.0,
            "wallet": 0.0,
            "upnl": 0.0,
            "positions": [],
            "closed_trades": [],
            "today_closed": [],
            "tickers": tickers,
            "status": f"Error: {e}"
        }


@app.api_route("/ping", methods=["GET", "HEAD"])
def ping():
    """Ultra-lightweight keep-alive ping for cron-job.org (4 bytes)."""
    return "pong"


@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz():
    """Health check for Render keep-alive."""
    return {"status": "ok"}


@app.get("/api/kline")
def get_kline(symbol: str = "BTCUSDT", interval: str = "15", limit: int = 200):
    """Fetches public Bybit linear klines and formats for Lightweight Charts."""
    clean_sym = symbol.strip().upper()
    url = f"https://api.bybit.com/v5/market/kline?category=linear&symbol={clean_sym}&interval={interval}&limit={limit}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as res:
            d = json.loads(res.read().decode())
            klines = d.get("result", {}).get("list", [])
            formatted = []
            for k in reversed(klines):
                formatted.append({
                    "time": int(k[0]) // 1000,
                    "open": float(k[1]),
                    "high": float(k[2]),
                    "low": float(k[3]),
                    "close": float(k[4]),
                    "volume": float(k[5])
                })
            return JSONResponse(content={"symbol": clean_sym, "interval": interval, "candles": formatted})
    except Exception as e:
        return JSONResponse(content={"symbol": clean_sym, "candles": [], "error": str(e)}, status_code=500)


@app.get("/download-executions")
def download_executions():
    """Direct one-click download of all execution fills from Bybit Demo."""
    broker = get_broker()
    all_execs = []
    if broker:
        cursor = None
        for _ in range(10):
            kwargs = {'category': 'linear', 'limit': 100}
            if cursor:
                kwargs['cursor'] = cursor
            resp = broker.session.get_executions(**kwargs)
            lst = resp.get('result', {}).get('list', [])
            if not lst:
                break
            all_execs.extend(lst)
            cursor = resp.get('result', {}).get('nextPageCursor')
            if not cursor:
                break

    all_execs.sort(key=lambda x: int(x.get('execTime', 0)))

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Execution_ID", "Order_ID", "Time_UTC", "Symbol", "Side",
        "Order_Type", "Exec_Price", "Exec_Qty", "Exec_Value_USDT", "Fee_Paid_USDT"
    ])
    for e in all_execs:
        ts = int(e.get("execTime", 0)) / 1000
        dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if ts else ""
        writer.writerow([
            e.get("execId", ""),
            e.get("orderId", ""),
            dt_str,
            e.get("symbol", ""),
            e.get("side", ""),
            e.get("orderType", ""),
            e.get("execPrice", ""),
            e.get("execQty", ""),
            e.get("execValue", ""),
            e.get("execFee", "")
        ])

    csv_content = output.getvalue()
    filename = f"bybit_all_executions_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@app.get("/download-journal")
def download_journal():
    """Direct one-click download of all closed trades from Bybit as CSV."""
    data = get_dashboard_data()
    closed = data.get("closed_trades", [])

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Order_ID", "Time_UTC", "Symbol", "Side", "Qty",
        "Avg_Entry_Price", "Avg_Exit_Price", "Closed_PnL_USDT",
        "Entry_Value", "Exit_Value", "Leverage"
    ])

    for t in closed:
        ts = int(t.get("updatedTime", 0)) / 1000
        dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if ts else ""
        writer.writerow([
            t.get("orderId", ""),
            dt_str,
            t.get("symbol", ""),
            t.get("side", ""),
            t.get("closedSize", ""),
            t.get("avgEntryPrice", ""),
            t.get("avgExitPrice", ""),
            t.get("closedPnl", ""),
            t.get("cumEntryValue", ""),
            t.get("cumExitValue", ""),
            f"{t.get('leverage', 5)}x"
        ])

    csv_content = output.getvalue()
    filename = f"bybit_trading_journal_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@app.get("/download-daily-ledger")
def download_daily_ledger():
    """Direct one-click download of Day-Wise Ledger summary as CSV."""
    data = get_dashboard_data()
    closed = data.get("closed_trades", [])

    daily_groups = defaultdict(list)
    for t in closed:
        ts = int(t.get("updatedTime", 0)) / 1000
        d_key = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else "Unknown"
        daily_groups[d_key].append(t)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Date", "Total_Trades", "TP_Count", "SL_Count", "BE_Count",
        "Gross_Inflow_USDT", "Gross_Outflow_USDT", "Net_PnL_USDT"
    ])

    for d_str in sorted(daily_groups.keys(), reverse=True):
        d_trades = daily_groups[d_str]
        tp_cnt = sum(1 for t in d_trades if float(t.get("closedPnl", 0)) > 1.5)
        sl_cnt = sum(1 for t in d_trades if float(t.get("closedPnl", 0)) < -1.5)
        be_cnt = sum(1 for t in d_trades if -1.5 <= float(t.get("closedPnl", 0)) <= 1.5)
        gw = sum(float(t.get("closedPnl", 0)) for t in d_trades if float(t.get("closedPnl", 0)) > 0)
        gl = sum(abs(float(t.get("closedPnl", 0))) for t in d_trades if float(t.get("closedPnl", 0)) < 0)
        net_pnl = gw - gl
        writer.writerow([
            d_str, len(d_trades), tp_cnt, sl_cnt, be_cnt,
            f"{gw:.2f}", f"{gl:.2f}", f"{net_pnl:.2f}"
        ])

    csv_content = output.getvalue()
    filename = f"bybit_daily_ledger_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.get("/journal", response_class=HTMLResponse)
def index():
    """Full-Page Pro Chart with Live On-Chart Trade Markers (Entry/TP/SL) & Slide-Over 6-Tab Drawer."""
    data = get_dashboard_data()
    equity = data.get("equity", 0.0)
    wallet = data.get("wallet", 0.0)
    upnl = data.get("upnl", 0.0)
    positions = data.get("positions", [])
    closed_trades = data.get("closed_trades", [])
    today_closed = data.get("today_closed", [])
    tickers = data.get("tickers", {})

    # All-Time calculations
    all_time_wins = sum(1 for t in closed_trades if float(t.get("closedPnl", 0)) > 0)
    all_time_total = len(closed_trades)
    all_time_win_rate = (all_time_wins / all_time_total * 100) if all_time_total else 0.0
    all_time_realized_pnl = sum(float(t.get("closedPnl", 0)) for t in closed_trades)

    starting_cap = float(os.getenv("STARTING_CAPITAL", "1000.0"))
    total_net_gain = equity - starting_cap
    total_roi_pct = (total_net_gain / starting_cap * 100) if starting_cap else 0.0

    # Today's separated calculations (since 00:00 UTC)
    today_wins = sum(1 for t in today_closed if float(t.get("closedPnl", 0)) > 0)
    today_total = len(today_closed)
    today_win_rate = (today_wins / today_total * 100) if today_total else 0.0
    today_realized_pnl = sum(float(t.get("closedPnl", 0)) for t in today_closed)
    today_roi_pct = (today_realized_pnl / starting_cap * 100) if starting_cap else 0.0

    realized_color = "#10b981" if all_time_realized_pnl >= 0 else "#ef4444"
    today_pnl_color = "#10b981" if today_realized_pnl >= 0 else "#ef4444"
    upnl_color = "#10b981" if upnl >= 0 else "#ef4444"
    net_gain_color = "#10b981" if total_net_gain >= 0 else "#ef4444"

    # Positions mapping for JavaScript chart overlay & markers
    pos_map = {}
    active_syms = set()
    for p in positions:
        sym = p.get("symbol")
        active_syms.add(sym)
        pos_map[sym] = {
            "side": p.get("side"),
            "size": p.get("size"),
            "entry": float(p.get("entryPrice", 0)),
            "mark": float(p.get("markPrice", 0)),
            "tp": float(p.get("takeProfit", 0)) if p.get("takeProfit") else 0.0,
            "sl": float(p.get("stopLoss", 0)) if p.get("stopLoss") else 0.0,
            "liq": float(p.get("liqPrice", 0)) if p.get("liqPrice") else 0.0,
            "pnl": float(p.get("unrealisedPnl", 0))
        }
    pos_map_json = json.dumps(pos_map)

    # 1. Build Open Positions Table
    pos_rows_html = ""
    if not positions:
        pos_rows_html = "<tr><td colspan='9' style='text-align:center; padding: 22px; color: #94a3b8;'>No active positions right now. Bot is actively scanning markets 24/7...</td></tr>"
    else:
        for p in positions:
            side = p.get("side", "").upper()
            is_long = side in ("BUY", "LONG")
            side_badge = f"<span style='background:{'#065f46' if is_long else '#7f1d1d'}; color:{'#34d399' if is_long else '#f87171'}; padding:3px 8px; border-radius:4px; font-weight:700;'>{side}</span>"
            p_upnl = float(p.get("unrealisedPnl", 0.0))
            p_upnl_color = "#10b981" if p_upnl >= 0 else "#ef4444"
            liq = f"${p.get('liqPrice'):,.2f}" if p.get("liqPrice") else "Safe / None"

            pos_rows_html += f"""
            <tr>
                <td><strong style='color:#38bdf8;'>#{p.get('symbol')}</strong></td>
                <td>{side_badge}</td>
                <td>{p.get('size')}</td>
                <td>${float(p.get('entryPrice', 0)):,.4f}</td>
                <td style='color:#f8fafc; font-weight:600;'>${float(p.get('markPrice', 0)):,.4f}</td>
                <td style='color:{p_upnl_color}; font-weight:700;'>{p_upnl:+,.2f} USDT</td>
                <td style='color:#34d399;'>${float(p.get('takeProfit', 0)):,.4f}</td>
                <td style='color:#f87171;'>${float(p.get('stopLoss', 0)):,.4f}</td>
                <td style='color:#94a3b8; font-size:12px;'>{liq}</td>
            </tr>
            """

    # 2. Build Day-Wise Ledger & Categorized Closed Trades
    daily_groups = defaultdict(list)
    for t in closed_trades:
        ts = int(t.get("updatedTime", 0)) / 1000
        d_key = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else "Unknown"
        daily_groups[d_key].append(t)

    all_tp = all_sl = all_be = 0
    all_gw = all_gl = 0.0
    daily_ledger_rows_html = ""

    if not daily_groups:
        daily_ledger_rows_html = "<tr><td colspan='7' style='text-align:center; padding:16px; color:#94a3b8;'>No daily trading data available yet.</td></tr>"
    else:
        for d_str in sorted(daily_groups.keys(), reverse=True):
            d_trades = daily_groups[d_str]
            tp_cnt = sum(1 for t in d_trades if float(t.get("closedPnl", 0)) > 1.5)
            sl_cnt = sum(1 for t in d_trades if float(t.get("closedPnl", 0)) < -1.5)
            be_cnt = sum(1 for t in d_trades if -1.5 <= float(t.get("closedPnl", 0)) <= 1.5)
            gw = sum(float(t.get("closedPnl", 0)) for t in d_trades if float(t.get("closedPnl", 0)) > 0)
            gl = sum(abs(float(t.get("closedPnl", 0))) for t in d_trades if float(t.get("closedPnl", 0)) < 0)
            net_pnl = gw - gl
            all_tp += tp_cnt
            all_sl += sl_cnt
            all_be += be_cnt
            all_gw += gw
            all_gl += gl

            net_color = "#34d399" if net_pnl >= 0 else "#ef4444"
            day_badge = f"<span style='background:{'#065f46' if net_pnl>=0 else '#7f1d1d'}; color:{'#34d399' if net_pnl>=0 else '#f87171'}; padding:2px 5px; border-radius:3px; font-weight:700; font-size:10px;'>{'PROFIT' if net_pnl>=0 else 'LOSS'}</span>"

            try:
                display_date = datetime.strptime(d_str, "%Y-%m-%d").strftime("%b %d")
            except:
                display_date = d_str

            daily_ledger_rows_html += f"""
            <tr style="border-bottom: 1px solid #1e293b;">
                <td style="font-weight:700; color:#f8fafc; font-size:11px; white-space:nowrap;">{display_date}</td>
                <td style="text-align:center; font-weight:600; color:#94a3b8; font-size:11px;">{len(d_trades)}</td>
                <td style="text-align:center; font-size:10.5px; white-space:nowrap;">
                    <span style="color:#34d399; font-weight:700;">{tp_cnt} TP</span> / 
                    <span style="color:#ef4444; font-weight:700;">{sl_cnt} SL</span> / 
                    <span style="color:#94a3b8; font-weight:600;">{be_cnt} BE</span>
                </td>
                <td style="color:#34d399; font-size:10.5px; text-align:right; font-weight:600;">+${gw:,.2f}</td>
                <td style="color:#ef4444; font-size:10.5px; text-align:right; font-weight:600;">-${gl:,.2f}</td>
                <td style="color:{net_color}; font-size:11px; text-align:right; font-weight:800;">{net_pnl:+,.2f}</td>
                <td style="text-align:center;">{day_badge}</td>
            </tr>
            """

    all_net_pnl = all_gw - all_gl
    all_net_color = "#34d399" if all_net_pnl >= 0 else "#ef4444"
    all_trades_count = len(closed_trades)

    # 3. Build Individual Closed Trades Table
    closed_rows_html = ""
    if not closed_trades:
        closed_rows_html = "<tr><td colspan='6' style='text-align:center; padding: 18px; color: #94a3b8;'>No closed trades recorded yet.</td></tr>"
    else:
        for t in closed_trades[:40]:
            ts = int(t.get("updatedTime", 0)) / 1000
            dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%m-%d %H:%M") if ts else "-"
            side = t.get("side", "").upper()
            is_buy = side in ("BUY", "LONG")
            side_badge = f"<span style='background:{'#065f46' if is_buy else '#7f1d1d'}; color:{'#34d399' if is_buy else '#f87171'}; padding:2px 5px; border-radius:3px; font-size:10px; font-weight:700;'>{side}</span>"
            pnl = float(t.get("closedPnl", 0))
            pnl_color = "#34d399" if pnl > 0 else "#ef4444"

            if pnl > 1.5:
                tag = "<span style='background:#065f46; color:#34d399; padding:2px 5px; border-radius:3px; font-weight:800; font-size:10px;'>🟢 TP</span>"
            elif pnl < -1.5:
                tag = "<span style='background:#7f1d1d; color:#f87171; padding:2px 5px; border-radius:3px; font-weight:800; font-size:10px;'>🔴 SL</span>"
            else:
                tag = "<span style='background:#1e293b; color:#94a3b8; padding:2px 5px; border-radius:3px; font-weight:800; font-size:10px; border:1px solid #334155;'>⚪ BE</span>"

            closed_rows_html += f"""
            <tr>
                <td style='color:#94a3b8; font-size:10.5px; white-space:nowrap;'>{dt_str}</td>
                <td><strong style='color:#38bdf8;'>#{t.get('symbol')}</strong></td>
                <td>{side_badge}</td>
                <td style='font-size:11px;'>{t.get('closedSize')}</td>
                <td style='color:{pnl_color}; font-weight:800; font-size:11px;'>{pnl:+,.2f}</td>
                <td>{tag}</td>
            </tr>
            """

    # Watchlist items for Tab 3
    watchlist_symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "DOGEUSDT", "XAUUSDT"]
    watchlist_rows_html = ""
    for ws in watchlist_symbols:
        is_active = ws in active_syms
        badge_style = "background:#065f46; color:#34d399;" if is_active else "background:#1e293b; color:#94a3b8;"
        badge_txt = "ACTIVE" if is_active else "SCANNING"
        t_data = tickers.get(ws, {})
        last_price = float(t_data.get("lastPrice", 0))
        chg_pcnt = float(t_data.get("price24hPcnt", 0)) * 100
        chg_color = "#34d399" if chg_pcnt >= 0 else "#ef4444"
        display_name = "🥇 XAU (Gold)" if ws == "XAUUSDT" else ws

        watchlist_rows_html += f"""
        <div onclick="switchSymbol('{ws}', null)" class="watchlist-card">
            <div>
                <div style="font-weight:700; color:#f8fafc; font-size:13px;">{display_name}</div>
                <div style="font-size:11px; color:#64748b;">Bybit Linear</div>
            </div>
            <div style="text-align:right;">
                <div style="font-weight:700; font-size:13px; color:#f1f5f9;">${last_price:,.2f}</div>
                <div style="font-size:11px; font-weight:700; color:{chg_color};">{chg_pcnt:+.2f}%</div>
            </div>
            <div>
                <span style="font-size:10px; font-weight:700; padding:3px 7px; border-radius:4px; {badge_style}">{badge_txt}</span>
            </div>
        </div>
        """

    # BTC & Gold Stats Tickers for Tab 5
    btc_t = tickers.get("BTCUSDT", {})
    btc_last = float(btc_t.get("lastPrice", 66000.0))
    btc_chg = float(btc_t.get("price24hPcnt", 0)) * 100
    btc_high = float(btc_t.get("highPrice24h", 0))
    btc_low = float(btc_t.get("lowPrice24h", 0))
    btc_open = float(btc_t.get("prevPrice24h", 0))
    btc_vol = float(btc_t.get("volume24h", 0))
    btc_turnover = float(btc_t.get("turnover24h", 0)) / 1_000_000_000.0
    btc_diff = btc_last - btc_open
    btc_span = (btc_high - btc_low) if (btc_high - btc_low) > 0 else 1.0
    btc_day_pct = max(0.0, min(100.0, ((btc_last - btc_low) / btc_span) * 100.0))

    xau_t = tickers.get("XAUUSDT", {})
    xau_last = float(xau_t.get("lastPrice", 3850.0))
    xau_chg = float(xau_t.get("price24hPcnt", 0)) * 100
    xau_high = float(xau_t.get("highPrice24h", 0))
    xau_low = float(xau_t.get("lowPrice24h", 0))
    xau_open = float(xau_t.get("prevPrice24h", 0))
    xau_vol = float(xau_t.get("volume24h", 0))
    xau_turnover = float(xau_t.get("turnover24h", 0)) / 1_000_000.0
    xau_diff = xau_last - xau_open
    xau_span = (xau_high - xau_low) if (xau_high - xau_low) > 0 else 1.0
    xau_day_pct = max(0.0, min(100.0, ((xau_last - xau_low) / xau_span) * 100.0))

    html = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Bybit Autonomous Trading Bot</title>
        <!-- Official Lightweight Charts Engine -->
        <script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
        <style>
            * {{ box-sizing: border-box; }}
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background: #0b0f19; color: #f1f5f9; margin: 0; padding: 12px 14px; overflow-x: hidden; }}
            
            /* Top App Bar */
            .app-bar {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 10px; margin-bottom: 12px; flex-wrap: wrap; gap: 10px; }}
            .app-title {{ margin: 0 0 2px 0; font-size: 20px; font-weight: 800; }}
            .badge {{ background: #065f46; color: #34d399; padding: 4px 10px; border-radius: 9999px; font-size: 11.5px; font-weight: 600; display: inline-flex; align-items: center; gap: 5px; }}
            
            /* Buttons */
            .btn {{ background: #2563eb; color: white; padding: 7px 14px; border-radius: 6px; text-decoration: none; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 6px; transition: all 0.15s; border: none; font-size: 12.5px; cursor: pointer; }}
            .btn:hover {{ background: #1d4ed8; }}
            .btn-outline {{ background: #1e293b; border: 1px solid #334155; color: #60a5fa; }}
            .btn-outline:hover {{ background: #334155; color: #ffffff; }}
            
            /* Symbol Switcher Tabs */
            .symbol-tabs {{ display: flex; gap: 5px; flex-wrap: wrap; }}
            .tab-btn {{ background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 5px 10px; border-radius: 5px; font-size: 12px; font-weight: 600; cursor: pointer; transition: all 0.15s; }}
            .tab-btn:hover {{ background: #334155; color: #f8fafc; }}
            .tab-btn.active {{ background: #2563eb; color: #ffffff; border-color: #3b82f6; }}

            /* Master Layout Container */
            .layout-container {{ display: flex; width: 100%; }}
            .main-column {{ width: 100%; flex: 1; min-width: 0; }}
            
            /* Slide-over Drawer */
            .sidebar-drawer {{
                position: fixed;
                top: 0;
                right: -430px;
                width: 400px;
                max-width: 92vw;
                height: 100vh;
                background: #111827;
                border-left: 1px solid #1e293b;
                z-index: 10000;
                display: flex;
                transition: right 0.3s cubic-bezier(0.16, 1, 0.3, 1);
                box-shadow: -8px 0 28px rgba(0,0,0,0.7);
            }}
            .sidebar-drawer.open {{
                right: 0 !important;
            }}
            .drawer-backdrop {{
                position: fixed;
                top: 0;
                left: 0;
                width: 100vw;
                height: 100vh;
                background: rgba(0,0,0,0.55);
                backdrop-filter: blur(2px);
                z-index: 9999;
                display: none;
                opacity: 0;
                transition: opacity 0.25s ease;
            }}
            .drawer-backdrop.active {{
                display: block !important;
                opacity: 1 !important;
            }}

            /* Content & Dock of Drawer */
            .sidebar-content {{ flex: 1; min-width: 0; padding: 14px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }}
            .icon-dock {{ width: 48px; min-width: 48px; background: #0f172a; border-left: 1px solid #1e293b; display: flex; flex-direction: column; align-items: center; padding: 8px 0; gap: 8px; }}
            .dock-btn {{ width: 38px; height: 38px; border-radius: 8px; background: transparent; border: none; color: #64748b; font-size: 18px; display: flex; align-items: center; justify-content: center; cursor: pointer; transition: all 0.15s; position: relative; }}
            .dock-btn:hover {{ background: #1e293b; color: #f8fafc; }}
            .dock-btn.active {{ background: #2563eb; color: #ffffff; box-shadow: 0 0 10px rgba(37,99,235,0.5); }}
            .dock-btn .tooltip {{ display: none; position: absolute; right: 54px; background: #020617; border: 1px solid #334155; color: #f8fafc; font-size: 11px; padding: 4px 8px; border-radius: 4px; white-space: nowrap; z-index: 100; font-weight: 600; }}
            .dock-btn:hover .tooltip {{ display: block; }}

            /* Chart Card & Pro Controls */
            .chart-card {{ background: #111827; border: 1px solid #1e293b; border-radius: 10px; padding: 12px; margin-bottom: 16px; width: 100%; }}
            .chart-toolbar {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; border-bottom: 1px solid #1e293b; padding-bottom: 8px; }}
            .symbol-price-display {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
            .interval-badge {{ background: #3b82f6; color: #fff; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 4px; }}
            .ohlc-legend {{ font-size: 12px; color: #94a3b8; font-family: monospace; }}
            
            /* Timeframe Buttons */
            .tf-toolbar {{ display: flex; align-items: center; gap: 5px; }}
            .tf-btn {{ background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 4px 10px; border-radius: 4px; font-size: 11.5px; font-weight: 700; cursor: pointer; transition: all 0.15s; }}
            .tf-btn:hover {{ background: #334155; color: #f8fafc; }}
            .tf-btn.active {{ background: #2563eb; color: #ffffff; border-color: #3b82f6; }}
            
            /* Marker Legend Tags */
            .marker-legend-bar {{ display: flex; gap: 12px; font-size: 11.5px; color: #94a3b8; margin-bottom: 6px; flex-wrap: wrap; align-items: center; }}
            .legend-tag {{ display: inline-flex; align-items: center; gap: 4px; font-weight: 600; }}
            .dot {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; }}
            .chart-wrapper {{ height: auto; min-height: 763px; width: 100%; border-radius: 8px; overflow: hidden; border: 1px solid #1f2937; position: relative; background: #111827; }}

            /* Cards & Panels */
            .panel-card {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 8px; padding: 12px; }}
            .card-title {{ color: #94a3b8; font-size: 11px; font-weight: 700; text-transform: uppercase; margin-bottom: 4px; letter-spacing: 0.5px; }}
            .card-value {{ font-size: 19px; font-weight: 800; color: #f8fafc; }}
            .card-sub {{ font-size: 11px; color: #64748b; margin-top: 2px; }}

            /* Segmented Toggle Control (Today vs Total) */
            .segmented-control {{ display: flex; background: #1e293b; border-radius: 6px; padding: 2px; gap: 2px; margin-bottom: 8px; }}
            .segment-btn {{ flex: 1; padding: 6px; text-align: center; font-size: 11.5px; font-weight: 700; border-radius: 4px; cursor: pointer; border: none; background: transparent; color: #94a3b8; transition: all 0.15s; }}
            .segment-btn.active {{ background: #2563eb; color: #ffffff; }}

            /* StockNow DSEX Stats Grid */
            .stats-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-top: 8px; }}
            .stat-box {{ background: #1e293b; padding: 7px 6px; border-radius: 5px; text-align: center; border: 1px solid #273549; }}
            .stat-lbl {{ font-size: 9.5px; color: #94a3b8; font-weight: 600; text-transform: uppercase; }}
            .stat-val {{ font-size: 11.5px; color: #f8fafc; font-weight: 700; margin-top: 2px; }}

            /* Watchlist Items */
            .watchlist-card {{ display: flex; justify-content: space-between; align-items: center; padding: 8px 10px; border-radius: 6px; background: #0f172a; cursor: pointer; border: 1px solid #1e293b; transition: all 0.15s; margin-bottom: 6px; }}
            .watchlist-card:hover {{ background: #1e293b; border-color: #3b82f6; }}

            /* Tables */
            .section-title {{ font-size: 15px; font-weight: 700; margin: 16px 0 8px 0; display: flex; align-items: center; gap: 6px; }}
            table {{ width: 100%; border-collapse: collapse; background: #111827; border-radius: 8px; overflow: hidden; border: 1px solid #1e293b; margin-bottom: 16px; }}
            th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid #1f2937; font-size: 12.5px; }}
            th {{ background: #1e293b; color: #94a3b8; font-weight: 600; font-size: 11.5px; text-transform: uppercase; }}
            tr:hover {{ background: #172133; }}
            
            .footer {{ text-align: center; margin-top: 14px; color: #64748b; font-size: 11.5px; }}
        </style>
    </head>
    <body>
        <div class="app-bar">
            <div>
                <h1 class="app-title">🤖 Bybit Autonomous Futures Bot</h1>
                <span class="badge">● BOT ACTIVE & TRADING (24/7) | Mode: UTA Demo</span>
            </div>
            
            <!-- Center Symbol Switcher Pills -->
            <div class="symbol-tabs" id="symbolTabs">
                <button class="tab-btn active" onclick="switchSymbol('BTCUSDT', this)">BTCUSDT</button>
                <button class="tab-btn" onclick="switchSymbol('ETHUSDT', this)">ETHUSDT</button>
                <button class="tab-btn" onclick="switchSymbol('SOLUSDT', this)">SOLUSDT</button>
                <button class="tab-btn" onclick="switchSymbol('DOGEUSDT', this)">DOGEUSDT</button>
                <button class="tab-btn" onclick="switchSymbol('SUIUSDT', this)">SUIUSDT</button>
                <button class="tab-btn" onclick="switchSymbol('XAUUSDT', this)">🥇 XAU (Gold)</button>
            </div>

            <!-- Sidebar Drawer Toggle Button (Hide/Show) -->
            <div>
                <button id="drawerToggleBtn" class="btn btn-outline" onclick="toggleDrawer()" style="font-weight:700; padding:6px 14px; border-radius:6px; cursor:pointer;">◨ Show Sidebar</button>
            </div>
        </div>

        <!-- Backdrop for Slide-over Drawer -->
        <div id="drawerBackdrop" class="drawer-backdrop" onclick="closeDrawer()"></div>

        <div class="layout-container" id="layoutContainer">
            <!-- LEFT MAIN COLUMN: Full Width Chart & Open Positions -->
            <div class="main-column">
                <!-- Active Position Banner above Chart -->
                <div id="chartOverlayInfo" style="margin-bottom: 10px; padding: 10px 14px; border-radius: 8px; background: #111827; font-size: 13px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; border-left: 4px solid #3b82f6; border: 1px solid #1e293b;">
                    <span id="posStatusText">Loading Bybit live position status...</span>
                    <span style="color:#94a3b8; font-size:11.5px;">Live On-Chart Trade Markers (Entry/TP/SL) • Pro Canvas Engine</span>
                </div>

                <!-- Pro Chart Section with Trade Markers & Indicators -->
                <div class="chart-card">
                    <div class="chart-toolbar">
                        <div class="symbol-price-display">
                            <span id="chartSymbolTitle" style="font-size: 17px; font-weight: 800; color: #f8fafc;">BTCUSDT</span>
                            <span id="chartIntervalBadge" class="interval-badge">15m</span>
                            <div id="ohlc_legend" class="ohlc-legend">Hover crosshair on candles for OHLC</div>
                        </div>
                        
                        <!-- Timeframe Selector Toolbar: [ 15m ] [ 1H ] [ 4H ] -->
                        <div class="tf-toolbar">
                            <span style="font-size:11.5px; color:#64748b; font-weight:600; text-transform:uppercase; margin-right:3px;">Interval:</span>
                            <button class="tf-btn active" onclick="switchInterval('15', this)">15m</button>
                            <button class="tf-btn" onclick="switchInterval('60', this)">1H</button>
                            <button class="tf-btn" onclick="switchInterval('240', this)">4H</button>
                        </div>
                    </div>

                    <div class="marker-legend-bar">
                        <span class="legend-tag"><span class="dot" style="background:#38bdf8;"></span> 🔵 Entry</span>
                        <span class="legend-tag"><span class="dot" style="background:#10b981;"></span> 🟢 Take Profit (TP)</span>
                        <span class="legend-tag"><span class="dot" style="background:#ef4444;"></span> 🔴 Stop Loss (SL)</span>
                        <span class="legend-tag"><span class="dot" style="background:#0284c7;"></span> 🔷 EMA (20)</span>
                        <span class="legend-tag"><span class="dot" style="background:#06b6d4;"></span> 📊 Vol (20 SMA)</span>
                        <span class="legend-tag"><span class="dot" style="background:#a855f7;"></span> 🟣 RSI (14)</span>
                        <span class="legend-tag"><span class="dot" style="background:#f97316;"></span> ⚡ MACD (12,26,9)</span>
                    </div>

                    <div class="chart-wrapper" id="lw_chart_container"></div>
                </div>

                <!-- Live Open Positions Table -->
                <div class="section-title">
                    <span>🟢 Live Open Positions ({len(positions)})</span>
                </div>
                <table>
                    <thead>
                        <tr>
                            <th>Symbol</th>
                            <th>Side</th>
                            <th>Size</th>
                            <th>Entry Price</th>
                            <th>Mark Price</th>
                            <th>Unrealized PnL</th>
                            <th>Take Profit</th>
                            <th>Stop Loss</th>
                            <th>Liquidation</th>
                        </tr>
                    </thead>
                    <tbody>
                        {pos_rows_html}
                    </tbody>
                </table>
            </div>
        </div>

        <!-- RIGHT SLIDE-OVER DRAWER: 6 Dedicated Tabs + Vertical Icon Dock -->
        <div class="sidebar-drawer" id="sidebarDrawer">
            <!-- Content Pane of the Active Tab -->
            <div class="sidebar-content" id="sidebarContent">
                <!-- Drawer Header with Close Button -->
                <div style="display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid #1e293b;">
                    <span style="font-weight:800; font-size:14px; color:#f8fafc;">📊 Bot Control & Stats</span>
                    <button onclick="closeDrawer()" style="background:#1e293b; border:1px solid #334155; color:#94a3b8; font-size:13px; font-weight:700; padding:4px 10px; border-radius:4px; cursor:pointer;">✕ Close</button>
                </div>
                
                <!-- TAB 1: PORTFOLIO (Today vs All-Time Separated) -->
                <div id="tab_pane_portfolio" class="tab-pane">
                    <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">💼 Portfolio & Capital</div>
                    
                    <!-- Segmented Switch: Today vs All-Time -->
                    <div class="segmented-control">
                        <button id="btn_today_view" class="segment-btn active" onclick="switchPortfolioView('today')">📅 Today (24H)</button>
                        <button id="btn_total_view" class="segment-btn" onclick="switchPortfolioView('total')">🌐 All-Time (Total)</button>
                    </div>

                    <!-- TODAY VIEW CARD -->
                    <div id="card_today_metrics" class="panel-card">
                        <div class="card-title">Today's Realized Session</div>
                        <div class="card-value" style="color: {today_pnl_color};">{today_realized_pnl:+,.2f} USDT</div>
                        <div class="card-sub" style="font-weight:700; color:{today_pnl_color};">Today's Return: {today_roi_pct:+.2f}%</div>
                        <div class="card-sub">Trades Closed Today: {today_total} ({today_wins}W / {today_total - today_wins}L)</div>
                        <div class="card-sub" style="color:#38bdf8;">Today's Win Rate: {today_win_rate:.1f}%</div>
                    </div>

                    <!-- ALL-TIME VIEW CARD -->
                    <div id="card_total_metrics" class="panel-card" style="display:none;">
                        <div class="card-title">All-Time Total Equity</div>
                        <div class="card-value">${equity:,.2f}</div>
                        <div class="card-sub" style="color: {net_gain_color}; font-weight:700; font-size:12px;">Net Profit: {total_net_gain:+,.2f} USDT ({total_roi_pct:+.2f}%)</div>
                        <div class="card-sub">Base Capital Deposit: ${starting_cap:,.2f} USDT</div>
                        <div class="card-sub" style="color:#38bdf8; margin-top:3px;">All-Time Win Rate: {all_time_win_rate:.1f}% ({all_time_wins}W / {all_time_total - all_time_wins}L)</div>
                    </div>

                    <!-- Floating Open Profit (Always Visible) -->
                    <div class="panel-card">
                        <div class="card-title">Open Floating PnL</div>
                        <div class="card-value" style="color: {upnl_color};">{upnl:+,.2f} USDT</div>
                        <div class="card-sub">{len(positions)} Active Position(s) Currently Running</div>
                    </div>

                    <!-- Action Buttons -->
                    <div style="display:flex; flex-direction:column; gap:6px; margin-top:4px;">
                        <button onclick="window.location.reload();" class="btn btn-outline" style="width:100%;">🔄 Refresh Live Data</button>
                        <a href="/download-journal" class="btn" style="width:100%;">📥 Closed Trades (CSV)</a>
                        <a href="/download-executions" class="btn btn-outline" style="width:100%;">📜 All Fills (CSV)</a>
                    </div>
                </div>

                <!-- TAB 2: ACTIVE TRADE STATS -->
                <div id="tab_pane_active" class="tab-pane" style="display:none;">
                    <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">📊 Selected Coin Details</div>
                    <div class="panel-card">
                        <div class="card-title">Current Asset</div>
                        <div class="card-value" id="active_tab_sym">BTCUSDT</div>
                        <div id="active_tab_pos_details" style="margin-top:8px; font-size:12px; color:#94a3b8; line-height:1.6;">
                            Loading trade details...
                        </div>
                    </div>
                </div>

                <!-- TAB 3: WATCHLIST -->
                <div id="tab_pane_watchlist" class="tab-pane" style="display:none;">
                    <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">🏢 Active Watchlist</div>
                    <div style="font-size:11px; color:#94a3b8; margin-bottom:8px;">Click any coin to switch chart immediately:</div>
                    {watchlist_rows_html}
                </div>

                <!-- TAB 4: BOT ENGINE & SAFETY -->
                <div id="tab_pane_engine" class="tab-pane" style="display:none;">
                    <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">⚙️ Engine & Safety Guard</div>
                    <div class="panel-card" style="line-height:1.7; font-size:12px;">
                        <div><b>Status:</b> <span style="color:#10b981;">● Active (24/7 Scanning)</span></div>
                        <div><b>Mode:</b> Bybit UTA Demo</div>
                        <div><b>ATR Multiplier:</b> <span style="color:#38bdf8; font-weight:700;">2.2x (Anti-Wick)</span></div>
                        <div><b>Selection:</b> <span style="color:#a78bfa; font-weight:700;">Best 3 Ranked (Gold Parity)</span></div>
                        <div><b>Max Positions:</b> 3 Concurrent Slots</div>
                        <div><b>Daily Drawdown Circuit:</b> 5.0% Max Loss</div>
                        <div><b>Uptime:</b> Since Nov 12 (~52 Hours)</div>
                        <div><b>Cloud Engine:</b> Frankfurt, Germany</div>
                    </div>
                </div>

                <!-- TAB 5: BTC & GOLD DUAL STATS (Image 5 & StockNow Style) -->
                <div id="tab_pane_stats" class="tab-pane" style="display:none;">
                    <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">🪙 Market Depth & Stats</div>
                    
                    <!-- 1. BTCUSDT STATS BOX -->
                    <div class="panel-card" style="margin-bottom:12px;">
                        <div style="display:flex; justify-content:space-between; align-items:flex-start;">
                            <div>
                                <span style="font-size:15px; font-weight:800; color:#f8fafc;">BTCUSDT.P</span>
                                <div style="font-size:10.5px; color:#64748b;">BTCUSDT Perpetual Contract • BYBIT</div>
                            </div>
                            <div style="text-align:right;">
                                <div style="font-size:16px; font-weight:800; color:#f8fafc;">${btc_last:,.1f} <span style="font-size:11px; color:#94a3b8;">USDT</span></div>
                                <div style="font-size:11.5px; font-weight:700; color:{'#34d399' if btc_chg>=0 else '#ef4444'};">{btc_diff:+,.1f} ({btc_chg:+.2f}%)</div>
                            </div>
                        </div>
                        <div style="font-size:10px; color:#34d399; font-weight:600; margin-top:2px;">● Market Open • 24/7 Futures</div>

                        <!-- Visual Day's Range Slider -->
                        <div style="margin: 10px 0 6px 0;">
                            <div style="display:flex; justify-content:space-between; font-size:10.5px; color:#94a3b8; font-weight:600;">
                                <span>${btc_low:,.0f}</span>
                                <span style="color:#64748b;">Day's Range</span>
                                <span>${btc_high:,.0f}</span>
                            </div>
                            <div style="height:6px; background:#1e293b; border-radius:3px; position:relative; margin-top:3px; overflow:hidden;">
                                <div style="position:absolute; left:0; width:{btc_day_pct:.1f}%; height:100%; background:linear-gradient(90deg, #3b82f6, #10b981); border-radius:3px;"></div>
                            </div>
                        </div>

                        <div class="stats-grid">
                            <div class="stat-box"><div class="stat-lbl">Open</div><div class="stat-val">${btc_open:,.0f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">High</div><div class="stat-val">${btc_high:,.0f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">Low</div><div class="stat-val">${btc_low:,.0f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">24h Vol</div><div class="stat-val">{btc_vol:,.0f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">Turnover</div><div class="stat-val">${btc_turnover:.2f}B</div></div>
                            <div class="stat-box"><div class="stat-lbl">Bot Setup</div><div class="stat-val" style="color:#10b981;">Active</div></div>
                        </div>
                    </div>

                    <!-- 2. XAUUSDT (GOLD) STATS BOX -->
                    <div class="panel-card">
                        <div style="display:flex; justify-content:space-between; align-items:flex-start;">
                            <div>
                                <span style="font-size:15px; font-weight:800; color:#f8fafc;">🥇 XAUUSDT.P</span>
                                <div style="font-size:10.5px; color:#64748b;">Gold Perpetual Contract • BYBIT</div>
                            </div>
                            <div style="text-align:right;">
                                <div style="font-size:16px; font-weight:800; color:#f8fafc;">${xau_last:,.2f} <span style="font-size:11px; color:#94a3b8;">USDT</span></div>
                                <div style="font-size:11.5px; font-weight:700; color:{'#34d399' if xau_chg>=0 else '#ef4444'};">{xau_diff:+,.2f} ({xau_chg:+.2f}%)</div>
                            </div>
                        </div>
                        <div style="font-size:10px; color:#34d399; font-weight:600; margin-top:2px;">● Market Open • Commodity Perp</div>

                        <!-- Visual Day's Range Slider -->
                        <div style="margin: 10px 0 6px 0;">
                            <div style="display:flex; justify-content:space-between; font-size:10.5px; color:#94a3b8; font-weight:600;">
                                <span>${xau_low:,.2f}</span>
                                <span style="color:#64748b;">Day's Range</span>
                                <span>${xau_high:,.2f}</span>
                            </div>
                            <div style="height:6px; background:#1e293b; border-radius:3px; position:relative; margin-top:3px; overflow:hidden;">
                                <div style="position:absolute; left:0; width:{xau_day_pct:.1f}%; height:100%; background:linear-gradient(90deg, #f59e0b, #10b981); border-radius:3px;"></div>
                            </div>
                        </div>

                        <div class="stats-grid">
                            <div class="stat-box"><div class="stat-lbl">Open</div><div class="stat-val">${xau_open:,.2f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">High</div><div class="stat-val">${xau_high:,.2f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">Low</div><div class="stat-val">${xau_low:,.2f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">24h Vol</div><div class="stat-val">{xau_vol:,.0f}</div></div>
                            <div class="stat-box"><div class="stat-lbl">Turnover</div><div class="stat-val">${xau_turnover:.1f}M</div></div>
                            <div class="stat-box"><div class="stat-lbl">Bot Setup</div><div class="stat-val" style="color:#a78bfa;">Ranked</div></div>
                        </div>
                    </div>
                </div>

                <!-- TAB 6: TRADING JOURNAL & DAY-WISE LEDGER -->
                <div id="tab_pane_journal" class="tab-pane" style="display:none;">
                    <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">📖 Journal & Daily Ledger</div>
                    
                    <!-- Action Download Buttons -->
                    <div style="display:flex; gap:5px; margin-bottom:8px;">
                        <a href="/download-daily-ledger" class="btn" style="flex:1; padding:5px 6px; font-size:10.5px;">📅 Ledger CSV</a>
                        <a href="/download-journal" class="btn btn-outline" style="flex:1; padding:5px 6px; font-size:10.5px;">📥 Trades CSV</a>
                        <a href="/download-executions" class="btn btn-outline" style="flex:1; padding:5px 6px; font-size:10.5px;">📜 Fills CSV</a>
                    </div>

                    <!-- Sub-view Segmented Switcher: Daily Ledger vs Individual Trades -->
                    <div class="segmented-control" style="margin-bottom:8px;">
                        <button id="btn_journal_ledger" class="segment-btn active" onclick="switchJournalSubView('ledger')">📅 Daily Ledger</button>
                        <button id="btn_journal_history" class="segment-btn" onclick="switchJournalSubView('history')">📜 Trade History</button>
                    </div>

                    <!-- VIEW 1: DAILY LEDGER -->
                    <div id="journal_sub_ledger">
                        <!-- All-time Summary Banner -->
                        <div class="panel-card" style="margin-bottom:8px; padding:10px;">
                            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                                <span style="font-size:11px; font-weight:700; color:#94a3b8; text-transform:uppercase;">All-Time Aggregate</span>
                                <span style="font-size:12px; font-weight:800; color:{all_net_color};">{all_net_pnl:+,.2f} USDT</span>
                            </div>
                            <div style="font-size:11px; color:#f8fafc; font-weight:600; display:flex; justify-content:space-between;">
                                <span>{all_trades_count} Trades</span>
                                <span><span style="color:#34d399;">{all_tp} TP</span> • <span style="color:#ef4444;">{all_sl} SL</span> • <span style="color:#94a3b8;">{all_be} BE</span></span>
                            </div>
                            <div style="display:flex; justify-content:space-between; margin-top:5px; font-size:10.5px; border-top:1px solid #1e293b; padding-top:4px;">
                                <span style="color:#34d399; font-weight:600;">+Inflow: +${all_gw:,.2f}</span>
                                <span style="color:#ef4444; font-weight:600;">-Outflow: -${all_gl:,.2f}</span>
                            </div>
                        </div>

                        <!-- Daily Ledger Table -->
                        <div style="overflow-x:auto;">
                            <table style="margin:0; font-size:11px;">
                                <thead>
                                    <tr>
                                        <th>Date</th>
                                        <th style="text-align:center;">Trd</th>
                                        <th style="text-align:center;">TP / SL / BE</th>
                                        <th style="text-align:right;">+Inflow</th>
                                        <th style="text-align:right;">-Outflow</th>
                                        <th style="text-align:right;">Net PnL</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {daily_ledger_rows_html}
                                </tbody>
                            </table>
                        </div>
                    </div>

                    <!-- VIEW 2: INDIVIDUAL TRADES -->
                    <div id="journal_sub_history" style="display:none;">
                        <div style="overflow-x:auto;">
                            <table style="margin:0; font-size:11px;">
                                <thead>
                                    <tr>
                                        <th>Time</th>
                                        <th>Coin</th>
                                        <th>Side</th>
                                        <th>Size</th>
                                        <th>PnL</th>
                                        <th>Result</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {closed_rows_html}
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>

            </div>

            <!-- VERTICAL ICON DOCK (StockNow Right Strip) -->
            <div class="icon-dock">
                <button class="dock-btn active" onclick="switchSidebarTab('portfolio', this)">
                    💼<span class="tooltip">Portfolio & PnL</span>
                </button>
                <button class="dock-btn" onclick="switchSidebarTab('active', this)">
                    📊<span class="tooltip">Active Trade</span>
                </button>
                <button class="dock-btn" onclick="switchSidebarTab('watchlist', this)">
                    🏢<span class="tooltip">Watchlist</span>
                </button>
                <button class="dock-btn" onclick="switchSidebarTab('engine', this)">
                    ⚙️<span class="tooltip">Engine & Risk</span>
                </button>
                <button class="dock-btn" onclick="switchSidebarTab('stats', this)">
                    🪙<span class="tooltip">BTC & Gold Stats</span>
                </button>
                <button class="dock-btn" onclick="switchSidebarTab('journal', this)">
                    📖<span class="tooltip">Trading Journal</span>
                </button>
            </div>
        </div>

        <div class="footer">
            Live Websocket Data • Bybit V5 Linear Perpetual Futures • Hosted on Render (Frankfurt)
        </div>

        <script>
            var activePositions = {pos_map_json};
            var currentSymbol = "BTCUSDT";
            var currentInterval = "15";
            var chartCandles = null;
            var chartVol = null;
            var chartRsi = null;
            var chartMacd = null;
            var candleSeries = null;
            var maSeries = null;
            var volSeries = null;
            var volSmaSeries = null;
            var rsiSeries = null;
            var macdHistSeries = null;
            var macdLineSeries = null;
            var macdSigSeries = null;
            var entryLine = null;
            var tpLine = null;
            var slLine = null;

            function calculateEMA(candles, period) {{
                if (!candles || candles.length === 0) return [];
                var k = 2 / (period + 1);
                var emaArray = [];
                var ema = candles[0].close;
                for (var i = 0; i < candles.length; i++) {{
                    if (i < period) {{
                        ema = (ema * i + candles[i].close) / (i + 1);
                    }} else {{
                        ema = candles[i].close * k + ema * (1 - k);
                    }}
                    emaArray.push({{ time: candles[i].time, value: ema }});
                }}
                return emaArray;
            }}

            function calculateVolumeSeries(candles) {{
                if (!candles || candles.length === 0) return {{ volBars: [], volSma: [] }};
                var volBars = [];
                var volSma = [];
                var period = 20;
                var runningVol = 0;
                for (var i = 0; i < candles.length; i++) {{
                    var c = candles[i];
                    var isUp = c.close >= c.open;
                    volBars.push({{
                        time: c.time,
                        value: c.volume,
                        color: isUp ? 'rgba(16, 185, 129, 0.55)' : 'rgba(239, 68, 68, 0.55)'
                    }});
                    runningVol += c.volume;
                    if (i >= period) {{
                        runningVol -= candles[i - period].volume;
                        volSma.push({{ time: c.time, value: runningVol / period }});
                    }} else {{
                        volSma.push({{ time: c.time, value: runningVol / (i + 1) }});
                    }}
                }}
                return {{ volBars: volBars, volSma: volSma }};
            }}

            function calculateRSI(candles, period) {{
                if (!candles || candles.length <= period) return [];
                var rsiArray = [];
                var gains = 0, losses = 0;
                for (var i = 1; i <= period; i++) {{
                    var diff = candles[i].close - candles[i - 1].close;
                    if (diff >= 0) gains += diff; else losses -= diff;
                }}
                var avgGain = gains / period;
                var avgLoss = losses / period;
                var rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
                var rsi = 100 - (100 / (1 + rs));
                rsiArray.push({{ time: candles[period].time, value: rsi }});

                for (var i = period + 1; i < candles.length; i++) {{
                    var diff = candles[i].close - candles[i - 1].close;
                    var gain = diff > 0 ? diff : 0;
                    var loss = diff < 0 ? -diff : 0;
                    avgGain = (avgGain * (period - 1) + gain) / period;
                    avgLoss = (avgLoss * (period - 1) + loss) / period;
                    rs = avgLoss === 0 ? 100 : avgGain / avgLoss;
                    rsi = 100 - (100 / (1 + rs));
                    rsiArray.push({{ time: candles[i].time, value: rsi }});
                }}
                return rsiArray;
            }}

            function calculateMACD(candles) {{
                if (!candles || candles.length < 26) return {{ macd: [], signal: [], hist: [] }};
                var ema12 = calculateEMA(candles, 12);
                var ema26 = calculateEMA(candles, 26);
                var macdLine = [];
                for (var i = 0; i < candles.length; i++) {{
                    if (i < 25) continue;
                    var diff = ema12[i].value - ema26[i].value;
                    macdLine.push({{ time: candles[i].time, value: diff }});
                }}
                var k = 2 / (9 + 1);
                var signalLine = [];
                var histBars = [];
                if (macdLine.length > 0) {{
                    var sigEma = macdLine[0].value;
                    for (var j = 0; j < macdLine.length; j++) {{
                        if (j < 9) {{
                            sigEma = (sigEma * j + macdLine[j].value) / (j + 1);
                        }} else {{
                            sigEma = macdLine[j].value * k + sigEma * (1 - k);
                        }}
                        signalLine.push({{ time: macdLine[j].time, value: sigEma }});
                        var h = macdLine[j].value - sigEma;
                        histBars.push({{
                            time: macdLine[j].time,
                            value: h,
                            color: h >= 0 ? 'rgba(16, 185, 129, 0.7)' : 'rgba(239, 68, 68, 0.7)'
                        }});
                    }}
                }}
                return {{ macd: macdLine, signal: signalLine, hist: histBars }};
            }}

            function initChart() {{
                var container = document.getElementById("lw_chart_container");
                if (!container) return;
                container.innerHTML = `
                    <div id="pane_candles_box" style="position:relative; width:100%; height:380px;">
                        <div id="pane_candles" style="width:100%; height:100%;"></div>
                    </div>
                    <div id="pane_vol_box" style="position:relative; width:100%; height:110px; border-top:1px solid #1e293b;">
                        <div style="position:absolute; top:4px; left:10px; font-size:11px; font-weight:700; color:#06b6d4; z-index:10; pointer-events:none; background:rgba(15,23,42,0.85); padding:1px 6px; border-radius:3px;">Volume (20 SMA)</div>
                        <div id="pane_vol" style="width:100%; height:100%;"></div>
                    </div>
                    <div id="pane_rsi_box" style="position:relative; width:100%; height:110px; border-top:1px solid #1e293b;">
                        <div style="position:absolute; top:4px; left:10px; font-size:11px; font-weight:700; color:#a855f7; z-index:10; pointer-events:none; background:rgba(15,23,42,0.85); padding:1px 6px; border-radius:3px;">RSI (14)</div>
                        <div id="pane_rsi" style="width:100%; height:100%;"></div>
                    </div>
                    <div id="pane_macd_box" style="position:relative; width:100%; height:160px; border-top:1px solid #1e293b;">
                        <div style="position:absolute; top:4px; left:10px; font-size:11px; font-weight:700; color:#38bdf8; z-index:10; pointer-events:none; background:rgba(15,23,42,0.85); padding:1px 6px; border-radius:3px;">MACD (12, 26, 9)</div>
                        <div id="pane_macd" style="width:100%; height:100%;"></div>
                    </div>
                `;

                var w = container.clientWidth || 1000;
                var commonLayout = {{
                    background: {{ type: "solid", color: "#111827" }},
                    textColor: "#94a3b8",
                }};
                var commonGrid = {{
                    vertLines: {{ color: "rgba(30, 41, 59, 0.35)" }},
                    horzLines: {{ color: "rgba(30, 41, 59, 0.35)" }},
                }};
                var commonCrosshair = {{
                    mode: LightweightCharts.CrosshairMode.Normal,
                }};

                // 1. Candlestick Chart (Top Pane: 380px)
                chartCandles = LightweightCharts.createChart(document.getElementById("pane_candles"), {{
                    width: w,
                    height: 380,
                    layout: commonLayout,
                    grid: commonGrid,
                    crosshair: commonCrosshair,
                    rightPriceScale: {{
                        borderColor: "#334155",
                        minimumWidth: 85,
                        autoScale: true,
                    }},
                    timeScale: {{
                        visible: false,
                    }},
                }});

                candleSeries = chartCandles.addCandlestickSeries({{
                    upColor: "#10b981",
                    downColor: "#ef4444",
                    borderVisible: false,
                    wickUpColor: "#10b981",
                    wickDownColor: "#ef4444",
                }});

                maSeries = chartCandles.addLineSeries({{
                    color: "#38bdf8",
                    lineWidth: 1.5,
                }});

                // 2. Volume Chart (Sub-Pane 2: 110px)
                chartVol = LightweightCharts.createChart(document.getElementById("pane_vol"), {{
                    width: w,
                    height: 110,
                    layout: commonLayout,
                    grid: commonGrid,
                    crosshair: commonCrosshair,
                    rightPriceScale: {{
                        borderColor: "#334155",
                        minimumWidth: 85,
                        autoScale: true,
                        scaleMargins: {{
                            top: 0.15,
                            bottom: 0.0,
                        }},
                    }},
                    timeScale: {{
                        visible: false,
                    }},
                }});

                volSeries = chartVol.addHistogramSeries({{
                    priceFormat: {{ type: 'volume' }},
                }});
                volSmaSeries = chartVol.addLineSeries({{
                    color: "#06b6d4",
                    lineWidth: 1.5,
                }});

                // 3. RSI Chart (Sub-Pane 3: 110px)
                chartRsi = LightweightCharts.createChart(document.getElementById("pane_rsi"), {{
                    width: w,
                    height: 110,
                    layout: commonLayout,
                    grid: commonGrid,
                    crosshair: commonCrosshair,
                    rightPriceScale: {{
                        borderColor: "#334155",
                        minimumWidth: 85,
                        autoScale: true,
                        scaleMargins: {{
                            top: 0.1,
                            bottom: 0.1,
                        }},
                    }},
                    timeScale: {{
                        visible: false,
                    }},
                }});

                rsiSeries = chartRsi.addLineSeries({{
                    color: "#a855f7",
                    lineWidth: 2,
                }});

                rsiSeries.createPriceLine({{
                    price: 70,
                    color: "rgba(239, 68, 68, 0.7)",
                    lineWidth: 1,
                    lineStyle: LightweightCharts.LineStyle.Dashed,
                    axisLabelVisible: true,
                    title: "70 OB",
                }});
                rsiSeries.createPriceLine({{
                    price: 30,
                    color: "rgba(16, 185, 129, 0.7)",
                    lineWidth: 1,
                    lineStyle: LightweightCharts.LineStyle.Dashed,
                    axisLabelVisible: true,
                    title: "30 OS",
                }});

                // 4. MACD Chart (Sub-Pane 4: 160px with bottom TimeScale)
                chartMacd = LightweightCharts.createChart(document.getElementById("pane_macd"), {{
                    width: w,
                    height: 160,
                    layout: commonLayout,
                    grid: commonGrid,
                    crosshair: commonCrosshair,
                    rightPriceScale: {{
                        borderColor: "#334155",
                        minimumWidth: 85,
                        autoScale: true,
                        scaleMargins: {{
                            top: 0.1,
                            bottom: 0.1,
                        }},
                    }},
                    timeScale: {{
                        visible: true,
                        borderColor: "#334155",
                        timeVisible: true,
                        secondsVisible: false,
                    }},
                }});

                macdHistSeries = chartMacd.addHistogramSeries({{}});
                macdLineSeries = chartMacd.addLineSeries({{
                    color: "#38bdf8",
                    lineWidth: 1.5,
                }});
                macdSigSeries = chartMacd.addLineSeries({{
                    color: "#f97316",
                    lineWidth: 1.5,
                }});
                macdLineSeries.createPriceLine({{
                    price: 0,
                    color: "rgba(148, 163, 184, 0.35)",
                    lineWidth: 1,
                    lineStyle: LightweightCharts.LineStyle.Solid,
                    axisLabelVisible: false,
                }});

                // Synchronize Time Scale Scrolling & Zooming across all 4 panes
                var allCharts = [chartCandles, chartVol, chartRsi, chartMacd];
                var isSyncing = false;

                allCharts.forEach(function(c) {{
                    c.timeScale().subscribeVisibleLogicalRangeChange(function(range) {{
                        if (isSyncing || !range) return;
                        isSyncing = true;
                        allCharts.forEach(function(other) {{
                            if (other !== c) {{
                                try {{
                                    other.timeScale().setVisibleLogicalRange(range);
                                }} catch(e) {{}}
                            }}
                        }});
                        isSyncing = false;
                    }});
                }});

                // Synchronize Crosshairs & Hover Legend across all 4 panes
                var isCrosshairSyncing = false;
                allCharts.forEach(function(c, cIdx) {{
                    c.subscribeCrosshairMove(function(param) {{
                        if (!param || !param.time || !param.point) {{
                            if (!isCrosshairSyncing) {{
                                isCrosshairSyncing = true;
                                allCharts.forEach(function(other) {{
                                    if (other !== c) {{
                                        try {{ other.clearCrosshairPosition(); }} catch(e) {{}}
                                    }}
                                }});
                                isCrosshairSyncing = false;
                            }}
                            return;
                        }}

                        if (!isCrosshairSyncing) {{
                            isCrosshairSyncing = true;
                            allCharts.forEach(function(other, oIdx) {{
                                if (other !== c) {{
                                    try {{
                                        var targetSeries = (oIdx === 0 ? candleSeries : (oIdx === 1 ? volSeries : (oIdx === 2 ? rsiSeries : macdLineSeries)));
                                        var val = 0;
                                        if (param.seriesPrices) {{
                                            var p = param.seriesPrices.get(targetSeries);
                                            if (p !== undefined && p !== null) {{
                                                val = typeof p === "object" ? (p.close || 0) : p;
                                            }}
                                        }}
                                        other.setCrosshairPosition(val, param.time, targetSeries);
                                    }} catch(e) {{}}
                                }}
                            }});
                            isCrosshairSyncing = false;
                        }}

                        var legendEl = document.getElementById("ohlc_legend");
                        if (legendEl && candleSeries) {{
                            var cPrice = param.seriesPrices ? param.seriesPrices.get(candleSeries) : null;
                            if (cPrice) {{
                                var o = Number(cPrice.open).toLocaleString(undefined, {{minimumFractionDigits: 2, maximumFractionDigits: 4}});
                                var h = Number(cPrice.high).toLocaleString(undefined, {{minimumFractionDigits: 2, maximumFractionDigits: 4}});
                                var l = Number(cPrice.low).toLocaleString(undefined, {{minimumFractionDigits: 2, maximumFractionDigits: 4}});
                                var cVal = Number(cPrice.close).toLocaleString(undefined, {{minimumFractionDigits: 2, maximumFractionDigits: 4}});
                                var diff = cPrice.close - cPrice.open;
                                var chg = (((diff) / cPrice.open) * 100).toFixed(2);
                                var chgColor = diff >= 0 ? "#34d399" : "#f87171";

                                var txt = "<b>O:</b> $" + o + " | <b>H:</b> $" + h + " | <b>L:</b> $" + l + " | <b>C:</b> $" + cVal +
                                    " | <span style='color:" + chgColor + "; font-weight:700;'>" + (diff >= 0 ? "+" : "") + chg + "%</span>";
                                
                                var v = param.seriesPrices ? param.seriesPrices.get(volSeries) : null;
                                var r = param.seriesPrices ? param.seriesPrices.get(rsiSeries) : null;
                                var m = param.seriesPrices ? param.seriesPrices.get(macdLineSeries) : null;

                                if (v !== undefined && v !== null) txt += " | <span style='color:#06b6d4; font-weight:600;'>Vol: " + Number(v).toLocaleString(undefined, {{maximumFractionDigits: 1}}) + "</span>";
                                if (r !== undefined && r !== null) txt += " | <span style='color:#a855f7; font-weight:600;'>RSI: " + Number(r).toFixed(1) + "</span>";
                                if (m !== undefined && m !== null) txt += " | <span style='color:#38bdf8; font-weight:600;'>MACD: " + Number(m).toFixed(2) + "</span>";
                                legendEl.innerHTML = txt;
                            }}
                        }}
                    }});
                }});

                window.addEventListener("resize", function() {{
                    var container = document.getElementById("lw_chart_container");
                    if (!container) return;
                    var w = container.clientWidth;
                    if (chartCandles) chartCandles.applyOptions({{ width: w }});
                    if (chartVol) chartVol.applyOptions({{ width: w }});
                    if (chartRsi) chartRsi.applyOptions({{ width: w }});
                    if (chartMacd) chartMacd.applyOptions({{ width: w }});
                }});
            }}

            function loadCandlesAndMarkers(symbol, interval) {{
                interval = interval || currentInterval;
                var infoEl = document.getElementById("posStatusText");
                var titleEl = document.getElementById("chartSymbolTitle");
                var badgeEl = document.getElementById("chartIntervalBadge");
                var activeTabSym = document.getElementById("active_tab_sym");
                var activeTabDetails = document.getElementById("active_tab_pos_details");

                if (titleEl) titleEl.innerText = symbol;
                if (badgeEl) badgeEl.innerText = interval === "15" ? "15m" : (interval === "60" ? "1H" : "4H");
                if (activeTabSym) activeTabSym.innerText = symbol;

                if (infoEl) infoEl.innerHTML = "Fetching " + symbol + " (" + (interval === "15" ? "15m" : (interval === "60" ? "1H" : "4H")) + ") candles & active trade markers...";

                fetch("/api/kline?symbol=" + symbol + "&interval=" + interval + "&limit=200")
                    .then(function(res) {{ return res.json(); }})
                    .then(function(data) {{
                        if (data.candles && data.candles.length > 0) {{
                            candleSeries.setData(data.candles);

                            // Set Indicators: EMA, Volume, RSI, MACD
                            maSeries.setData(calculateEMA(data.candles, 20));

                            var vData = calculateVolumeSeries(data.candles);
                            volSeries.setData(vData.volBars);
                            volSmaSeries.setData(vData.volSma);

                            rsiSeries.setData(calculateRSI(data.candles, 14));

                            var mData = calculateMACD(data.candles);
                            macdHistSeries.setData(mData.hist);
                            macdLineSeries.setData(mData.macd);
                            macdSigSeries.setData(mData.signal);

                            // Remove existing trade marker lines
                            if (entryLine) {{ candleSeries.removePriceLine(entryLine); entryLine = null; }}
                            if (tpLine) {{ candleSeries.removePriceLine(tpLine); tpLine = null; }}
                            if (slLine) {{ candleSeries.removePriceLine(slLine); slLine = null; }}

                            // If there is an active open position for this symbol, draw the markers directly on candles!
                            if (activePositions[symbol]) {{
                                var p = activePositions[symbol];
                                var side = p.side.toUpperCase();
                                var isLong = side === "BUY" || side === "LONG";
                                var pnlColor = p.pnl >= 0 ? "#34d399" : "#f87171";

                                // 1. Solid Blue Entry Line on Candles
                                entryLine = candleSeries.createPriceLine({{
                                    price: p.entry,
                                    color: "#38bdf8",
                                    lineWidth: 2,
                                    lineStyle: LightweightCharts.LineStyle.Solid,
                                    axisLabelVisible: true,
                                    title: "🔵 ENTRY (" + side + " " + p.size + "): $" + Number(p.entry).toLocaleString(),
                                }});

                                // 2. Dashed Green Take Profit Line on Candles
                                if (p.tp && p.tp > 0) {{
                                    tpLine = candleSeries.createPriceLine({{
                                        price: p.tp,
                                        color: "#10b981",
                                        lineWidth: 2,
                                        lineStyle: LightweightCharts.LineStyle.Dashed,
                                        axisLabelVisible: true,
                                        title: "🟢 TAKE PROFIT: $" + Number(p.tp).toLocaleString(),
                                    }});
                                }}

                                // 3. Dashed Red Stop Loss Line on Candles
                                if (p.sl && p.sl > 0) {{
                                    slLine = candleSeries.createPriceLine({{
                                        price: p.sl,
                                        color: "#ef4444",
                                        lineWidth: 2,
                                        lineStyle: LightweightCharts.LineStyle.Dashed,
                                        axisLabelVisible: true,
                                        title: "🔴 STOP LOSS: $" + Number(p.sl).toLocaleString(),
                                    }});
                                }}

                                if (infoEl) {{
                                    infoEl.innerHTML = "<b style='color:" + (isLong ? "#34d399" : "#f87171") + ";'>[ACTIVE POSITION RUNNING]</b> " +
                                        symbol + " (" + side + " " + p.size + ") | " +
                                        "<b>Entry:</b> $" + Number(p.entry).toLocaleString() + " | " +
                                        "<b style='color:#34d399;'>TP:</b> $" + Number(p.tp).toLocaleString() + " | " +
                                        "<b style='color:#f87171;'>SL:</b> $" + Number(p.sl).toLocaleString() + " | " +
                                        "<b>Unrealized PnL:</b> <span style='color:" + pnlColor + "; font-weight:700;'>" + (p.pnl >= 0 ? "+" : "") + Number(p.pnl).toFixed(2) + " USDT</span>";
                                }}

                                if (activeTabDetails) {{
                                    activeTabDetails.innerHTML = 
                                        "<div><b>Position:</b> <span style='color:" + (isLong ? "#34d399" : "#f87171") + "; font-weight:700;'>" + side + " " + p.size + "</span></div>" +
                                        "<div><b>Entry Price:</b> $" + Number(p.entry).toLocaleString() + "</div>" +
                                        "<div><b>Mark Price:</b> $" + Number(p.mark).toLocaleString() + "</div>" +
                                        "<div><b>Take Profit:</b> <span style='color:#34d399;'>$" + Number(p.tp).toLocaleString() + "</span></div>" +
                                        "<div><b>Stop Loss:</b> <span style='color:#f87171;'>$" + Number(p.sl).toLocaleString() + "</span></div>" +
                                        "<div><b>Unrealized PnL:</b> <span style='color:" + pnlColor + "; font-weight:800; font-size:14px;'>" + (p.pnl >= 0 ? "+" : "") + Number(p.pnl).toFixed(2) + " USDT</span></div>";
                                }}
                            }} else {{
                                if (infoEl) {{
                                    infoEl.innerHTML = "<b>" + symbol + "</b>: Scanning market 24/7 (No active open position on this symbol)";
                                }}
                                if (activeTabDetails) {{
                                    activeTabDetails.innerHTML = "<div style='color:#64748b; font-style:italic;'>No active trade running on " + symbol + " right now. Bot is actively scanning for high-scoring setups.</div>";
                                }}
                            }}

                            // Display last 55-60 candles nicely spaced across all 4 panes
                            var total = data.candles.length;
                            if (total > 50) {{
                                var r = {{
                                    from: total - 50,
                                    to: total
                                }};
                                if (chartCandles) chartCandles.timeScale().setVisibleLogicalRange(r);
                                if (chartVol) chartVol.timeScale().setVisibleLogicalRange(r);
                                if (chartRsi) chartRsi.timeScale().setVisibleLogicalRange(r);
                                if (chartMacd) chartMacd.timeScale().setVisibleLogicalRange(r);
                            }} else {{
                                if (chartCandles) chartCandles.timeScale().fitContent();
                                if (chartVol) chartVol.timeScale().fitContent();
                                if (chartRsi) chartRsi.timeScale().fitContent();
                                if (chartMacd) chartMacd.timeScale().fitContent();
                            }}
                        }} else {{
                            if (infoEl) infoEl.innerHTML = "No candle data returned for " + symbol;
                        }}
                    }})
                    .catch(function(err) {{
                        if (infoEl) infoEl.innerHTML = "Error loading candles: " + err;
                    }});
            }}

            function switchSymbol(symbol, btnEl) {{
                currentSymbol = symbol;
                var buttons = document.querySelectorAll("#symbolTabs .tab-btn");
                buttons.forEach(function(b) {{ b.classList.remove("active"); }});
                if (btnEl) {{
                    btnEl.classList.add("active");
                }} else {{
                    buttons.forEach(function(b) {{
                        if (b.innerText.indexOf(symbol) !== -1 || (symbol === "XAUUSDT" && b.innerText.indexOf("Gold") !== -1)) {{
                            b.classList.add("active");
                        }}
                    }});
                }}
                loadCandlesAndMarkers(symbol, currentInterval);
            }}

            function switchInterval(interval, btnEl) {{
                currentInterval = interval;
                var buttons = document.querySelectorAll(".tf-toolbar .tf-btn");
                buttons.forEach(function(b) {{ b.classList.remove("active"); }});
                if (btnEl) btnEl.classList.add("active");
                loadCandlesAndMarkers(currentSymbol, currentInterval);
            }}

            /* Slide-over Drawer Controls */
            function toggleDrawer() {{
                var drawer = document.getElementById("sidebarDrawer");
                var backdrop = document.getElementById("drawerBackdrop");
                var btn = document.getElementById("drawerToggleBtn");
                if (!drawer) return;
                var isOpen = drawer.classList.contains("open");
                if (isOpen) {{
                    drawer.classList.remove("open");
                    if (backdrop) backdrop.classList.remove("active");
                    if (btn) {{
                        btn.innerHTML = "◨ Show Sidebar";
                        btn.className = "btn btn-outline";
                    }}
                }} else {{
                    drawer.classList.add("open");
                    if (backdrop) backdrop.classList.add("active");
                    if (btn) {{
                        btn.innerHTML = "◨ Hide Sidebar";
                        btn.className = "btn";
                    }}
                }}
            }}

            function openDrawer() {{
                var drawer = document.getElementById("sidebarDrawer");
                if (drawer && !drawer.classList.contains("open")) toggleDrawer();
            }}

            function closeDrawer() {{
                var drawer = document.getElementById("sidebarDrawer");
                if (drawer && drawer.classList.contains("open")) toggleDrawer();
            }}

            document.addEventListener("keydown", function(e) {{
                if (e.key === "Escape") closeDrawer();
            }});

            /* Sidebar Tabs Switcher */
            function switchSidebarTab(tabName, btnEl) {{
                var panes = document.querySelectorAll(".sidebar-content .tab-pane");
                panes.forEach(function(p) {{ p.style.display = "none"; }});

                var activePane = document.getElementById("tab_pane_" + tabName);
                if (activePane) activePane.style.display = "block";

                var dockBtns = document.querySelectorAll(".icon-dock .dock-btn");
                dockBtns.forEach(function(b) {{ b.classList.remove("active"); }});
                if (btnEl) btnEl.classList.add("active");
            }}

            /* Portfolio Today vs Total Toggle */
            function switchPortfolioView(viewType) {{
                var todayCard = document.getElementById("card_today_metrics");
                var totalCard = document.getElementById("card_total_metrics");
                var btnToday = document.getElementById("btn_today_view");
                var btnTotal = document.getElementById("btn_total_view");

                if (viewType === 'today') {{
                    todayCard.style.display = "block";
                    totalCard.style.display = "none";
                    btnToday.classList.add("active");
                    btnTotal.classList.remove("active");
                }} else {{
                    todayCard.style.display = "none";
                    totalCard.style.display = "block";
                    btnTotal.classList.add("active");
                    btnToday.classList.remove("active");
                }}
            }}

            /* Journal Sub-View Toggle (Daily Ledger vs Trade History) */
            function switchJournalSubView(viewType) {{
                var ledgerView = document.getElementById("journal_sub_ledger");
                var historyView = document.getElementById("journal_sub_history");
                var btnLedger = document.getElementById("btn_journal_ledger");
                var btnHistory = document.getElementById("btn_journal_history");

                if (viewType === 'ledger') {{
                    if (ledgerView) ledgerView.style.display = "block";
                    if (historyView) historyView.style.display = "none";
                    if (btnLedger) btnLedger.classList.add("active");
                    if (btnHistory) btnHistory.classList.remove("active");
                }} else {{
                    if (ledgerView) ledgerView.style.display = "none";
                    if (historyView) historyView.style.display = "block";
                    if (btnHistory) btnHistory.classList.add("active");
                    if (btnLedger) btnLedger.classList.remove("active");
                }}
            }}

            document.addEventListener("DOMContentLoaded", function() {{
                initChart();
                loadCandlesAndMarkers("BTCUSDT", "15");
                setInterval(function() {{
                    loadCandlesAndMarkers(currentSymbol, currentInterval);
                }}, 15000);
            }});
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
