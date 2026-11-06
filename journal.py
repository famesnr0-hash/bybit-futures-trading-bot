#!/usr/bin/env python3
"""Trading Journal & Database Logger.

Records every trade execution, result, and balance checkpoint into:
1. SQLite Database (data/journal.db)
2. CSV Export file (data/trading_journal.csv)
"""

import os
import sqlite3
from datetime import datetime, timezone
import pandas as pd

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "journal.db")
CSV_PATH = os.path.join(os.path.dirname(__file__), "data", "trading_journal.csv")


def init_journal_db():
    """Initializes the database schema if not present."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            entry_price REAL NOT NULL,
            exit_price REAL,
            stop_loss REAL NOT NULL,
            take_profit REAL NOT NULL,
            qty REAL NOT NULL,
            pnl_dollar REAL DEFAULT 0.0,
            pnl_r REAL DEFAULT 0.0,
            status TEXT NOT NULL,
            reason TEXT,
            balance_after REAL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS hourly_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            wallet_balance REAL NOT NULL,
            daily_drawdown_pct REAL NOT NULL,
            open_positions_count INTEGER NOT NULL,
            notes TEXT
        )
    """)
    conn.commit()
    conn.close()


def log_trade(symbol: str, side: str, entry_price: float, sl: float, tp: float, qty: float, reason: str = "", balance: float = 0.0, status: str = "OPEN") -> int:
    """Logs a new trade or order."""
    init_journal_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    cursor.execute("""
        INSERT INTO trades (timestamp, symbol, side, entry_price, stop_loss, take_profit, qty, status, reason, balance_after)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (now_str, symbol.upper(), side.upper(), float(entry_price), float(sl), float(tp), float(qty), status, reason, float(balance)))
    trade_id = cursor.lastrowid
    conn.commit()
    conn.close()
    export_to_csv()
    return trade_id


def close_trade(trade_id: int, exit_price: float, pnl_dollar: float, pnl_r: float, balance_after: float):
    """Closes an active trade in the journal."""
    init_journal_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE trades
        SET exit_price = ?, pnl_dollar = ?, pnl_r = ?, status = 'CLOSED', balance_after = ?
        WHERE id = ?
    """, (float(exit_price), float(pnl_dollar), float(pnl_r), float(balance_after), trade_id))
    conn.commit()
    conn.close()
    export_to_csv()


def log_hourly_snapshot(balance: float, drawdown_pct: float, open_count: int, notes: str = ""):
    """Logs hourly snapshot."""
    init_journal_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    cursor.execute("""
        INSERT INTO hourly_snapshots (timestamp, wallet_balance, daily_drawdown_pct, open_positions_count, notes)
        VALUES (?, ?, ?, ?, ?)
    """, (now_str, float(balance), float(drawdown_pct), int(open_count), notes))
    conn.commit()
    conn.close()


def export_to_csv() -> str:
    """Exports SQLite trades table to CSV."""
    init_journal_db()
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("SELECT * FROM trades ORDER BY id DESC", conn)
    conn.close()
    os.makedirs(os.path.dirname(CSV_PATH), exist_ok=True)
    df.to_csv(CSV_PATH, index=False)
    return CSV_PATH


def get_recent_trades(limit: int = 50) -> list:
    """Returns recent trades as list of dicts."""
    init_journal_db()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


if __name__ == "__main__":
    init_journal_db()
    print("Journal database initialized at:", DB_PATH)
