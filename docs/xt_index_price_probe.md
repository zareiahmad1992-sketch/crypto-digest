# XT Index Price vs traded-price diagnostic

This read-only probe uses XT's published historical Index Price endpoint:
`/future/market/v1/public/q/index-price/list`, with `symbol`,
`startTime`, `endTime`, and `limit` (maximum 500). The documented
`IndexPriceDTO` fields are `p` (price), `s` (symbol), and `t`
(timestamp).

It aligns actual XT Index Price samples with the immutable XT public 1m
traded-price Kline windows. A basis observation is emitted only when an actual
Index Price sample exists within 30 seconds of a traded 1m close. There is no
interpolation, extrapolation, alternate-exchange substitution, or Mark Price
reconstruction. Raw responses and SHA-256 hashes are retained; capped query
windows and request errors are explicit.

**Interpretation:** Index Price vs traded-price basis is a useful diagnostic
for the 1m equity sensitivity, but it is not XT Mark Price and cannot certify
liquidation or Mark Price equity. Holdout remains untouched; live trading OFF.
