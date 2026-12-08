# Run #60 candle snapshot boundary audit

## Scope
This audit independently inspected the downloaded artifact for workflow Run #60 (48153261291), commit d873b16c3a6fe213225af5d3ad317bcc4d05b33e.

## Findings
- Four unique setup snapshots were included: three XRP and one LINK.
- All eight CSV hashes matched their manifests.
- All saved rows were ordered, unique, and gap-free at their own timeframe; all manifest missing-count values were zero.
- However, two snapshots contained a final 1H candle whose four 15m constituents were not all present in the saved 15m CSV. The 1H export ended at the hour containing trade_end_ms, while the 15m export ended at the 15m bar containing trade_end_ms. For an intrabar exit, that 1H candle was not yet closed and depended on a later 15m candle absent from the snapshot.
- The backtest calculation itself is not changed by this artifact-export defect; it affects exact replayability of the exported snapshot only.

## Correction
The snapshot exporter now includes only 1H candles whose close timestamp is at or before trade_end_ms:

    end_1h_ms = floor(trade_end_ms / 1h) * 1h - 1h

The 15m snapshot still includes the exit candle. This prevents a future/incomplete 1H candle from being represented as part of the trade snapshot. A regression test verifies that every saved 1H candle has all four 15m constituent bars.

## Limitation
The already completed Run #60 artifact cannot be retroactively rewritten from the original in-memory arrays. The correction applies to subsequent runs, including the controlled ablation matrix. Do not describe the two affected Run #60 snapshots as fully replayable at the 1H boundary.
