# 4H Structure + 15m Ichimoku / Fibonacci — Fixed Cohort Run #1

Date: 2026-12-07  
Workflow: [47853340356](https://github.com/zareiahmad1992-sketch/crypto-digest/actions/runs/47853340356)  
Artifact: `16074048128`

## Frozen universe
BTC, ETH, BNB, SOL, XRP, ADA, DOGE, AVAX, LINK, LTC, BCH, TRX, SUI, NEAR, APT (XT USDT-M). All 15 downloaded. XT fee metadata matched 15/15 and historical funding coverage was complete for 15/15.

## Mechanical rules
- 4H regime: only fully closed 4H candles; price vs Ichimoku cloud, Tenkan/Kijun, EMA20/50, and confirmed higher-high/higher-low or lower-high/lower-low pivots.
- 4H structure: latest aligned mechanical order-block proxy (last opposite candle before displacement), plus latest confirmed swing support/resistance. SL is beyond the more conservative structural edge.
- 15m confirmation: closed candle outside its Ichimoku cloud, Tenkan/Kijun aligned, directional candle, and close beyond prior candle high/low. Entry at next 15m open.
- TP: 4H impulse Fibonacci extensions 1.000 / 1.272 / 1.618; 50/25/25 scale-out, break-even after TP1.
- Conservative stop-first intrabar simulation; max hold 48h. Research only.

## Results
| Metric | All | Train | OOS | OOS portfolio/correlation capped |
|---|---:|---:|---:|---:|
| Non-overlapping trades | 80 | 37 | 43 | 18 |
| Expectancy | +0.1607R | -0.0722R | +0.3611R | +0.2351R |
| Profit factor | 1.4599 | 0.8007 | 2.0663 | 1.7236 |
| Win rate | 58.75% | 56.76% | 60.47% | 61.11% |
| Max drawdown | 9.8472R | 5.7150R | 9.8472R | 3.2292R |

OOS cost stress: 1.0x +0.3611R / PF 2.0663; 1.5x +0.3292R / PF 1.9322; 2.0x +0.2972R / PF 1.8086.

## Interpretation and decision
- Preliminary OOS result is positive and resilient to modeled cost multipliers.
- Training is negative (-0.0722R / PF 0.8007); this is not stable evidence across the full sample.
- OOS is directionally concentrated: 39 SHORT trades (mean +0.4389R) and only 4 LONG trades (mean -0.3971R). Do not infer a general long/short edge or disable a side from this retrospective split.
- After portfolio/correlation caps only 18 OOS trades remain, below the 30-trade minimum; even the uncapped OOS sample of 43 is below the preferred 100.
- Current-list survivorship bias remains; actual historical spread/depth and fill-level slippage are unavailable. OB is a mechanical proxy, not proof of institutional resting orders.
- The period is retrospective and not an untouched holdout.

**Decision:** promising research candidate only. Do not promote to live, do not tune symbol/side filters from this sample, and do not launch Holdout/Demo. Next steps: finish paired entry timing and MAE/MFE attribution; then extend prospective paper observation or collect a new untouched forward window after freezing all rules.
