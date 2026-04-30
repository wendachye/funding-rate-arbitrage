from __future__ import annotations

import unittest

from fra_bot.core.helpers import (
    _extract_list_of_dicts_any_shape,
    _parse_percent_or_decimal_to_decimal,
    _safe_float,
    _safe_int,
)


class HelperTests(unittest.TestCase):
    def test_safe_number_parsing(self):
        self.assertEqual(_safe_float(" 1.25 "), 1.25)
        self.assertIsNone(_safe_float(""))
        self.assertEqual(_safe_int("10.9"), 10)
        self.assertIsNone(_safe_int(True))

    def test_parse_percent_or_decimal(self):
        self.assertEqual(_parse_percent_or_decimal_to_decimal("1.5%"), 0.015)
        self.assertEqual(_parse_percent_or_decimal_to_decimal("0.015"), 0.015)
        self.assertIsNone(_parse_percent_or_decimal_to_decimal("bad"))

    def test_extract_list_from_nested_exchange_shape(self):
        payload = {"result": {"data": [{"symbol": "BTCUSDT"}]}}
        self.assertEqual(
            _extract_list_of_dicts_any_shape(payload),
            [{"symbol": "BTCUSDT"}],
        )
        self.assertIsNone(_extract_list_of_dicts_any_shape(["not-a-dict"]))


if __name__ == "__main__":
    unittest.main()
