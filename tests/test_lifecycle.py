from __future__ import annotations

import importlib
import unittest
from unittest.mock import patch

from tests.ccxt_stub import install_ccxt_stub

install_ccxt_stub()


class FakeLifecycleExchange:
    def fetch_balance(self):
        return {"USDT": {"free": 1_000.0, "total": 1_000.0, "used": 0.0}}

    def market(self, symbol):
        return {"contractSize": 1}

    def fetch_order(self, order_id, symbol):
        return {"status": "closed", "filled": 0, "average": 0, "price": 0}

    def fetch_ticker(self, symbol):
        return {"last": 20.0}

    def amount_to_precision(self, symbol, amount):
        return f"{amount:.8f}"


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.bot = importlib.import_module(
            "fra_bot.app")
        self.bot._exchange_instances.clear()
        self.bot._positions.clear()

    def tearDown(self):
        self.bot._exchange_instances.clear()
        self.bot._positions.clear()

    def test_open_fallback_quantity_uses_dynamic_margin(self):
        self.bot._exchange_instances["BINANCE"] = FakeLifecycleExchange()
        opportunity = {
            "symbol": "BTCUSDT",
            "exchange": "BINANCE",
            "side": "sell",
            "rate_pct": 2.0,
            "next_funding_ms": 123456,
            "volume_usdt_24h": 100_000_000,
        }

        with patch.object(self.bot, "check_profitability", return_value=True), \
                patch.object(self.bot, "execute_futures_market_entry",
                             return_value={"id": "entry-1", "filled": 0,
                                           "amount": 0, "average": 0,
                                           "price": 0}), \
                patch.object(self.bot, "notify_position_opened"), \
                patch.object(self.bot, "log_trade_to_csv"), \
                patch.object(self.bot.time, "sleep"):
            ok = self.bot.open_single_leg(opportunity)

        self.assertTrue(ok)
        position = self.bot._positions["BTCUSDT:BINANCE"]
        self.assertAlmostEqual(position["qty"], 14.0)
        self.assertAlmostEqual(position["margin_usdt"], 280.0)


if __name__ == "__main__":
    unittest.main()
