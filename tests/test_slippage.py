from __future__ import annotations

import unittest
from unittest.mock import patch

from tests.ccxt_stub import install_ccxt_stub

install_ccxt_stub()

from fra_bot.risk import slippage
from fra_bot.trading.exchange_factory import _exchange_instances


class FakeOrderBookExchange:
    def __init__(self, order_book):
        self.order_book = order_book

    def fetch_order_book(self, symbol, limit):
        return self.order_book


class SlippageTests(unittest.TestCase):
    def setUp(self):
        _exchange_instances.clear()

    def tearDown(self):
        _exchange_instances.clear()

    def fake_xcfg(self, exchange, key):
        values = {
            "orderbook_check": True,
            "orderbook_depth": 20,
            "taker_fee_pct": 0.06,
            "min_profit_factor": 1.2,
        }
        return values[key]

    def test_estimate_slippage_walks_entry_and_exit_book(self):
        _exchange_instances["BINANCE"] = FakeOrderBookExchange({
            "bids": [[99, 2]],
            "asks": [[101, 2]],
        })

        with patch.object(slippage, "_xcfg", side_effect=self.fake_xcfg):
            estimate = slippage.estimate_slippage(
                "BINANCE", "BTCUSDT", "buy", 100)

        self.assertIsNotNone(estimate)
        self.assertEqual(estimate["mid_price"], 100)
        self.assertAlmostEqual(estimate["slippage_usdt"], 1.0)
        self.assertAlmostEqual(estimate["exit_slippage_usdt"], 1.0)
        self.assertAlmostEqual(estimate["fee_usdt"], 0.12)
        self.assertAlmostEqual(estimate["total_cost_usdt"], 2.12)
        self.assertTrue(estimate["book_depth_ok"])

    def test_check_profitability_rejects_unverifiable_order_book(self):
        _exchange_instances["BINANCE"] = FakeOrderBookExchange({
            "bids": [],
            "asks": [],
        })

        with patch.object(slippage, "_xcfg", side_effect=self.fake_xcfg), \
                patch.object(slippage, "send_telegram") as send_telegram:
            ok = slippage.check_profitability(
                "BINANCE", "BTCUSDT", "buy", 5.0, 100)

        self.assertFalse(ok)
        send_telegram.assert_called_once()

    def test_check_profitability_accepts_profitable_and_rejects_unprofitable(self):
        _exchange_instances["BINANCE"] = FakeOrderBookExchange({
            "bids": [[99, 2]],
            "asks": [[101, 2]],
        })

        with patch.object(slippage, "_xcfg", side_effect=self.fake_xcfg), \
                patch.object(slippage, "send_telegram"):
            self.assertTrue(slippage.check_profitability(
                "BINANCE", "BTCUSDT", "buy", 5.0, 100))
            self.assertFalse(slippage.check_profitability(
                "BINANCE", "BTCUSDT", "buy", 1.0, 100))

    def test_check_profitability_rejects_slippage_cap_breach(self):
        _exchange_instances["BINANCE"] = FakeOrderBookExchange({
            "bids": [[99, 2]],
            "asks": [[101, 2]],
        })

        def strict_xcfg(exchange, key):
            if key == "max_entry_slippage_pct":
                return 0.5
            return self.fake_xcfg(exchange, key)

        with patch.object(slippage, "_xcfg", side_effect=strict_xcfg), \
                patch.object(slippage, "send_telegram") as send_telegram:
            ok = slippage.check_profitability(
                "BINANCE", "BTCUSDT", "buy", 5.0, 100)

        self.assertFalse(ok)
        send_telegram.assert_called_once()


if __name__ == "__main__":
    unittest.main()
