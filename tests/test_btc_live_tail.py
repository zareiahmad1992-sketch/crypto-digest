import unittest

from collect_btc_live_tail import _merge_tail


def candle(ts, source="binance_usdm"):
    return {
        "symbol": "BTCUSDT", "source": source, "interval": "15m",
        "open_time_ms": ts, "close_time_ms": ts + 899_999,
        "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5,
        "volume": 10.0,
    }


def validator(rows, interval):
    if any(b["open_time_ms"] - a["open_time_ms"] != 900_000 for a, b in zip(rows, rows[1:])):
        raise ValueError("gap")


class LiveTailTests(unittest.TestCase):
    def test_empty_tail_preserves_archive(self):
        original = [candle(0)]
        self.assertEqual(_merge_tail(original, [], "15m", 900_000, validator), original)

    def test_contiguous_tail_appends(self):
        result = _merge_tail([candle(0)], [candle(900_000)], "15m", 900_000, validator)
        self.assertEqual([x["open_time_ms"] for x in result], [0, 900_000])

    def test_gap_at_archive_boundary_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "does not continue archive"):
            _merge_tail([candle(0)], [candle(1_800_000)], "15m", 900_000, validator)

    def test_internal_gap_is_rejected_by_validator(self):
        with self.assertRaisesRegex(ValueError, "gap"):
            _merge_tail([candle(0)], [candle(900_000), candle(2_700_000)], "15m", 900_000, validator)


if __name__ == "__main__":
    unittest.main()
