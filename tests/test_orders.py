from __future__ import annotations

import unittest

from tests.ccxt_stub import install_ccxt_stub

install_ccxt_stub()

from fra_bot.trading import orders
from fra_bot.trading.exchange_factory import _exchange_instances


class FakeExchange:
    def __init__(self, price=10, contract_size=1, min_amount=0):
        self.price = price
        self.contract_size = contract_size
        self.min_amount = min_amount

    def fetch_ticker(self, symbol):
        return {"last": self.price}

    def market(self, symbol):
        return {
            "contractSize": self.contract_size,
            "limits": {"amount": {"min": self.min_amount}},
            "precision": {"amount": 0},
        }

    def amount_to_precision(self, symbol, amount):
        return f"{amount:.8f}"


class OrderTests(unittest.TestCase):
    def setUp(self):
        _exchange_instances.clear()

    def tearDown(self):
        _exchange_instances.clear()

    def test_dry_run_entry_uses_contract_size_for_quantity(self):
        _exchange_instances["BINANCE"] = FakeExchange(
            price=10, contract_size=2)

        order = orders.execute_futures_market_entry(
            "BINANCE", "BTCUSDT", "buy", 100)

        self.assertIsNotNone(order)
        self.assertEqual(order["status"], "dry_run")
        self.assertAlmostEqual(order["filled"], 5.0)
        self.assertEqual(order["cost"], 100)

    def test_entry_rejects_position_below_min_amount(self):
        _exchange_instances["BINANCE"] = FakeExchange(
            price=10, contract_size=1, min_amount=20)

        order = orders.execute_futures_market_entry(
            "BINANCE", "BTCUSDT", "buy", 100)

        self.assertIsNone(order)


if __name__ == "__main__":
    unittest.main()
