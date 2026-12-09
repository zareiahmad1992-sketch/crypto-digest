import unittest
from btc_three_stage import analyze_btc, _atr, _ema, _dmi_adx


def bars(direction=1, n=100, start=30000, step=25):
    out = []
    for i in range(n):
        c = start + direction * step * i
        out.append({"time": i, "open": c-step/2, "high": c+step/2+5,
                    "low": c-step/2-5, "close": c, "volume": 100+i})
    return out


class BTCEngineTests(unittest.TestCase):
    def test_ema_and_atr(self):
        b = bars()
        self.assertGreater(_ema([x["close"] for x in b], 20), 0)
        self.assertGreater(_atr(b), 0)

    def test_dmi_is_computed(self):
        self.assertIsNotNone(_dmi_adx(bars()))

    def test_insufficient_history_is_rejected(self):
        with self.assertRaises(ValueError):
            analyze_btc(bars(n=30), bars(), bars())

    def test_btc_only_result_and_missing_dvol_is_explicit(self):
        result = analyze_btc(bars(), bars(), bars(), entry=32475, side="LONG")
        self.assertEqual(result["symbol"], "BTCUSDT")
        self.assertIn(result["trend"], ("BULLISH", "BEARISH", "NEUTRAL"))
        self.assertTrue(result["movement"]["dvol_source_required"])

    def test_dvol_expected_move_is_positive(self):
        result = analyze_btc(bars(), bars(), bars(), dvol=55)
        self.assertGreater(result["movement"]["dvol_4h_expected_move"], 0)

    def test_invalid_dvol_is_rejected(self):
        with self.assertRaises(ValueError):
            analyze_btc(bars(), bars(), bars(), dvol=0)


if __name__ == "__main__":
    unittest.main()
