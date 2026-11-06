"""Unit Tests for Bybit Futures Demo Trading Bot Modules."""

import os
import sys
import unittest
import pandas as pd
from datetime import datetime, timezone

# Add module paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "trader-broker"))
sys.path.insert(0, os.path.join(BASE_DIR, "trader-scanner"))
sys.path.insert(0, os.path.join(BASE_DIR, "trader-entry"))
sys.path.insert(0, os.path.join(BASE_DIR, "trader-exit"))
sys.path.insert(0, os.path.join(BASE_DIR, "trader-budget"))
sys.path.insert(0, os.path.join(BASE_DIR, "trader-risk"))
sys.path.insert(0, os.path.join(BASE_DIR, "trader-pelosi"))

from ticket import BybitBroker
from scan import BybitScanner, is_market_open
from entry import BybitEntryDetector
from exit import BybitExitPlanner
from size import BybitPositionSizer
from check import BybitRiskGate
from sentiment import BybitSentimentTracker


class TestBybitBrokerPrecision(unittest.TestCase):
    """Tests instrument precision, step size, and tick size formatting."""

    def setUp(self):
        self.broker = BybitBroker(testnet=True)
        # Mock instrument caches to avoid network flakiness in unit tests
        self.broker.instrument_cache["BTCUSDT"] = {
            "symbol": "BTCUSDT",
            "minOrderQty": "0.001",
            "maxOrderQty": "1000.0",
            "qtyStep": "0.001",
            "tickSize": "0.10",
            "minNotional": "5.0"
        }
        self.broker.instrument_cache["XAUUSDT"] = {
            "symbol": "XAUUSDT",
            "minOrderQty": "0.001",
            "maxOrderQty": "250.0",
            "qtyStep": "0.001",
            "tickSize": "0.01",
            "minNotional": "5.0"
        }

    def test_format_qty(self):
        # Truncates down to nearest step
        self.assertEqual(self.broker.format_qty("BTCUSDT", 0.01289), "0.012")
        self.assertEqual(self.broker.format_qty("XAUUSDT", 1.54321), "1.543")

    def test_format_price(self):
        # Rounds half up to nearest tick
        self.assertEqual(self.broker.format_price("BTCUSDT", 75123.456), "75123.50")
        self.assertEqual(self.broker.format_price("XAUUSDT", 4033.784), "4033.78")

    def test_min_qty_rejection(self):
        with self.assertRaises(ValueError):
            self.broker.format_qty("BTCUSDT", 0.0005)


class TestExitPlanner(unittest.TestCase):
    """Tests Long and Short Exit Planning with ATR and R:R rules."""

    def setUp(self):
        self.planner = BybitExitPlanner(default_rr=2.0, atr_multiplier=1.5)

    def test_long_exit_plan(self):
        plan = self.planner.plan_trade(
            symbol="BTCUSDT",
            direction="LONG",
            entry_price=75000.0,
            atr=200.0,
            rr_ratio=2.0
        )
        self.assertTrue(plan["valid"])
        self.assertEqual(plan["direction"], "LONG")
        # SL = 75000 - 1.5 * 200 = 74700
        self.assertEqual(plan["stop_loss"], 74700.0)
        # Risk = 300, TP = 75000 + 2 * 300 = 75600
        self.assertEqual(plan["take_profit"], 75600.0)
        self.assertEqual(plan["reward_risk_ratio"], 2.0)

    def test_short_exit_plan(self):
        plan = self.planner.plan_trade(
            symbol="XAUUSDT",
            direction="SHORT",
            entry_price=4050.0,
            atr=10.0,
            rr_ratio=2.0
        )
        self.assertTrue(plan["valid"])
        self.assertEqual(plan["direction"], "SHORT")
        # SL = 4050 + 1.5 * 10 = 4065
        self.assertEqual(plan["stop_loss"], 4065.0)
        # Risk = 15, TP = 4050 - 2 * 15 = 4020
        self.assertEqual(plan["take_profit"], 4020.0)

    def test_invalid_sl_side_rejected(self):
        # Long SL cannot be above entry
        with self.assertRaises(ValueError):
            self.planner.plan_trade(symbol="BTCUSDT", direction="LONG", entry_price=75000.0, custom_stop=76000.0)

        # Short SL cannot be below entry
        with self.assertRaises(ValueError):
            self.planner.plan_trade(symbol="BTCUSDT", direction="SHORT", entry_price=75000.0, custom_stop=74000.0)


