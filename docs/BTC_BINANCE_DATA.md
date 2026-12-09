# Binance BTCUSDT USD-M data contract

The collector reads the official Binance public-data archive at data.binance.vision.
USD-M futures klines in the archive are documented as data from /fapi/v1/klines.
Every ZIP is checked against its sibling SHA256 .CHECKSUM file before parsing.
The product and data source are pinned to Binance USD-M BTCUSDT.

- Complete past UTC months use monthly archive packages.
- The current UTC month uses daily archive packages, through yesterday only.
- If a past monthly package is not yet published (HTTP 404), the collector falls
  back to daily packages for that month.
- CSV rows retain open/close timestamps in UTC milliseconds, OHLCV, symbol,
  interval and source.
- Duplicate/out-of-order timestamps, invalid OHLCV, missing checksum, checksum
  mismatch and time gaps are rejected. No other venue fills a gap.

The official Binance public-data repository documents USD-M Futures klines as
data from /fapi/v1/klines and provides sibling .CHECKSUM files for SHA256
verification:
https://github.com/binance/binance-public-data

The archive/replay GitHub Actions workflow is manual-only (`workflow_dispatch`)
to avoid re-downloading a multi-year history on each research commit.

The original REST kline helper remains available for environments where it is
reachable. The research collector uses the archive host because the REST host
returned HTTP 451 from the GitHub-hosted runner. This is an access limitation;
the implementation does not attempt to bypass regional restrictions.

Run:
python collect_btc_market_data.py --days 1095
python btc_direction_replay.py --neutral-atr-multiple 0.5
