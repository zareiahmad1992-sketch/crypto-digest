# BOSWaves Supertrend Extensions — 40-market radar

This is an isolated, read-only port of the supplied BOSWaves Pine Script v6 indicator.
It does not call Telegram, open positions, or submit orders.

## Defaults preserved
- ATR: 14 (Wilder/RMA)
- ATR multiplier: 5.0
- Deviation distance: SMA(high-low, 100) × 2.7
- Four extension levels per confirmed trend flip
- Only closed candles are evaluated
- A target is marked crossed on the first qualifying high/low crossing; crossing candle volume is recorded.

## Universe
The scanner selects up to 40 active XT USDT perpetuals with positive 24-hour price change, ranked by percentage gain. A minimum 24-hour turnover floor of 250,000 USDT is applied to exclude thin markets. This operationalizes “40 high-performing coins”; it is a rolling universe, not a fixed symbol list.

## Timeframe
Default is 15m, matching the timeframe selected in the supplied screenshot. Other supported intervals can be selected explicitly.

## Run
```bash
python supertrend_extensions.py --limit 40 --timeframe 15m
python -m unittest tests.test_supertrend_extensions -v
```

Output: `artifacts/boswaves_supertrend_radar.json`.

## Scope and caveats
This computes the indicator's trend and extension levels, not an independently validated trading system. The Pine source uses chart display objects; this port records their equivalent numeric states. It does not add stop-loss, position sizing, TP partial-close rules, or trade execution because those are not part of the supplied script.
