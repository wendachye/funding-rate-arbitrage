from __future__ import annotations

import unittest
from unittest.mock import patch

from fra_bot.core import opportunities


class OpportunityTests(unittest.TestCase):
    def test_finds_long_short_and_volume_skips(self):
        def fake_xcfg(exchange, key):
            values = {
                "min_fr_pct": 1.3,
                "min_volume_usdt_24h": 50_000_000,
            }
            return values[key]

        all_results = {
            "binance": {
                "BTCUSDT": {
                    "rate_percent_per_hour": 0.25,
                    "interval_seconds": 28800,
                    "next_funding_ms": 2_000,
                    "volume_usdt_24h": 100_000_000,
                },
                "ETHUSDT": {
                    "rate_percent_per_hour": -0.20,
                    "interval_seconds": 28800,
                    "next_funding_ms": 1_000,
                    "volume_usdt_24h": 100_000_000,
                },
                "LOWUSDT": {
                    "rate_percent_per_hour": 0.50,
                    "interval_seconds": 28800,
                    "next_funding_ms": 1_500,
                    "volume_usdt_24h": 1,
                },
                "SMALLUSDT": {
                    "rate_percent_per_hour": 0.01,
                    "interval_seconds": 28800,
                    "next_funding_ms": 1_500,
                    "volume_usdt_24h": 100_000_000,
                },
            }
        }

        with patch.object(opportunities, "TRADEABLE_EXCHANGES", ["BINANCE"]), \
                patch.object(opportunities, "_now_ms", return_value=0), \
                patch.object(opportunities, "_xcfg", side_effect=fake_xcfg):
            opps, volume_skipped = opportunities.find_best_fr_opportunities(
                all_results)

        self.assertEqual([o["symbol"] for o in opps], ["ETHUSDT", "BTCUSDT"])
        self.assertEqual(opps[0]["side"], "buy")
        self.assertAlmostEqual(opps[0]["rate_pct"], -1.6)
        self.assertEqual(opps[1]["side"], "sell")
        self.assertAlmostEqual(opps[1]["rate_pct"], 2.0)
        self.assertEqual(len(volume_skipped), 1)
        self.assertEqual(volume_skipped[0]["symbol"], "LOWUSDT")


if __name__ == "__main__":
    unittest.main()