class TestPositionSizerAndLiquidation(unittest.TestCase):
    """Tests risk-based sizing and liquidation buffer enforcement."""

    def setUp(self):
        self.sizer = BybitPositionSizer(default_risk_pct=2.0, default_leverage=5)

    def test_liquidation_calculation(self):
        # Long entry 100, lev 5, mmr 0.005 -> liq = 100 * (1 - 0.2 + 0.005) = 80.5
        liq_long = self.sizer.calculate_liquidation_price(100.0, 5, "LONG", mmr=0.005)
        self.assertAlmostEqual(liq_long, 80.5)

        # Short entry 100, lev 5, mmr 0.005 -> liq = 100 * (1 + 0.2 - 0.005) = 119.5
        liq_short = self.sizer.calculate_liquidation_price(100.0, 5, "SHORT", mmr=0.005)
        self.assertAlmostEqual(liq_short, 119.5)

    def test_size_order_sizing(self):
        lot_info = {"qtyStep": "0.001", "minOrderQty": "0.001", "minNotional": 5.0}
        order = self.sizer.size_order(
            symbol="BTCUSDT",
            direction="LONG",
            entry_price=75000.0,
            stop_loss_price=74000.0,
            take_profit_price=77000.0,
            balance=10000.0,
            risk_pct=2.0,
            leverage=5,
            lot_info=lot_info
        )
        self.assertTrue(order["valid"])
        # Risk capital = 10000 * 0.02 = 200. Risk per unit = 1000. Target qty = 0.2
        self.assertEqual(order["qty"], 0.2)
        self.assertEqual(order["actual_risk_dollars"], 200.0)
        self.assertEqual(order["actual_risk_pct"], 2.0)


class TestRiskGateAndCircuitBreaker(unittest.TestCase):
    """Tests risk gate rules and 5% daily drawdown breaker."""

    def setUp(self):
        test_dir = os.path.join(BASE_DIR, "trader", "test_state")
        self.gate = BybitRiskGate(max_risk_pct=2.0, daily_drawdown_limit_pct=5.0, state_dir=test_dir)

    def test_circuit_breaker(self):
        # Starting balance $10,000
        state = self.gate.update_balance_tracking(10000.0, 10000.0)
        self.assertFalse(state["circuit_breaker_active"])

        # Balance drops to $9,400 (6% loss > 5% limit)
        state_dropped = self.gate.update_balance_tracking(9400.0, 9400.0)
        self.assertTrue(state_dropped["circuit_breaker_active"])

        # Order must be blocked by circuit breaker
        dummy_order = {
            "symbol": "BTCUSDT", "direction": "LONG", "notional_value": 5000.0,
            "initial_margin": 1000.0, "actual_risk_dollars": 100.0,
            "entry_price": 75000.0, "stop_loss": 74000.0, "leverage": 5
        }
        passed, reasons = self.gate.check_order(dummy_order, 9400.0, 9400.0, [])
        self.assertFalse(passed)
        self.assertTrue(any("CIRCUIT BREAKER" in r for r in reasons))


class TestMarketHours(unittest.TestCase):
    """Tests 24/7 crypto and 24/5 gold trading hours."""

    def test_crypto_always_open(self):
        dt_sunday = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        is_open, _ = is_market_open("BTCUSDT", dt_sunday)
        self.assertTrue(is_open)

    def test_gold_closed_saturday(self):
        # Saturday
        dt_saturday = datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)
        is_open, _ = is_market_open("XAUUSDT", dt_saturday)
        self.assertFalse(is_open)

    def test_gold_open_weekday(self):
        # Wednesday
        dt_wed = datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc)
        is_open, _ = is_market_open("XAUUSDT", dt_wed)
        self.assertTrue(is_open)


if __name__ == "__main__":
    unittest.main()
