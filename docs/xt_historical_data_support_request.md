# XT support request — historical funding and mark-price archive

**Request type:** Historical public market-data archive / API coverage clarification

Hello XT Support,

I am conducting a read-only historical research audit using XT USDT-margined futures public market data. The public funding-rate records endpoint currently returns records beginning at 2026-02-20 00:00:00 UTC for the symbols below. The required earlier interval is:

- Start (inclusive): 2025-12-13T00:00:00Z
- End (exclusive): 2026-02-20T00:00:00Z

Please provide the complete **market-wide realized funding-rate history** for each symbol, not account-specific funding-payment records, with these fields:
- symbol
- timestamp (please specify Unix seconds or milliseconds and UTC timezone)
- fundingRate
- collectionInternal (or the documented equivalent interval field)

Symbols: BTC, ETH, SOL, BNB, XRP, ADA, LTC, DOGE, LINK, AVAX, BCH, TRX, DOT, UNI, XLM.

Please also confirm:
1. Whether the archive is complete for every requested symbol and interval.
2. The earliest and latest available timestamp per symbol.
3. Whether any gaps, symbol migrations, or contract changes exist.
4. Whether XT can provide historical **mark-price OHLC** candles at 1-minute resolution for these symbols over the same interval, including the timestamp convention and endpoint/documentation.
5. If historical mark-price candles are unavailable, please confirm the exact historical price basis used by XT for liquidation and stop-trigger evaluation, and whether archived mark-price data can be supplied by support.

Please provide the archive as CSV or JSON and identify the source system/export method. We will preserve the original response and verify its hashes and interval coverage. We will not interpolate or substitute data from another exchange.

Thank you.

---
**Prepared for:** Issue #39 (funding archive) and Issue #42 (mark-price audit)  
**Submission:** Requires the account holder's authenticated XT support session. This document is a draft; it has not been submitted.
