import random

from squeeze_bb_multiplier_comparison import squeeze_components
from tradingview_indicator_timeframe_backtest import squeeze_signals


def make_rows(n=700, seed=91):
    rng = random.Random(seed)
    rows = []
    price = 100.0
    for i in range(n):
        drift = 0.035 if (i // 85) % 2 == 0 else -0.028
        price = max(5.0, price + drift + rng.gauss(0, 0.62))
        spread = 0.25 + rng.random() * 0.9
        rows.append({
            "time": i * 3_600_000,
            "open": price - rng.uniform(-0.2, 0.2),
            "high": price + spread,
            "low": price - spread,
            "close": price,
            "volume": 1000 + rng.random() * 500,
        })
    return rows


def test_original_multiplier_matches_previous_backtest_signal_output():
    rows = make_rows()
    _, _, signals = squeeze_components(rows, 1.5)
    assert signals == squeeze_signals(rows)


def test_corrected_multiplier_is_valid_and_returns_closed_bar_indices():
    rows = make_rows()
    squeeze_state, momentum, signals = squeeze_components(rows, 2.0)
    assert len(squeeze_state) == len(rows)
    assert len(momentum) == len(rows)
    assert all(1 <= i < len(rows) - 1 for i in signals)
    assert all(side in {"LONG", "SHORT"} for side in signals.values())


def test_bb_two_is_never_more_tightly_squeezed_than_bb_one_point_five():
    rows = make_rows()
    original_state, _, _ = squeeze_components(rows, 1.5)
    corrected_state, _, _ = squeeze_components(rows, 2.0)
    assert all(not corrected_state[i] or original_state[i] for i in range(len(rows)))



def test_comparison_delta_uses_win_rate_pct_metric_key():
    from squeeze_bb_multiplier_comparison import comparison_delta

    original = {"oos": {"n": 10, "expectancy_r": -0.1, "profit_factor": 0.8, "win_rate_pct": 51.0}}
    corrected = {"oos": {"n": 12, "expectancy_r": 0.05, "profit_factor": 1.1, "win_rate_pct": 55.0}}
    assert comparison_delta(original, corrected) == {
        "oos_trades": 2,
        "oos_expectancy_r": 0.15000000000000002,
        "oos_profit_factor": 0.30000000000000004,
        "oos_win_rate_pct": 4.0,
    }
