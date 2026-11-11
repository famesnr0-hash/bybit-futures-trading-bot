#!/usr/bin/env python3
"""Web Server & Live Dashboard for Render.

Provides:
- Render keep-alive & health check (/healthz, /)
- Web-based Live Trading Journal (/journal)
- One-click CSV Journal Download (/download-journal)
"""

import os
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, FileResponse, PlainTextResponse
from datetime import datetime, timezone
import journal

app = FastAPI(title="Bybit Autonomous Trading Bot")


@app.api_route("/ping", methods=["GET", "HEAD"], response_class=PlainTextResponse)
def ping():
    """Ultra-lightweight keep-alive ping for cron-job.org and monitors (4 bytes)."""
    return "pong"


@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz():
    """Health check for Render keep-alive."""
    return {"status": "ok"}


@app.get("/download-journal")
def download_journal():
    """Direct one-click download of the Trading Journal CSV."""
    csv_file = journal.export_to_csv()
    if os.path.exists(csv_file):
        return FileResponse(
            path=csv_file,
            filename=f"trading_journal_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv",
            media_type="text/csv"
        )
    return {"error": "No journal records found yet."}


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
@app.get("/journal", response_class=HTMLResponse)
def index():
    """Live Trading Dashboard & Journal Viewer."""
    trades = journal.get_recent_trades(limit=50)
    snap = journal.get_latest_snapshot()
    bal_badge = f" | Equity: ${snap.get('wallet_balance', 0):,.2f}" if snap else ""

    rows_html = ""
    if not trades:
        rows_html = "<tr><td colspan='9' style='text-align:center; padding: 20px; color: #888;'>No trades executed yet. The bot is actively scanning markets...</td></tr>"
    else:
        for t in trades:
            side_color = "#10b981" if t.get("side") in ("BUY", "LONG") else "#ef4444"
            pnl_val = t.get("pnl_dollar", 0.0)
            pnl_color = "#10b981" if pnl_val > 0 else ("#ef4444" if pnl_val < 0 else "#888")
            rows_html += f"""
            <tr>
                <td>{t.get('timestamp')}</td>
                <td><strong>{t.get('symbol')}</strong></td>
                <td style='color:{side_color}; font-weight:bold;'>{t.get('side')}</td>
                <td>${t.get('entry_price', 0):,.2f}</td>
                <td>${t.get('stop_loss', 0):,.2f}</td>
                <td>${t.get('take_profit', 0):,.2f}</td>
                <td style='color:{pnl_color}; font-weight:bold;'>{pnl_val:+,.2f}</td>
                <td><span style='background:#1e293b; padding:2px 8px; border-radius:4px;'>{t.get('status')}</span></td>
                <td><small>{t.get('reason', '')}</small></td>
            </tr>
            """

    html = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Bybit Autonomous Trading Bot</title>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background: #0b0f19; color: #f1f5f9; margin: 0; padding: 24px; }}
            .container {{ max-width: 1100px; margin: 0 auto; }}
            .header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 16px; margin-bottom: 24px; }}
            .badge {{ background: #065f46; color: #34d399; padding: 6px 12px; border-radius: 9999px; font-size: 13px; font-weight: 600; display: inline-flex; align-items: center; gap: 6px; }}
            .btn {{ background: #3b82f6; color: white; padding: 10px 18px; border-radius: 6px; text-decoration: none; font-weight: 600; display: inline-block; transition: background 0.2s; }}
            .btn:hover {{ background: #2563eb; }}
            table {{ width: 100%; border-collapse: collapse; margin-top: 16px; background: #111827; border-radius: 8px; overflow: hidden; }}
            th, td {{ padding: 12px 14px; text-align: left; border-bottom: 1px solid #1f2937; font-size: 14px; }}
            th {{ background: #1e293b; color: #94a3b8; font-weight: 600; }}
            tr:hover {{ background: #172133; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div>
                    <h1 style="margin:0 0 6px 0; font-size: 24px;">🤖 Bybit Autonomous Trading Bot</h1>
                    <span class="badge">● BOT ACTIVE & SCANNING (24/7){bal_badge}</span>
                </div>
                <div>
                    <a href="/download-journal" class="btn">📥 Download Daily Journal (CSV)</a>
                </div>
            </div>

            <h2>📖 Live Trading Journal</h2>
            <table>
                <thead>
                    <tr>
                        <th>Time</th>
                        <th>Symbol</th>
                        <th>Side</th>
                        <th>Entry</th>
                        <th>Stop Loss</th>
                        <th>Take Profit</th>
                        <th>PnL ($)</th>
                        <th>Status</th>
                        <th>Reason</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>
        </div>
    </body>
    </html>
    """
    return HTMLResponse(content=html)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
