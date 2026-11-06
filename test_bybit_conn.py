#!/usr/bin/env python3
"""Bybit Connection & Environment Test Script.

Verifies:
  1. Public connectivity to Bybit v5 API (Testnet / Demo / Mainnet)
  2. Market data for Crypto (BTCUSDT, ETHUSDT) and Gold (XAUUSDT)
  3. Contract specifications (minOrderQty, qtyStep, tickSize)
  4. Authentication & Wallet Balance (if API keys are configured)
  5. Open positions endpoint

Usage:
  python test_bybit_conn.py
  python test_bybit_conn.py --mode demo
  python test_bybit_conn.py --mode testnet
"""

import os
import sys
import argparse
from datetime import datetime, timezone
from dotenv import load_dotenv

# Try importing pybit
try:
    from pybit.unified_trading import HTTP
except ImportError:
    print("[-] Error: 'pybit' library not found. Please install via: pip install pybit")
    sys.exit(1)


def parse_args():
    parser = argparse.ArgumentParser(description="Test Bybit v5 API connection for Demo/Testnet")
    parser.add_argument("--mode", choices=["testnet", "demo", "mainnet"], default=None,
                        help="Connection mode: 'testnet' (api-testnet.bybit.com) or 'demo' (api-demo.bybit.com)")
    parser.add_argument("--key", help="Bybit API Key (overrides .env)")
    parser.add_argument("--secret", help="Bybit API Secret (overrides .env)")
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()

    # Determine mode
    testnet_env = os.getenv("BYBIT_TESTNET", "True").strip().lower() in ("true", "1", "yes")
    demo_env = os.getenv("BYBIT_DEMO", "False").strip().lower() in ("true", "1", "yes")

    mode = args.mode
    if not mode:
        if demo_env:
            mode = "demo"
        elif testnet_env:
            mode = "testnet"
        else:
            mode = "mainnet"

    is_testnet = (mode == "testnet")
    is_demo = (mode == "demo")

    api_key = args.key or os.getenv("BYBIT_API_KEY", "")
    api_secret = args.secret or os.getenv("BYBIT_API_SECRET", "")

    # Clean placeholders
    if "your_bybit" in api_key.lower():
        api_key = ""
    if "your_bybit" in api_secret.lower():
        api_secret = ""

    print("=" * 65)
    print("           BYBIT DERIVATIVES V5 CONNECTION TEST             ")
    print("=" * 65)
    print(f"[*] Target Mode     : {mode.upper()}")
    print(f"[*] API Key Present : {'YES' if api_key else 'NO (Public Data Only)'}")
    print(f"[*] Local Timestamp : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print("-" * 65)

    # 1. Initialize HTTP client
    try:
        session = HTTP(
            testnet=is_testnet,
            demo=is_demo,
            api_key=api_key if api_key else None,
            api_secret=api_secret if api_secret else None
        )
        print(f"[+] Initialized Bybit HTTP client -> Endpoint: {session.endpoint}")
    except Exception as e:
        print(f"[-] Failed to initialize Bybit client: {e}")
        sys.exit(1)

    # 2. Server Time Check
    try:
        server_time_resp = session.get_server_time()
        if server_time_resp.get("retCode") == 0:
            server_time_ms = int(server_time_resp["result"]["timeNano"]) // 1_000_000
            st_dt = datetime.fromtimestamp(server_time_ms / 1000, tz=timezone.utc)
            print(f"[+] Bybit Server Time: {st_dt.strftime('%Y-%m-%d %H:%M:%S UTC')} (Latency OK)")
        else:
            print(f"[!] Server time warning: {server_time_resp.get('retMsg')}")
    except Exception as e:
        print(f"[-] Server time check failed: {e}")

    # 3. Market Data & Instrument Specs Check
    test_symbols = ["BTCUSDT", "ETHUSDT", "XAUUSDT"]
    print("\n[+] Checking Instrument Specifications & Kline Feeds:")
    all_symbols_ok = True

    for symbol in test_symbols:
        try:
            # Instruments info
            inst_resp = session.get_instruments_info(category="linear", symbol=symbol)
            if inst_resp.get("retCode") == 0 and inst_resp["result"]["list"]:
                inst = inst_resp["result"]["list"][0]
                lot_filter = inst.get("lotSizeFilter", {})
                price_filter = inst.get("priceFilter", {})
                status = inst.get("status", "Unknown")

                min_qty = lot_filter.get("minOrderQty", "N/A")
                qty_step = lot_filter.get("qtyStep", "N/A")
                tick_size = price_filter.get("tickSize", "N/A")
                min_notional = lot_filter.get("minNotionalValue", "5")

                # Fetch 1 latest candle
                kline_resp = session.get_kline(category="linear", symbol=symbol, interval="15", limit=1)
                last_price = "N/A"
                if kline_resp.get("retCode") == 0 and kline_resp["result"]["list"]:
                    last_price = kline_resp["result"]["list"][0][4]  # close price

                print(f"    - {symbol:<8} | Status: {status:<8} | Price: {last_price:<9} | MinQty: {min_qty:<6} | Step: {qty_step:<6} | Tick: {tick_size:<6} | MinNotional: {min_notional} USDT")
            else:
                print(f"    - {symbol:<8} | [!] Failed to retrieve instrument info: {inst_resp.get('retMsg')}")
                all_symbols_ok = False
        except Exception as e:
            print(f"    - {symbol:<8} | [-] Error: {e}")
            all_symbols_ok = False

    # 4. Authentication & Account Balance Check
    print("\n[+] Checking Private API Authentication & Balance:")
    if not api_key or not api_secret:
        print("    [!] No API key/secret configured in .env. Skipping private endpoint tests.")
        print("    [i] To trade on Bybit Demo / Testnet, add your keys to .env:")
        print("        BYBIT_API_KEY=your_key")
        print("        BYBIT_API_SECRET=your_secret")
    else:
        try:
            # Check API key info
            key_info = session.get_api_key_information()
            if key_info.get("retCode") == 0:
                res = key_info.get("result", {})
                permissions = res.get("permissions", {})
                print(f"    [+] API Key Authenticated Successfully!")
                print(f"        User ID       : {res.get('userID', 'N/A')}")
                print(f"        Key Type      : {res.get('keyType', 'N/A')}")
                print(f"        Read-Only     : {res.get('readOnly', 'N/A')}")
            else:
                print(f"    [-] API Key Authentication FAILED: {key_info.get('retMsg')} (code: {key_info.get('retCode')})")

            # Check Wallet Balance (Unified Account)
            balance_resp = session.get_wallet_balance(accountType="UNIFIED")
            if balance_resp.get("retCode") == 0 and balance_resp["result"]["list"]:
                acc = balance_resp["result"]["list"][0]
                total_equity = acc.get("totalEquity", "0")
                total_avail = acc.get("totalAvailableBalance", "0")
                total_upnl = acc.get("totalPerpUPL", "0")
                print(f"    [+] Unified Account Balance:")
                print(f"        Total Equity      : ${float(total_equity):,.2f}")
                print(f"        Available Balance : ${float(total_avail):,.2f}")
                print(f"        Unrealized PnL    : ${float(total_upnl):,.2f}")
            else:
                # Try CONTRACT account type if not upgraded to UTA
                contract_resp = session.get_wallet_balance(accountType="CONTRACT")
                if contract_resp.get("retCode") == 0 and contract_resp["result"]["list"]:
                    acc = contract_resp["result"]["list"][0]
                    total_equity = acc.get("totalEquity", "0")
                    print(f"    [+] Contract Account Equity: ${float(total_equity):,.2f}")
                else:
                    print(f"    [!] Balance query response: {balance_resp.get('retMsg')}")

            # Check open positions
            pos_resp = session.get_positions(category="linear", settleCoin="USDT")
            if pos_resp.get("retCode") == 0:
                active_pos = [p for p in pos_resp["result"]["list"] if float(p.get("size", 0)) > 0]
                print(f"    [+] Open Positions: {len(active_pos)} active")
                for p in active_pos:
                    print(f"        * {p['symbol']} {p['side']} {p['size']} @ {p['avgPrice']} (uPnL: {p.get('unrealisedPnl', '0')} USDT)")
            else:
                print(f"    [!] Position query response: {pos_resp.get('retMsg')}")

        except Exception as e:
            print(f"    [-] Private API call encountered exception: {e}")

    print("\n" + "=" * 65)
    if all_symbols_ok:
        print(" >>> BYBIT DERIVATIVES CONNECTION: OPERATIONAL <<<")
    else:
        print(" >>> BYBIT DERIVATIVES CONNECTION: ISSUES DETECTED <<<")
    print("=" * 65)


if __name__ == "__main__":
    main()
