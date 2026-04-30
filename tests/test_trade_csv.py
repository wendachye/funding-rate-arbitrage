from __future__ import annotations

import csv
import os
import tempfile
import unittest
from unittest.mock import patch

from fra_bot.reporting import trade_csv


class TradeCsvTests(unittest.TestCase):
    def test_writes_v2_header_and_rich_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trade_log.csv")
            with patch.object(trade_csv, "TRADE_LOG_CSV", path):
                trade_csv.log_trade_to_csv(
                    "OPEN",
                    "BTCUSDT",
                    exchange="BINANCE",
                    side="SHORT",
                    rate_pct=2.0,
                    volume_usdt_24h=100_000_000,
                    margin_usdt=280,
                    leverage=1,
                    qty=14,
                    entry_price=20,
                    entry_slippage_pct=0.25,
                    exit_slippage_pct=0.5,
                    total_slippage_pct=0.75,
                    orderbook_filled_pct=100,
                    estimated_fee_usdt=0.336,
                    estimated_total_cost_usdt=1.25,
                    estimated_net_usdt=4.35,
                    profit_ratio=4.48,
                    reason="opened",
                )

                with open(path, newline="", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["exchange"], "BINANCE")
        self.assertEqual(rows[0]["side"], "SHORT")
        self.assertEqual(rows[0]["entry_slippage_pct"], "0.25")
        self.assertEqual(rows[0]["estimated_net_usdt"], "4.35")
        self.assertIn("price_move_pct", rows[0])

    def test_legacy_header_is_preserved_as_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trade_log.csv")
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["timestamp", "action", "symbol"])
                writer.writerow(["old", "OPEN", "BTCUSDT"])

            with patch.object(trade_csv, "TRADE_LOG_CSV", path):
                trade_csv.log_trade_to_csv(
                    "OPEN", "ETHUSDT", exchange="BINANCE")

            backups = [
                name for name in os.listdir(tmp)
                if name.startswith("trade_log.csv.legacy_")
            ]
            with open(path, newline="", encoding="utf-8") as f:
                header = next(csv.reader(f))

        self.assertEqual(len(backups), 1)
        self.assertEqual(header, trade_csv.TRADE_LOG_FIELDS)


if __name__ == "__main__":
    unittest.main()
