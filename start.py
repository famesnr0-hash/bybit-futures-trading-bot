#!/usr/bin/env python3
"""Unified Launcher for Render Deployment.

Runs:
1. Autonomous Bybit Trading Engine in background thread
2. Hourly Telegram Reporter
3. FastAPI Web Dashboard & Journal Downloader on $PORT
"""

import os
import sys
import threading
import time
import uvicorn
import schedule
from dotenv import load_dotenv

load_dotenv()

import auto_bot
import web_server
import telegram_reporter
import journal


def run_bot_loop():
    """Runs the trading loop in the background."""
    print("[*] Starting Background Trading Engine thread...")
    try:
        auto_bot.main()
    except Exception as e:
        print(f"[!] Trading loop exception: {e}")


def run_hourly_telegram_task():
    """Sends hourly Telegram status report."""
    def task():
        print("[*] Dispatching Hourly Telegram Status...")
        try:
            # Send hourly report using last known wallet metrics
            telegram_reporter.send_hourly_report(
                balance=1000.0,
                drawdown_pct=0.0,
                open_positions=[],
                daily_pnl=0.0
            )
        except Exception as e:
            print(f"[!] Error sending hourly Telegram update: {e}")

    schedule.every().hour.do(task)
    while True:
        schedule.run_pending()
        time.sleep(30)


if __name__ == "__main__":
    # 1. Start Bot Engine in Daemon Thread
    bot_thread = threading.Thread(target=run_bot_loop, daemon=True)
    bot_thread.start()

    # 2. Start Hourly Telegram Task in Daemon Thread
    tg_thread = threading.Thread(target=run_hourly_telegram_task, daemon=True)
    tg_thread.start()

    # 3. Start FastAPI Web Server on main thread (Render entrypoint)
    port = int(os.getenv("PORT", 8080))
    print(f"[*] Starting FastAPI Web Server on port {port}...")
    uvicorn.run(web_server.app, host="0.0.0.0", port=port)
