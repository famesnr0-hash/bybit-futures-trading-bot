#!/usr/bin/env python3
"""FastAPI Web Server for Render Keep-Alive, Public Kline Proxy & Live Dashboard.

Provides:
- Render keep-alive & health check (/healthz, /ping)
- Public Bybit Kline API proxy (/api/kline) with interval support (15m, 1H, 4H) & volume
- Interactive Pro TradingView Candlestick Chart with Trade Markers (Entry, TP, SL)
- Modern Two-Column Layout with Right Sidebar for Metric Cards & Actions
- Real-time Bybit Open Positions & Equity Viewer ($1,000 baseline)
- Completed Closed Trades History (Bybit V5 PnL)
- One-click CSV Journal Download (/download-journal, /download-executions)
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

# Add repo root to sys.path so we can import trader modules
REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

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
        broker_dir = os.path.join(REPO_ROOT, "trader-broker")
        if broker_dir not in sys.path:
            sys.path.insert(0, broker_dir)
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


def get_dashboard_data():
    """Fetches real-time equity, positions, and closed trades from Bybit."""
    broker = get_broker()
    if not broker:
        return {
            "equity": 0.0,
            "wallet": 0.0,
            "upnl": 0.0,
            "positions": [],
            "closed_trades": [],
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

        return {
            "equity": equity,
            "wallet": wallet,
            "upnl": upnl,
            "positions": positions,
            "closed_trades": closed_trades,
            "status": "Online"
        }
    except Exception as e:
        return {
            "equity": 0.0,
            "wallet": 0.0,
            "upnl": 0.0,
            "positions": [],
            "closed_trades": [],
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


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.get("/journal", response_class=HTMLResponse)
def index():
    """Live Trading Dashboard with Candlestick Chart, Trade Markers, Right Sidebar & PnL."""
    data = get_dashboard_data()
    equity = data.get("equity", 0.0)
    wallet = data.get("wallet", 0.0)
    upnl = data.get("upnl", 0.0)
    positions = data.get("positions", [])
    closed_trades = data.get("closed_trades", [])

    # Calculate summary metrics based on starting deposit benchmark of $1,000.00 USDT
    wins = sum(1 for t in closed_trades if float(t.get("closedPnl", 0)) > 0)
    total_closed = len(closed_trades)
    win_rate = (wins / total_closed * 100) if total_closed else 0.0
    total_realized_pnl = sum(float(t.get("closedPnl", 0)) for t in closed_trades)

    starting_cap = float(os.getenv("STARTING_CAPITAL", "1000.0"))
    net_gain = equity - starting_cap
    roi_pct = (net_gain / starting_cap * 100) if starting_cap else 0.0
    realized_color = "#10b981" if total_realized_pnl >= 0 else "#ef4444"
    upnl_color = "#10b981" if upnl >= 0 else "#ef4444"
    net_gain_color = "#10b981" if net_gain >= 0 else "#ef4444"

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
        closed_rows_html = "<tr><td colspan='8' style='text-align:center; padding: 20px; color: #94a3b8;'>No closed trades recorded yet.</td></tr>"
    else:
        for t in closed_trades[:35]:
            ts = int(t.get("updatedTime", 0)) / 1000
            dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M") if ts else "-"
            side = t.get("side", "").upper()
            is_buy = side in ("BUY", "LONG")
            side_badge = f"<span style='background:{'#065f46' if is_buy else '#7f1d1d'}; color:{'#34d399' if is_buy else '#f87171'}; padding:2px 6px; border-radius:4px;'>{side}</span>"
            pnl = float(t.get("closedPnl", 0))
            pnl_color = "#10b981" if pnl > 0 else "#ef4444"
            status_badge = "<span style='background:#065f46; color:#34d399; padding:2px 6px; border-radius:4px; font-weight:600;'>WIN</span>" if pnl > 0 else "<span style='background:#7f1d1d; color:#f87171; padding:2px 6px; border-radius:4px;'>LOSS</span>"

            closed_rows_html += f"""
            <tr>
                <td style='color:#94a3b8; font-size:13px;'>{dt_str}</td>
                <td><strong>#{t.get('symbol')}</strong></td>
                <td>{side_badge}</td>
                <td>{t.get('closedSize')}</td>
                <td>${float(t.get('avgEntryPrice', 0)):,.4f}</td>
                <td>${float(t.get('avgExitPrice', 0)):,.4f}</td>
                <td style='color:{pnl_color}; font-weight:bold;'>{pnl:+,.2f} USDT</td>
                <td>{status_badge}</td>
            </tr>
            """

    # Watchlist items for sidebar
    watchlist_symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "DOGEUSDT", "XAUUSDT"]
    watchlist_html = ""
    for ws in watchlist_symbols:
        is_active = ws in active_syms
        badge_style = "background:#065f46; color:#34d399;" if is_active else "background:#1e293b; color:#94a3b8;"
        badge_txt = "ACTIVE" if is_active else "IDLE"
        display_name = "🥇 XAU (Gold)" if ws == "XAUUSDT" else ws
        watchlist_html += f"""
        <div onclick="switchSymbol('{ws}', null)" style="display:flex; justify-content:space-between; align-items:center; padding:7px 10px; border-radius:6px; background:#0f172a; cursor:pointer; font-size:12.5px; border:1px solid #1e293b; transition:all 0.15s;">
            <span style="font-weight:600; color:#f1f5f9;">{display_name}</span>
            <span style="font-size:10px; font-weight:700; padding:2px 6px; border-radius:4px; {badge_style}">{badge_txt}</span>
        </div>
        """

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
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background: #0b0f19; color: #f1f5f9; margin: 0; padding: 14px 16px; }}
            
            /* Two Column Layout */
            .layout-wrapper {{ display: flex; gap: 18px; align-items: flex-start; width: 100%; }}
            .main-column {{ flex: 1; min-width: 0; }}
            .sidebar-column {{ width: 310px; min-width: 310px; display: flex; flex-direction: column; gap: 12px; }}
            
            @media (max-width: 1100px) {{
                .layout-wrapper {{ flex-direction: column; }}
                .sidebar-column {{ width: 100%; min-width: 100%; }}
            }}

            /* Top Bar */
            .app-bar {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 12px; margin-bottom: 14px; flex-wrap: wrap; gap: 10px; }}
            .app-title {{ margin: 0 0 4px 0; font-size: 22px; font-weight: 800; }}
            .badge {{ background: #065f46; color: #34d399; padding: 5px 12px; border-radius: 9999px; font-size: 12.5px; font-weight: 600; display: inline-flex; align-items: center; gap: 6px; }}
            
            /* Buttons */
            .btn {{ background: #2563eb; color: white; padding: 9px 16px; border-radius: 6px; text-decoration: none; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 6px; transition: background 0.15s; border: none; font-size: 13px; cursor: pointer; }}
            .btn:hover {{ background: #1d4ed8; }}
            .btn-outline {{ background: #1e293b; border: 1px solid #334155; color: #60a5fa; }}
            .btn-outline:hover {{ background: #334155; color: #ffffff; }}

            /* Sidebar Cards */
            .sidebar-card {{ background: #111827; border: 1px solid #1e293b; border-radius: 10px; padding: 14px 16px; }}
            .card-title {{ color: #94a3b8; font-size: 11.5px; font-weight: 700; text-transform: uppercase; margin-bottom: 4px; letter-spacing: 0.5px; }}
            .card-value {{ font-size: 20px; font-weight: 800; color: #f8fafc; }}
            .card-sub {{ font-size: 11.5px; color: #64748b; margin-top: 3px; }}
            
            /* Chart Card & Controls */
            .chart-card {{ background: #111827; border: 1px solid #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 22px; width: 100%; }}
            .chart-toolbar {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 10px; border-bottom: 1px solid #1e293b; padding-bottom: 10px; }}
            .symbol-price-display {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
            .interval-badge {{ background: #3b82f6; color: #fff; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 4px; }}
            .ohlc-legend {{ font-size: 12.5px; color: #94a3b8; font-family: monospace; }}
            
            /* Timeframe Buttons */
            .tf-toolbar {{ display: flex; align-items: center; gap: 6px; }}
            .tf-btn {{ background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 5px 11px; border-radius: 5px; font-size: 12px; font-weight: 700; cursor: pointer; transition: all 0.15s; }}
            .tf-btn:hover {{ background: #334155; color: #f8fafc; }}
            .tf-btn.active {{ background: #2563eb; color: #ffffff; border-color: #3b82f6; }}
            
            /* Symbol Switcher Tabs */
            .symbol-tabs {{ display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }}
            .tab-btn {{ background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 6px 12px; border-radius: 6px; font-size: 12.5px; font-weight: 600; cursor: pointer; transition: all 0.15s; }}
            .tab-btn:hover {{ background: #334155; color: #f8fafc; }}
            .tab-btn.active {{ background: #2563eb; color: #ffffff; border-color: #3b82f6; }}
            
            /* Marker Legend & Chart Frame */
            .marker-legend-bar {{ display: flex; gap: 14px; font-size: 12px; color: #94a3b8; margin-bottom: 8px; flex-wrap: wrap; }}
            .legend-tag {{ display: inline-flex; align-items: center; gap: 5px; font-weight: 600; }}
            .dot {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; }}
            .chart-wrapper {{ height: 600px; width: 100%; border-radius: 8px; overflow: hidden; border: 1px solid #1f2937; position: relative; }}
            .chart-overlay-info {{ margin-top: 10px; padding: 10px 14px; border-radius: 8px; background: #1e293b; font-size: 13px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; border-left: 4px solid #3b82f6; }}
            
            /* Tables */
            .section-title {{ font-size: 16px; font-weight: 700; margin: 22px 0 10px 0; display: flex; align-items: center; gap: 8px; }}
            table {{ width: 100%; border-collapse: collapse; background: #111827; border-radius: 8px; overflow: hidden; border: 1px solid #1e293b; margin-bottom: 20px; }}
            th, td {{ padding: 11px 13px; text-align: left; border-bottom: 1px solid #1f2937; font-size: 13px; }}
            th {{ background: #1e293b; color: #94a3b8; font-weight: 600; font-size: 12px; text-transform: uppercase; }}
            tr:hover {{ background: #172133; }}
            .footer {{ text-align: center; margin-top: 24px; color: #64748b; font-size: 12px; padding: 10px; }}
        </style>
    </head>
    <body>
        <div class="layout-wrapper">
            <!-- LEFT MAIN COLUMN: Chart & Tables -->
            <div class="main-column">
                <div class="app-bar">
                    <div>
                        <h1 class="app-title">🤖 Bybit Autonomous Futures Bot</h1>
                        <span class="badge">● BOT ACTIVE & TRADING (24/7) | Mode: UTA Demo</span>
                    </div>
                    <!-- Quick Symbol Switcher -->
                    <div class="symbol-tabs" id="symbolTabs">
                        <button class="tab-btn active" onclick="switchSymbol('BTCUSDT', this)">BTCUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('ETHUSDT', this)">ETHUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('SOLUSDT', this)">SOLUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('DOGEUSDT', this)">DOGEUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('SUIUSDT', this)">SUIUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('XAUUSDT', this)">🥇 XAU (Gold)</button>
                    </div>
                </div>

                <!-- Pro TradingView Advanced Real-Time Chart Terminal (Like StockNow) -->
                <div class="chart-card">
                    <div id="chartOverlayInfo" style="margin-bottom: 12px; padding: 12px 16px; border-radius: 8px; background: #1e293b; font-size: 13.5px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; border-left: 4px solid #3b82f6;">
                        <span id="posStatusText">Loading Bybit live position status...</span>
                        <span style="color:#94a3b8; font-size:12px;">Bybit V5 Linear Perpetual • TradingView Engine</span>
                    </div>

                    <div class="chart-wrapper" style="height: 700px; width: 100%; border-radius: 8px; overflow: hidden; border: 1px solid #1f2937;">
                        <div id="tradingview_advanced_chart" style="height: 100%; width: 100%;"></div>
                    </div>
                </div>

                <!-- Section 1: Live Open Positions -->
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

                <!-- Section 2: Recent Closed Trades -->
                <div class="section-title">
                    <span>📖 Recent Closed Trades History ({total_closed} Total)</span>
                </div>
                <table>
                    <thead>
                        <tr>
                            <th>Time (UTC)</th>
                            <th>Symbol</th>
                            <th>Side</th>
                            <th>Size</th>
                            <th>Entry Price</th>
                            <th>Exit Price</th>
                            <th>Realized PnL</th>
                            <th>Outcome</th>
                        </tr>
                    </thead>
                    <tbody>
                        {closed_rows_html}
                    </tbody>
                </table>

                <div class="footer">
                    Live Websocket Data • Bybit V5 Linear Perpetual Futures • Hosted on Render (Frankfurt)
                </div>
            </div>

            <!-- RIGHT SIDEBAR: Actions, Metrics, Watchlist -->
            <div class="sidebar-column">
                <!-- Action Buttons Card -->
                <div class="sidebar-card">
                    <div class="card-title">Quick Actions</div>
                    <div style="display:flex; flex-direction:column; gap:8px; margin-top:8px;">
                        <button onclick="window.location.reload();" class="btn btn-outline" style="width:100%;">🔄 Refresh Data</button>
                        <a href="/download-journal" class="btn" style="width:100%;">📥 Closed Trades (CSV)</a>
                        <a href="/download-executions" class="btn btn-outline" style="width:100%;">📜 All Fills (CSV)</a>
                    </div>
                </div>

                <!-- Metrics: Total Equity ($1,000 baseline) -->
                <div class="sidebar-card">
                    <div class="card-title">Total Equity</div>
                    <div class="card-value">${equity:,.2f}</div>
                    <div class="card-sub" style="color: {net_gain_color}; font-weight:700; font-size:12.5px;">Net: {net_gain:+,.2f} USDT ({roi_pct:+.2f}%)</div>
                    <div class="card-sub">Base Capital: ${starting_cap:,.2f} USDT</div>
                </div>

                <!-- Metrics: Open Floating PnL -->
                <div class="sidebar-card">
                    <div class="card-title">Open Floating PnL</div>
                    <div class="card-value" style="color: {upnl_color};">{upnl:+,.2f} USDT</div>
                    <div class="card-sub">{len(positions)} Active Position(s) Running</div>
                </div>

                <!-- Metrics: Net Realized Profit -->
                <div class="sidebar-card">
                    <div class="card-title">Net Realized Profit</div>
                    <div class="card-value" style="color: {realized_color};">{total_realized_pnl:+,.2f} USDT</div>
                    <div class="card-sub">From {total_closed} Completed Closed Trades</div>
                </div>

                <!-- Metrics: Win Rate -->
                <div class="sidebar-card">
                    <div class="card-title">Win Rate</div>
                    <div class="card-value" style="color: #38bdf8;">{win_rate:.1f}%</div>
                    <div class="card-sub">{wins} Wins / {total_closed - wins} Losses</div>
                </div>

                <!-- Metrics: Bot Health & Engine -->
                <div class="sidebar-card">
                    <div class="card-title">Bot Engine & Safety</div>
                    <div class="card-value" style="font-size:17px; color:#a78bfa;">Active (24/7)</div>
                    <div class="card-sub">ATR Multiplier: <b>2.2x</b> (Anti-Wick)</div>
                    <div class="card-sub">Position Limit: <b>3 Slots</b> ("Best 3" Ranked)</div>
                    <div class="card-sub" style="color:#10b981; margin-top:4px;">● Frankfurt Cloud Connected</div>
                </div>

                <!-- Watchlist Card -->
                <div class="sidebar-card">
                    <div class="card-title">Target Watchlist</div>
                    <div style="display:flex; flex-direction:column; gap:6px; margin-top:8px;">
                        {watchlist_html}
                    </div>
                </div>
            </div>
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
                    "details": true,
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
                if (!infoEl) return;
                if (activePositions[symbol]) {{
                    var p = activePositions[symbol];
                    var side = p.side.toUpperCase();
                    var isLong = side === "BUY" || side === "LONG";
                    var pnlColor = p.pnl >= 0 ? "#34d399" : "#f87171";
                    infoEl.innerHTML = "<b style='color:" + (isLong ? "#34d399" : "#f87171") + ";'>[ACTIVE POSITION RUNNING]</b> " +
                        symbol + " (" + side + " " + p.size + ") | " +
                        "<b>Entry:</b> $" + Number(p.entry).toLocaleString() + " | " +
                        "<b style='color:#34d399;'>TP:</b> $" + Number(p.tp).toLocaleString() + " | " +
                        "<b style='color:#f87171;'>SL:</b> $" + Number(p.sl).toLocaleString() + " | " +
                        "<b>Unrealized PnL:</b> <span style='color:" + pnlColor + "; font-weight:700;'>" + (p.pnl >= 0 ? "+" : "") + Number(p.pnl).toFixed(2) + " USDT</span>";
                }} else {{
                    infoEl.innerHTML = "<b>" + symbol + "</b>: Scanning market 24/7 (No active open position on this symbol)";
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
