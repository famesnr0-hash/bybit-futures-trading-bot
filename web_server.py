#!/usr/bin/env python3
"""Web Server & Live Dashboard for Render.

Provides:
- Render keep-alive & health check (/healthz, /ping)
- Public Bybit Kline API proxy (/api/kline)
- Interactive Candlestick Chart with Entry, TP, and SL Trade Markers
- Real-time Bybit Open Positions & Equity Viewer
- Completed Closed Trades History (Bybit V5 PnL)
- One-click CSV Journal Download (/download-journal, /download-executions)
"""

import os
import io
import csv
import time
import json
import urllib.request
from datetime import datetime, timezone
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response, PlainTextResponse, JSONResponse
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Bybit Autonomous Trading Bot")

# Lazy-loaded broker instance
_broker = None
_last_fetch_time = 0
_cached_data = {}


def get_broker():
    global _broker
    if _broker is None:
        try:
            from importlib import import_module
            ticket = import_module("trader-broker.ticket")
            testnet = os.getenv("BYBIT_TESTNET", "False").strip().lower() in ("true", "1", "yes")
            demo = os.getenv("BYBIT_DEMO", "True").strip().lower() in ("true", "1", "yes")
            _broker = ticket.BybitBroker(testnet=testnet, demo=demo)
        except Exception as e:
            print(f"[!] Error loading BybitBroker: {e}")
            _broker = None
    return _broker


def get_dashboard_data():
    """Fetches wallet, open positions, and closed trades with a 5s cache."""
    global _last_fetch_time, _cached_data
    now = time.time()
    if _cached_data and (now - _last_fetch_time < 5):
        return _cached_data

    broker = get_broker()
    if not broker:
        return {
            "equity": 0.0,
            "wallet": 0.0,
            "upnl": 0.0,
            "positions": [],
            "closed_trades": [],
            "error": "Broker not connected"
        }

    try:
        bal = broker.get_wallet_balance()
        equity = bal.get("totalEquity", 0.0)
        wallet = bal.get("walletBalance", 0.0)
        upnl = bal.get("unrealisedPnl", 0.0)
    except Exception as e:
        equity, wallet, upnl = 0.0, 0.0, 0.0

    try:
        positions = broker.get_positions()
    except Exception as e:
        positions = []

    try:
        res = broker.session.get_closed_pnl(category="linear", limit=50)
        closed_trades = res.get("result", {}).get("list", [])
    except Exception as e:
        closed_trades = []

    _cached_data = {
        "equity": equity,
        "wallet": wallet,
        "upnl": upnl,
        "positions": positions,
        "closed_trades": closed_trades,
        "error": None
    }
    _last_fetch_time = now
    return _cached_data


@app.api_route("/ping", methods=["GET", "HEAD"], response_class=PlainTextResponse)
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
            return JSONResponse(content={"symbol": clean_sym, "candles": formatted})
    except Exception as e:
        return JSONResponse(content={"symbol": clean_sym, "candles": [], "error": str(e)}, status_code=500)


