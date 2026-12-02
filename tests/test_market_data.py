import unittest
from unittest.mock import patch
import pandas as pd

import market_data


class MarketDataTests(unittest.TestCase):
    def test_market_all_rejects_invalid_page(self):
        with self.assertRaises(ValueError):
            market_data.query_market_all(page=0)

    def test_market_all_rejects_oversized_page(self):
        with self.assertRaises(ValueError):
            market_data.query_market_all(page_size=201)

    def test_top_gainers_rejects_invalid_direction_limit(self):
        with self.assertRaises(ValueError):
            market_data.query_top_gainers(limit=101)

    def test_top_gainers_rejects_invalid_direction(self):
        with self.assertRaises(ValueError):
            market_data.query_top_gainers(direction="sideways")

    def test_history_rejects_bad_dates(self):
        with self.assertRaises(ValueError):
            market_data.query_stock_history("600519", "20260230", "20260101")

    def test_history_rejects_bad_symbol(self):
        with self.assertRaises(ValueError):
            market_data.query_stock_history("60051", "20260101", "20260131")

    def test_history_rejects_bad_period(self):
        with self.assertRaises(ValueError):
            market_data.query_stock_history("600519", "20260101", "20260131", period="minute")

    def test_records_converts_numpy_values(self):
        rows = market_data._records(pd.DataFrame([{"代码": "600519", "价格": 10.5}]))
        self.assertEqual(rows[0]["代码"], "600519")
        self.assertEqual(rows[0]["价格"], 10.5)


if __name__ == "__main__":
    unittest.main()
