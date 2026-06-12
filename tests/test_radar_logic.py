import unittest

import pandas as pd

from main import analyze_history, normalize_code, normalize_codes


def make_history(close_values, volume_values):
    index = pd.date_range("2026-01-01", periods=len(close_values), freq="B")
    return pd.DataFrame(
        {
            "Close": close_values,
            "Volume": volume_values,
        },
        index=index,
    )


class RadarLogicTest(unittest.TestCase):
    def test_normalize_code_adds_exchange_suffix(self):
        self.assertEqual(normalize_code("600519"), "600519.SS")
        self.assertEqual(normalize_code("000001"), "000001.SZ")
        self.assertEqual(normalize_code(" 300750.sz "), "300750.SZ")

    def test_normalize_codes_keeps_order_and_deduplicates(self):
        self.assertEqual(
            normalize_codes(["600519", "600519.SS", "", "000001"]),
            ["600519.SS", "000001.SZ"],
        )

    def test_analyze_history_returns_signal_when_all_rules_match(self):
        closes = [10 + i * 0.1 for i in range(64)]
        closes.append(closes[-1] * 1.05)
        volumes = [1000] * 64 + [2600]

        signal, error = analyze_history("000001.SZ", make_history(closes, volumes), name="平安银行")

        self.assertIsNone(error)
        self.assertIsNotNone(signal)
        self.assertEqual(signal.code, "000001.SZ")
        self.assertEqual(signal.name, "平安银行")
        self.assertGreater(signal.volume_ratio, 2)
        self.assertGreater(signal.change_pct, 3)

    def test_analyze_history_skips_when_volume_does_not_surge(self):
        closes = [10 + i * 0.1 for i in range(64)]
        closes.append(closes[-1] * 1.05)
        volumes = [1000] * 65

        signal, error = analyze_history("000001.SZ", make_history(closes, volumes))

        self.assertIsNone(signal)
        self.assertIsNone(error)

    def test_analyze_history_reports_insufficient_data(self):
        signal, error = analyze_history(
            "000001.SZ",
            make_history([10, 10.5, 11], [1000, 1000, 3000]),
        )

        self.assertIsNone(signal)
        self.assertIn("数据不足", error)


if __name__ == "__main__":
    unittest.main()
