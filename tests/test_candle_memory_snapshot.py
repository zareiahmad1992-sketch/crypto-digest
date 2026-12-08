import tempfile
import unittest
from pathlib import Path

from candle_memory_snapshot import build_trade_snapshot


def resample_1h(rows):
    buckets = {}
    for row in rows:
        hour = (row["time"] // 3_600_000) * 3_600_000
        buckets.setdefault(hour, []).append(row)
    out = []
    for hour, group in sorted(buckets.items()):
        group.sort(key=lambda item: item["time"])
        expected = [hour + i * 900_000 for i in range(4)]
        if [item["time"] for item in group] != expected:
            continue
        out.append({
            "time": hour,
            "open": group[0]["open"],
            "high": max(x["high"] for x in group),
            "low": min(x["low"] for x in group),
            "close": group[-1]["close"],
            "volume": sum(x["volume"] for x in group),
        })
    return out


class CandleMemorySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.start = 1_800_000_000_000
        self.rows = []
        for i in range(4 * 126):
            ts = self.start + i * 900_000
            self.rows.append({
                "time": ts, "open": 100 + i, "high": 101 + i,
                "low": 99 + i, "close": 100.5 + i, "volume": 1.0,
            })

    def test_writes_both_timeframes_from_memory(self):
        ob_time = self.start + 120 * 3_600_000
        trade_end = ob_time + 2 * 3_600_000
        with tempfile.TemporaryDirectory() as tmp:
            result = build_trade_snapshot(
                downloaded={"btc_usdt": self.rows},
                available={"btc_usdt": self.rows},
                symbol="BTC/USDT",
                ob_time_1h_ms=ob_time,
                trade_end_ms=trade_end,
                out_dir=tmp,
                resample_1h_fn=resample_1h,
                run_id="test",
                backtest_commit="abc123",
                snapshot_commit="def456",
                setup_id="BTC/USDT:setup-1",
            )
            one_h = result["timeframes"]["1H"]
            fifteen = result["timeframes"]["15m"]
            self.assertEqual(one_h["present_count"], 122)
            self.assertEqual(fifteen["present_count"], 489)
            self.assertEqual(one_h["missing_count"], 0)
            self.assertEqual(fifteen["missing_count"], 0)
            self.assertEqual(len(one_h["sha256"]), 64)
            self.assertTrue(Path(one_h["csv_file"]).exists())
            self.assertTrue(Path(fifteen["csv_file"]).exists())
            self.assertEqual(result["network_requests_made"], 0)


    def test_hourly_snapshot_never_includes_unclosed_hour(self):
        ob_time = self.start + 120 * 3_600_000
        trade_end = ob_time + 2 * 3_600_000 + 30 * 60_000
        with tempfile.TemporaryDirectory() as tmp:
            result = build_trade_snapshot(
                downloaded={"btc_usdt": self.rows},
                available={"btc_usdt": self.rows},
                symbol="BTC/USDT",
                ob_time_1h_ms=ob_time,
                trade_end_ms=trade_end,
                out_dir=tmp,
                resample_1h_fn=resample_1h,
                run_id="test",
                backtest_commit="abc123",
            )
            import csv
            one_h = list(csv.DictReader(open(result["timeframes"]["1H"]["csv_file"])))
            fifteen = list(csv.DictReader(open(result["timeframes"]["15m"]["csv_file"])))
            h1_times = {int(__import__("datetime").datetime.fromisoformat(r["open_ts_utc"].replace("Z", "+00:00")).timestamp() * 1000) for r in one_h}
            m15_times = {int(__import__("datetime").datetime.fromisoformat(r["open_ts_utc"].replace("Z", "+00:00")).timestamp() * 1000) for r in fifteen}
            for hour in h1_times:
                self.assertTrue(all(hour + offset * 900_000 in m15_times for offset in range(4)))
            self.assertEqual(max(h1_times) + 3_600_000, ob_time + 2 * 3_600_000)

    def test_falls_back_to_downloaded_without_network(self):
        ob_time = self.start + 120 * 3_600_000
        with tempfile.TemporaryDirectory() as tmp:
            result = build_trade_snapshot(
                downloaded={"BTC_USDT": self.rows},
                available={},
                symbol="BTC/USDT",
                ob_time_1h_ms=ob_time,
                trade_end_ms=ob_time,
                out_dir=tmp,
                resample_1h_fn=resample_1h,
                run_id="test",
                backtest_commit="abc123",
            )
            self.assertEqual(result["source_memory"], "downloaded_fallback")
            self.assertEqual(result["network_requests_made"], 0)

    def test_rejects_missing_symbol_instead_of_refetching(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KeyError):
                build_trade_snapshot(
                    downloaded={},
                    available={},
                    symbol="BTC/USDT",
                    ob_time_1h_ms=self.start,
                    trade_end_ms=self.start,
                    out_dir=tmp,
                    resample_1h_fn=resample_1h,
                    run_id="test",
                    backtest_commit="abc123",
                )


    def test_same_symbol_trades_do_not_overwrite_prior_snapshot(self):
        ob_time = self.start + 120 * 3_600_000
        with tempfile.TemporaryDirectory() as tmp:
            first = build_trade_snapshot(
                downloaded={"btc_usdt": self.rows},
                available={"btc_usdt": self.rows},
                symbol="BTC/USDT",
                ob_time_1h_ms=ob_time,
                trade_end_ms=ob_time + 2 * 3_600_000,
                out_dir=tmp,
                resample_1h_fn=resample_1h,
                run_id="test",
                backtest_commit="abc123",
                setup_id="setup-A",
            )
            first_path = Path(first["timeframes"]["15m"]["csv_file"])
            first_bytes = first_path.read_bytes()
            second = build_trade_snapshot(
                downloaded={"btc_usdt": self.rows},
                available={"btc_usdt": self.rows},
                symbol="BTC/USDT",
                ob_time_1h_ms=ob_time,
                trade_end_ms=ob_time + 2 * 3_600_000,
                out_dir=tmp,
                resample_1h_fn=resample_1h,
                run_id="test",
                backtest_commit="abc123",
                setup_id="setup-B",
            )
            self.assertNotEqual(first["snapshot_id"], second["snapshot_id"])
            self.assertTrue(first_path.exists())
            self.assertEqual(first_path.read_bytes(), first_bytes)
            manifest_path = Path(first["manifest_file"])
            self.assertTrue(manifest_path.exists())
            import json
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["manifest_file"], str(manifest_path))

if __name__ == "__main__":
    unittest.main()