@app.get("/download-executions")
def download_executions():
    """Direct one-click download of all 114+ execution fills from Bybit Demo."""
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
    """Live Trading Dashboard with Candlestick Chart, Trade Markers, Positions & Closed PnL."""
    data = get_dashboard_data()
    equity = data.get("equity", 0.0)
    wallet = data.get("wallet", 0.0)
    upnl = data.get("upnl", 0.0)
    positions = data.get("positions", [])
    closed_trades = data.get("closed_trades", [])

    # Calculate summary metrics
    wins = sum(1 for t in closed_trades if float(t.get("closedPnl", 0)) > 0)
    total_closed = len(closed_trades)
    win_rate = (wins / total_closed * 100) if total_closed else 0.0
    total_realized_pnl = sum(float(t.get("closedPnl", 0)) for t in closed_trades)

    starting_cap = float(os.getenv("STARTING_CAPITAL", "1000.0"))
    net_gain = equity - starting_cap
    roi_pct = (net_gain / starting_cap * 100) if starting_cap else 0.0
    realized_color = "#10b981" if total_realized_pnl >= 0 else "#ef4444"

    # Positions mapping for JavaScript chart overlay & markers
    pos_map_json = json.dumps({
        p.get("symbol"): {
            "side": p.get("side"),
            "size": p.get("size"),
            "entry": float(p.get("entryPrice", 0)),
            "mark": float(p.get("markPrice", 0)),
            "tp": float(p.get("takeProfit", 0)) if p.get("takeProfit") else 0.0,
            "sl": float(p.get("stopLoss", 0)) if p.get("stopLoss") else 0.0,
            "liq": float(p.get("liqPrice", 0)) if p.get("liqPrice") else 0.0,
            "pnl": float(p.get("unrealisedPnl", 0))
        } for p in positions
    })

    # 1. Build Open Positions Table
    pos_rows_html = ""
    if not positions:
        pos_rows_html = "<tr><td colspan='9' style='text-align:center; padding: 22px; color: #94a3b8;'>No active positions right now. Bot is actively scanning markets 24/7...</td></tr>"
    else:
        for p in positions:
            side = p.get("side", "").upper()
            is_long = side in ("BUY", "LONG")
            side_badge = f"<span style='background:{'#065f46' if is_long else '#7f1d1d'}; color:{'#34d399' if is_long else '#f87171'}; padding:3px 8px; border-radius:4px; font-weight:700;'>{side}</span>"
            p_upnl = p.get("unrealisedPnl", 0.0)
            p_upnl_color = "#10b981" if p_upnl >= 0 else "#ef4444"
            liq = f"${p.get('liqPrice'):,.2f}" if p.get("liqPrice") else "Safe / None"

            pos_rows_html += f"""
            <tr>
                <td><strong style='color:#38bdf8;'>#{p.get('symbol')}</strong></td>
                <td>{side_badge}</td>
                <td>{p.get('size')}</td>
                <td>${p.get('entryPrice', 0):,.4f}</td>
                <td style='color:#f8fafc; font-weight:600;'>${p.get('markPrice', 0):,.4f}</td>
                <td style='color:{p_upnl_color}; font-weight:700;'>{p_upnl:+,.2f} USDT</td>
                <td style='color:#34d399;'>${p.get('takeProfit', 0):,.4f}</td>
                <td style='color:#f87171;'>${p.get('stopLoss', 0):,.4f}</td>
                <td style='color:#94a3b8; font-size:12px;'>{liq}</td>
            </tr>
            """

    # 2. Build Closed Trades Table
    closed_rows_html = ""
    if not closed_trades:
        closed_rows_html = "<tr><td colspan='8' style='text-align:center; padding: 20px; color: #94a3b8;'>No closed trades recorded yet.</td></tr>"
    else:
        for t in closed_trades[:35]:  # Top 35 most recent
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

    html = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Bybit Autonomous Trading Bot</title>
        <!-- Lightweight Charts Library -->
        <script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
        <!-- TradingView Advanced Real-Time Chart Widget -->
        <script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background: #0b0f19; color: #f1f5f9; margin: 0; padding: 14px 18px; }}
            .container {{ width: 100%; max-width: 100%; margin: 0; box-sizing: border-box; }}
            .header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 14px; margin-bottom: 20px; flex-wrap: wrap; gap: 12px; }}
            .badge {{ background: #065f46; color: #34d399; padding: 6px 14px; border-radius: 9999px; font-size: 13px; font-weight: 600; display: inline-flex; align-items: center; gap: 6px; }}
            .btn {{ background: #2563eb; color: white; padding: 10px 18px; border-radius: 6px; text-decoration: none; font-weight: 600; display: inline-block; transition: background 0.2s; box-shadow: 0 2px 4px rgba(0,0,0,0.2); cursor: pointer; border: none; font-size: 13.5px; }}
            .btn:hover {{ background: #1d4ed8; }}
            .btn-outline {{ background: transparent; border: 1px solid #3b82f6; color: #60a5fa; }}
            .btn-outline:hover {{ background: #1e293b; }}
            
            /* Metric Cards */
            .metrics-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 24px; }}
            .card {{ background: #111827; border: 1px solid #1e293b; border-radius: 10px; padding: 16px 18px; }}
            .card-title {{ color: #94a3b8; font-size: 12px; font-weight: 600; text-transform: uppercase; margin-bottom: 6px; letter-spacing: 0.5px; }}
            .card-value {{ font-size: 22px; font-weight: 700; color: #f8fafc; }}
            .card-sub {{ font-size: 12px; color: #64748b; margin-top: 4px; }}
            
            /* Chart Container & Tabs */
            .chart-section {{ background: #111827; border: 1px solid #1e293b; border-radius: 12px; padding: 16px; margin-bottom: 28px; width: 100%; box-sizing: border-box; }}
            .chart-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 10px; }}
            .tabs {{ display: flex; gap: 8px; flex-wrap: wrap; }}
            .tab-btn {{ background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 8px 14px; border-radius: 6px; font-size: 13px; font-weight: 600; cursor: pointer; transition: all 0.2s; }}
            .tab-btn:hover {{ background: #334155; color: #f8fafc; }}
            .tab-btn.active {{ background: #2563eb; color: #ffffff; border-color: #3b82f6; }}
            .chart-wrapper {{ height: 600px; width: 100%; border-radius: 8px; overflow: hidden; border: 1px solid #1f2937; position: relative; }}
            .chart-overlay-info {{ margin-top: 12px; padding: 12px 16px; border-radius: 8px; background: #1e293b; font-size: 13.5px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; border-left: 4px solid #3b82f6; }}
            
            /* Price Legend Tags */
            .legend-tag {{ display: inline-flex; align-items: center; gap: 6px; margin-right: 14px; font-weight: 600; font-size: 12.5px; }}
            .dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
            
            /* Tables */
            .section-title {{ font-size: 18px; font-weight: 700; margin: 28px 0 12px 0; display: flex; align-items: center; gap: 8px; }}
            table {{ width: 100%; border-collapse: collapse; background: #111827; border-radius: 8px; overflow: hidden; border: 1px solid #1e293b; }}
            th, td {{ padding: 12px 14px; text-align: left; border-bottom: 1px solid #1f2937; font-size: 13.5px; }}
            th {{ background: #1e293b; color: #94a3b8; font-weight: 600; font-size: 12.5px; text-transform: uppercase; }}
            tr:hover {{ background: #172133; }}
            .footer {{ text-align: center; margin-top: 36px; color: #64748b; font-size: 13px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div>
                    <h1 style="margin:0 0 6px 0; font-size: 24px; font-weight: 800;">🤖 Bybit Autonomous Futures Bot</h1>
                    <span class="badge">● BOT ACTIVE & TRADING (24/7) | Mode: UTA Demo</span>
                </div>
                <div style="display:flex; gap:10px; flex-wrap:wrap;">
                    <button onclick="window.location.reload();" class="btn btn-outline">🔄 Refresh</button>
                    <a href="/download-journal" class="btn">📥 Closed Trades (CSV)</a>
                    <a href="/download-executions" class="btn btn-outline">📜 All 114 Fills (CSV)</a>
                </div>
            </div>

            <!-- Summary Cards -->
            <div class="metrics-grid">
                <div class="card">
                    <div class="card-title">Total Equity</div>
                    <div class="card-value">${equity:,.2f}</div>
                    <div class="card-sub">Base: ${starting_cap:,.2f} | Net: {net_gain:+,.2f} ({roi_pct:+.1f}%)</div>
                </div>
                <div class="card">
                    <div class="card-title">Open Floating PnL</div>
                    <div class="card-value" style="color: {upnl_color};">{upnl:+,.2f} USDT</div>
                    <div class="card-sub">{len(positions)} Active Position(s)</div>
                </div>
                <div class="card">
                    <div class="card-title">Net Realized Profit</div>
                    <div class="card-value" style="color: {realized_color};">{total_realized_pnl:+,.2f} USDT</div>
                    <div class="card-sub">From {total_closed} Completed Trades</div>
                </div>
                <div class="card">
                    <div class="card-title">Win Rate</div>
                    <div class="card-value" style="color: #38bdf8;">{win_rate:.1f}%</div>
                    <div class="card-sub">{wins} Wins / {total_closed - wins} Losses</div>
                </div>
                <div class="card">
                    <div class="card-title">Bot Uptime</div>
                    <div class="card-value" style="font-size:18px; color:#a78bfa;">Since Nov 12</div>
                    <div class="card-sub">Active for ~48 Hours</div>
                </div>
            </div>

            <!-- Candlestick Chart Section with Open Trade Markers -->
            <div class="chart-section">
                <div class="chart-header">
                    <div>
                        <div style="font-size:16px; font-weight:700;">📈 Bybit Candlestick Chart with Live Trade Markers (15m)</div>
                        <div style="margin-top:6px;">
                            <span class="legend-tag"><span class="dot" style="background:#38bdf8;"></span> 🔵 Entry Price</span>
                            <span class="legend-tag"><span class="dot" style="background:#10b981;"></span> 🟢 Take Profit (TP)</span>
                            <span class="legend-tag"><span class="dot" style="background:#ef4444;"></span> 🔴 Stop Loss (SL)</span>
                        </div>
                    </div>
                    <div class="tabs" id="symbolTabs">
                        <button class="tab-btn active" onclick="switchSymbol('BTCUSDT', this)">BTCUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('ETHUSDT', this)">ETHUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('SOLUSDT', this)">SOLUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('DOGEUSDT', this)">DOGEUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('SUIUSDT', this)">SUIUSDT</button>
                        <button class="tab-btn" onclick="switchSymbol('XAUUSDT', this)">XAU (Gold)</button>
                    </div>
                </div>
                <div class="chart-wrapper" id="lw_chart_container"></div>
                <div class="chart-overlay-info" id="chartOverlayInfo">
                    <span id="posStatusText">Loading chart & active trade markers...</span>
                    <span style="color:#94a3b8; font-size:12px;">Live Bybit V5 Linear Futures Kline Stream</span>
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

            <!-- Section 2: Completed Trades -->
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

        <script>
            var activePositions = {pos_map_json};
            var currentSymbol = "BTCUSDT";
            var chartInstance = null;
            var candleSeries = null;
            var entryLine = null;
            var tpLine = null;
            var slLine = null;

            function initChart() {{
                var container = document.getElementById("lw_chart_container");
                container.innerHTML = "";

                chartInstance = LightweightCharts.createChart(container, {{
                    width: container.clientWidth,
                    height: 600,
                    layout: {{
                        background: {{ type: "solid", color: "#111827" }},
                        textColor: "#94a3b8",
                    }},
                    grid: {{
                        vertLines: {{ color: "rgba(30, 41, 59, 0.45)" }},
                        horzLines: {{ color: "rgba(30, 41, 59, 0.45)" }},
                    }},
                    crosshair: {{
                        mode: LightweightCharts.CrosshairMode.Normal,
                    }},
                    rightPriceScale: {{
                        borderColor: "#334155",
                        scaleMargins: {{
                            top: 0.1,
                            bottom: 0.15,
                        }},
                    }},
                    timeScale: {{
                        borderColor: "#334155",
                        timeVisible: true,
                        secondsVisible: false,
                    }},
                }});

                candleSeries = chartInstance.addCandlestickSeries({{
                    upColor: "#10b981",
                    downColor: "#ef4444",
                    borderVisible: false,
                    wickUpColor: "#10b981",
                    wickDownColor: "#ef4444",
                }});

                window.addEventListener("resize", function() {{
                    if (chartInstance && container) {{
                        chartInstance.applyOptions({{ width: container.clientWidth }});
                    }}
                }});
            }}

            function loadCandlesAndMarkers(symbol) {{
                var infoEl = document.getElementById("posStatusText");
                infoEl.innerHTML = "Fetching " + symbol + " candles...";

                fetch("/api/kline?symbol=" + symbol + "&interval=15&limit=200")
                    .then(function(res) {{ return res.json(); }})
                    .then(function(data) {{
                        if (data.candles && data.candles.length > 0) {{
                            candleSeries.setData(data.candles);

                            // Remove existing trade marker lines
                            if (entryLine) {{ candleSeries.removePriceLine(entryLine); entryLine = null; }}
                            if (tpLine) {{ candleSeries.removePriceLine(tpLine); tpLine = null; }}
                            if (slLine) {{ candleSeries.removePriceLine(slLine); slLine = null; }}

                            // If there is an active open position for this symbol, draw the markers!
                            if (activePositions[symbol]) {{
                                var p = activePositions[symbol];
                                var side = p.side.toUpperCase();
                                var isLong = side === "BUY" || side === "LONG";
                                var pnlColor = p.pnl >= 0 ? "#34d399" : "#f87171";

                                // 1. Entry Price Line (Blue solid)
                                entryLine = candleSeries.createPriceLine({{
                                    price: p.entry,
                                    color: "#38bdf8",
                                    lineWidth: 2,
                                    lineStyle: LightweightCharts.LineStyle.Solid,
                                    axisLabelVisible: true,
                                    title: "🔵 ENTRY (" + side + "): $" + Number(p.entry).toLocaleString(),
                                }});

                                // 2. Take Profit Line (Green dashed)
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

                                // 3. Stop Loss Line (Red dashed)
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

                                infoEl.innerHTML = "<b style='color:" + (isLong ? "#34d399" : "#f87171") + ";'>[ACTIVE POSITION]</b> " +
                                    symbol + " (" + side + " " + p.size + ") | " +
                                    "<b>Entry:</b> $" + Number(p.entry).toLocaleString() + " | " +
                                    "<b style='color:#34d399;'>TP:</b> $" + Number(p.tp).toLocaleString() + " | " +
                                    "<b style='color:#f87171;'>SL:</b> $" + Number(p.sl).toLocaleString() + " | " +
                                    "<b>Floating PnL:</b> <span style='color:" + pnlColor + "; font-weight:700;'>" + (p.pnl >= 0 ? "+" : "") + Number(p.pnl).toFixed(2) + " USDT</span>";
                            }} else {{
                                infoEl.innerHTML = "<b>" + symbol + "</b>: Scanning market 24/7 (No active open position on this symbol)";
                            }}

                            chartInstance.timeScale().fitContent();
                        }} else {{
                            infoEl.innerHTML = "No candle data returned for " + symbol;
                        }}
                    }})
                    .catch(function(err) {{
                        infoEl.innerHTML = "Error loading candles: " + err;
                    }});
            }}

            function switchSymbol(symbol, btnEl) {{
                currentSymbol = symbol;
                var buttons = document.querySelectorAll("#symbolTabs .tab-btn");
                buttons.forEach(function(b) {{ b.classList.remove("active"); }});
                if (btnEl) btnEl.classList.add("active");
                loadCandlesAndMarkers(symbol);
            }}

            document.addEventListener("DOMContentLoaded", function() {{
                initChart();
                loadCandlesAndMarkers("BTCUSDT");
                // Auto-refresh active candles and markers every 15 seconds
                setInterval(function() {{
                    loadCandlesAndMarkers(currentSymbol);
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
