#!/usr/bin/env python3
"""FastAPI Web Server for Render Keep-Alive, Public Kline Proxy & Live Dashboard.

Provides:
- Full-Page Official TradingView Advanced Real-Time Terminal (StockNow parity)
- Collapsible Sidebar with Hide/Unhide toggle
- 6 Dedicated Tabs in a StockNow-style vertical icon dock:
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
            resp = broker.session.get_closed_pnl(category="linear", limit=50)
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


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.get("/journal", response_class=HTMLResponse)
def index():
    """Full-Page TradingView Terminal with 6-Tab Collapsible StockNow-Style Sidebar."""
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

    # 2. Build Closed Trades Table
    closed_rows_html = ""
    if not closed_trades:
        closed_rows_html = "<tr><td colspan='8' style='text-align:center; padding: 18px; color: #94a3b8;'>No closed trades recorded yet.</td></tr>"
    else:
        for t in closed_trades[:25]:
            ts = int(t.get("updatedTime", 0)) / 1000
            dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%m-%d %H:%M") if ts else "-"
            side = t.get("side", "").upper()
            is_buy = side in ("BUY", "LONG")
            side_badge = f"<span style='background:{'#065f46' if is_buy else '#7f1d1d'}; color:{'#34d399' if is_buy else '#f87171'}; padding:2px 5px; border-radius:3px; font-size:11px;'>{side}</span>"
            pnl = float(t.get("closedPnl", 0))
            pnl_color = "#10b981" if pnl > 0 else "#ef4444"
            status_badge = "<span style='background:#065f46; color:#34d399; padding:2px 5px; border-radius:3px; font-weight:700; font-size:10px;'>WIN</span>" if pnl > 0 else "<span style='background:#7f1d1d; color:#f87171; padding:2px 5px; border-radius:3px; font-weight:700; font-size:10px;'>LOSS</span>"

            closed_rows_html += f"""
            <tr>
                <td style='color:#94a3b8; font-size:11px;'>{dt_str}</td>
                <td><strong>#{t.get('symbol')}</strong></td>
                <td>{side_badge}</td>
                <td>{t.get('closedSize')}</td>
                <td>${float(t.get('avgEntryPrice', 0)):,.2f}</td>
                <td>${float(t.get('avgExitPrice', 0)):,.2f}</td>
                <td style='color:{pnl_color}; font-weight:bold;'>{pnl:+,.2f}</td>
                <td>{status_badge}</td>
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
    btc_turnover = float(btc_t.get("turnover24h", 0)) / 1_000_000_000.0  # In Billions

    xau_t = tickers.get("XAUUSDT", {})
    xau_last = float(xau_t.get("lastPrice", 3850.0))
    xau_chg = float(xau_t.get("price24hPcnt", 0)) * 100
    xau_high = float(xau_t.get("highPrice24h", 0))
    xau_low = float(xau_t.get("lowPrice24h", 0))
    xau_open = float(xau_t.get("prevPrice24h", 0))
    xau_vol = float(xau_t.get("volume24h", 0))
    xau_turnover = float(xau_t.get("turnover24h", 0)) / 1_000_000.0  # In Millions

    html = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Bybit Autonomous Trading Bot</title>
        <!-- TradingView Advanced Real-Time Chart Widget -->
        <script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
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
            .btn-toggle {{ background: #1e293b; border: 1px solid #3b82f6; color: #60a5fa; font-weight: 700; }}
            .btn-toggle:hover {{ background: #2563eb; color: #ffffff; }}
            
            /* Symbol Switcher Tabs */
            .symbol-tabs {{ display: flex; gap: 5px; flex-wrap: wrap; }}
            .tab-btn {{ background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 5px 10px; border-radius: 5px; font-size: 12px; font-weight: 600; cursor: pointer; transition: all 0.15s; }}
            .tab-btn:hover {{ background: #334155; color: #f8fafc; }}
            .tab-btn.active {{ background: #2563eb; color: #ffffff; border-color: #3b82f6; }}

            /* Master Layout Container */
            .layout-container {{ display: flex; width: 100%; }}
            .main-column {{ width: 100%; flex: 1; min-width: 0; }}
            
            /* Slide-over Drawer (Option 2: 100% Clean Full Screen Chart) */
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

            /* Left Content of Sidebar Drawer */
            .sidebar-content {{ flex: 1; min-width: 0; padding: 14px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }}
            
            /* Vertical Icon Dock (Rightmost Strip like StockNow) */
            .icon-dock {{ width: 48px; min-width: 48px; background: #0f172a; border-left: 1px solid #1e293b; display: flex; flex-direction: column; align-items: center; padding: 8px 0; gap: 8px; }}
            .dock-btn {{ width: 38px; height: 38px; border-radius: 8px; background: transparent; border: none; color: #64748b; font-size: 18px; display: flex; align-items: center; justify-content: center; cursor: pointer; transition: all 0.15s; position: relative; }}
            .dock-btn:hover {{ background: #1e293b; color: #f8fafc; }}
            .dock-btn.active {{ background: #2563eb; color: #ffffff; box-shadow: 0 0 10px rgba(37,99,235,0.5); }}
            .dock-btn .tooltip {{ display: none; position: absolute; right: 54px; background: #020617; border: 1px solid #334155; color: #f8fafc; font-size: 11px; padding: 4px 8px; border-radius: 4px; white-space: nowrap; z-index: 100; font-weight: 600; }}
            .dock-btn:hover .tooltip {{ display: block; }}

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

            <!-- Sidebar Drawer Open Button -->
            <div>
                <button id="drawerToggleBtn" class="btn" onclick="openDrawer()" style="background:#2563eb; color:white; font-weight:700; padding:8px 16px; border-radius:6px; box-shadow:0 0 12px rgba(37,99,235,0.4);">💼 Account & Stats</button>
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
                    <span style="color:#94a3b8; font-size:11.5px;">Bybit V5 Linear Perpetual • Official TradingView Engine</span>
                </div>

                <!-- Full Width Pro TradingView Chart Frame -->
                <div class="panel-card" style="padding: 0; overflow: hidden; border-radius: 8px; margin-bottom: 16px;">
                    <div id="tradingview_advanced_chart" style="height: 720px; width: 100%;"></div>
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

                    <!-- TAB 5: BTC & GOLD DUAL STATS (StockNow Style) -->
                    <div id="tab_pane_stats" class="tab-pane" style="display:none;">
                        <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">🪙 Market Depth & Stats</div>
                        
                        <!-- 1. BTCUSDT STATS BOX -->
                        <div class="panel-card" style="margin-bottom:10px;">
                            <div style="display:flex; justify-content:space-between; align-items:center;">
                                <div>
                                    <span style="font-size:14px; font-weight:800; color:#f8fafc;">₿ BTCUSDT</span>
                                    <div style="font-size:10px; color:#64748b;">Bitcoin Linear Perp</div>
                                </div>
                                <div style="text-align:right;">
                                    <span style="font-size:14px; font-weight:800; color:#f8fafc;">${btc_last:,.2f}</span>
                                    <div style="font-size:11px; font-weight:700; color:{'#34d399' if btc_chg>=0 else '#ef4444'};">{btc_chg:+.2f}%</div>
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
                            <div style="display:flex; justify-content:space-between; align-items:center;">
                                <div>
                                    <span style="font-size:14px; font-weight:800; color:#f8fafc;">🥇 XAUUSDT</span>
                                    <div style="font-size:10px; color:#64748b;">Gold Commodity Perp</div>
                                </div>
                                <div style="text-align:right;">
                                    <span style="font-size:14px; font-weight:800; color:#f8fafc;">${xau_last:,.2f}</span>
                                    <div style="font-size:11px; font-weight:700; color:{'#34d399' if xau_chg>=0 else '#ef4444'};">{xau_chg:+.2f}%</div>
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

                    <!-- TAB 6: TRADING JOURNAL & CLOSED HISTORY -->
                    <div id="tab_pane_journal" class="tab-pane" style="display:none;">
                        <div style="font-size:14px; font-weight:800; color:#f8fafc; margin-bottom:8px;">📖 Trading Journal</div>
                        <div style="display:flex; gap:6px; margin-bottom:8px;">
                            <a href="/download-journal" class="btn" style="flex:1; padding:5px 8px; font-size:11px;">📥 Closed CSV</a>
                            <a href="/download-executions" class="btn btn-outline" style="flex:1; padding:5px 8px; font-size:11px;">📜 Fills CSV</a>
                        </div>
                        <div style="overflow-x:auto;">
                            <table style="margin:0; font-size:11px;">
                                <thead>
                                    <tr>
                                        <th>Time</th>
                                        <th>Coin</th>
                                        <th>Side</th>
                                        <th>Size</th>
                                        <th>Entry</th>
                                        <th>Exit</th>
                                        <th>PnL</th>
                                        <th>Res</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {closed_rows_html}
                                </tbody>
                            </table>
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
        </div>

        <div class="footer">
            Live Websocket Data • Bybit V5 Linear Perpetual Futures • Hosted on Render (Frankfurt)
        </div>

        <script>
            var activePositions = {pos_map_json};
            var currentSymbol = "BTCUSDT";
            var currentInterval = "15";

            function getTvSymbol(symbol) {{
                var s = symbol.toUpperCase();
                if (s === "XAUUSDT") {{
                    return "BYBIT:XAUUSDT.P";
                }}
                return "BYBIT:" + s + ".P";
            }}

            function renderTradingViewChart(symbol, interval) {{
                var tvSym = getTvSymbol(symbol);
                var container = document.getElementById("tradingview_advanced_chart");
                container.innerHTML = "";

                new TradingView.widget({{
                    "autosize": true,
                    "symbol": tvSym,
                    "interval": interval,
                    "timezone": "Etc/UTC",
                    "theme": "dark",
                    "style": "1",
                    "locale": "en",
                    "toolbar_bg": "#111827",
                    "enable_publishing": false,
                    "hide_side_toolbar": false,
                    "allow_symbol_change": true,
                    "save_image": false,
                    "details": false,
                    "hotlist": false,
                    "calendar": false,
                    "studies": [
                        "STD;MA",
                        "STD;RSI",
                        "STD;MACD"
                    ],
                    "container_id": "tradingview_advanced_chart"
                }});

                updatePositionBanner(symbol);
            }}

            function updatePositionBanner(symbol) {{
                var infoEl = document.getElementById("posStatusText");
                var activeTabSym = document.getElementById("active_tab_sym");
                var activeTabDetails = document.getElementById("active_tab_pos_details");
                if (activeTabSym) activeTabSym.innerText = symbol;

                if (activePositions[symbol]) {{
                    var p = activePositions[symbol];
                    var side = p.side.toUpperCase();
                    var isLong = side === "BUY" || side === "LONG";
                    var pnlColor = p.pnl >= 0 ? "#34d399" : "#f87171";
                    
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
                renderTradingViewChart(symbol, currentInterval);
            }}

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

            /* Slide-over Drawer Controls */
            function openDrawer() {{
                var drawer = document.getElementById("sidebarDrawer");
                var backdrop = document.getElementById("drawerBackdrop");
                if (drawer) drawer.classList.add("open");
                if (backdrop) backdrop.classList.add("active");
            }}

            function closeDrawer() {{
                var drawer = document.getElementById("sidebarDrawer");
                var backdrop = document.getElementById("drawerBackdrop");
                if (drawer) drawer.classList.remove("open");
                if (backdrop) backdrop.classList.remove("active");
            }}

            document.addEventListener("keydown", function(e) {{
                if (e.key === "Escape") closeDrawer();
            }});

            document.addEventListener("DOMContentLoaded", function() {{
                renderTradingViewChart("BTCUSDT", "15");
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
