import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

import xt_1m_kline_probe as probe


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class KlineProbeTests(unittest.TestCase):
    def test_timestamp_normalizes_seconds_and_milliseconds(self):
        self.assertEqual(probe.timestamp_ms(1_786_804_200)[0], 1_786_804_200_000)
        self.assertEqual(probe.timestamp_ms(1_786_804_200_000)[0], 1_786_804_200_000)
        with self.assertRaises(ValueError):
            probe.timestamp_ms(1234)

    def test_parse_page_validates_symbol_and_ohlc(self):
        payload = {"returnCode": 0, "result": [{
            "s": "xrp_usdt", "t": 1_786_804_200_000,
            "o": "1", "h": "2", "l": "0.5", "c": "1.5", "a": "10", "v": "12"
        }]}
        rows, unit = probe.parse_page(payload, "xrp_usdt")
        self.assertEqual(unit, "milliseconds")
        self.assertEqual(rows[0]["timestamp_ms"], 1_786_804_200_000)
        with self.assertRaises(ValueError):
            probe.parse_page(payload, "eth_usdt")
        with self.assertRaises(ValueError):
            probe.parse_page({"returnCode": 0, "result": [{"t": 1_786_804_200_000}]}, "xrp_usdt")

    def test_fetch_window_paginates_without_duplicate_rows(self):
        start = 1_786_804_200_000
        bars = [
            {"s": "xrp_usdt", "t": start + i * probe.INTERVAL_MS,
             "o": "1", "h": "2", "l": "0.5", "c": "1.5", "a": "1", "v": "1"}
            for i in range(3)
        ]
        calls = []

        def opener(request, timeout=30):
            params = parse_qs(urlparse(request.full_url).query)
            start_param = int(params["startTime"][0])
            end = int(params["endTime"][0])
            limit = int(params["limit"][0])
            calls.append(end)
            # Model XT's newest-first pages: startTime does not constrain
            # the first page; endTime is the reliable backward cursor.
            page = sorted(
                [x for x in bars if start_param <= x["t"] <= end],
                key=lambda x: x["t"], reverse=True
            )[:limit]
            return FakeResponse({"returnCode": 0, "result": page})

        with patch.object(probe, "PAGE_LIMIT", 2):
            result = probe.fetch_window("xrp_usdt", start, start + 3 * probe.INTERVAL_MS, opener=opener)
        self.assertEqual(len(calls), 2)
        self.assertGreater(calls[1], 0)
        self.assertLess(calls[1], calls[0])
        self.assertEqual([x["timestamp_ms"] for x in result["rows"]],
                         [start, start + probe.INTERVAL_MS, start + 2 * probe.INTERVAL_MS])
        self.assertEqual(result["missing_minute_count"], 0)

    def test_trade_window_includes_full_exit_bar_except_time_exit(self):
        entry = 1_786_804_200_000
        close = entry + 60 * probe.INTERVAL_MS
        start, end = probe.trade_window({
            "setup_id": "xrp_usdt:1", "entry_ms": entry,
            "close_ms": close, "exit_reason": "SL"
        })
        self.assertEqual(start, entry)
        self.assertEqual(end, close + 15 * probe.INTERVAL_MS)
        start, end = probe.trade_window({
            "setup_id": "xrp_usdt:1", "entry_ms": entry,
            "close_ms": close, "exit_reason": "TIME_EXIT"
        })
        self.assertEqual(start, entry)
        self.assertEqual(end, close)

    def test_extract_oos_trades_selects_only_a_next_open_1x(self):
        report = {"split": {"holdout_accessed": False}, "oos_trade_forensics_1x": [
            {"symbol": "xrp_usdt", "side": "LONG", "entry_ms": 1000}
        ]}
        csv_text = (
            "symbol,side,entry_ms,close_ms,exit_reason,entry_model,cost_scenario,setup_id\n"
            "xrp_usdt,LONG,1000,70000,TIME_EXIT,A_next_open,1.0x,xrp_usdt:1000\n"
            "xrp_usdt,LONG,1000,70000,TIME_EXIT,C_OB_limit,1.0x,xrp_usdt:1000\n"
            "xrp_usdt,LONG,1000,70000,TIME_EXIT,A_next_open,1.5x,xrp_usdt:1000\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "source.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("htf1h_smc15m_research.json", json.dumps(report))
                archive.writestr("htf1h_smc15m_trades.csv", csv_text)
            trades = probe.extract_oos_trades(archive_path)
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["setup_id"], "xrp_usdt:1000")
        self.assertEqual(trades[0]["exit_reason"], "TIME_EXIT")

    def test_extract_rejects_holdout_access(self):
        report = {"split": {"holdout_accessed": True}, "oos_trade_forensics_1x": []}
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "source.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("htf1h_smc15m_research.json", json.dumps(report))
                archive.writestr("htf1h_smc15m_trades.csv", "symbol,side,entry_ms,close_ms\n")
            with self.assertRaises(ValueError):
                probe.extract_oos_trades(archive_path)


if __name__ == "__main__":
    unittest.main()
