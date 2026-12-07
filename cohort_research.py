#!/usr/bin/env python3
"""Fixed-universe XT cohort validation. Research only; no live orders."""
import argparse, json, sys
from pathlib import Path
import futures_alerts as fa
import backtest_xt, staged_signal_research, strategy_experiments, tradingview_idea_research

COHORT = ["btc_usdt","eth_usdt","sol_usdt","bnb_usdt","xrp_usdt","doge_usdt",
          "ada_usdt","avax_usdt","link_usdt","sui_usdt","stx_usdt","1000pepe_usdt"]
CORE, WATCHLIST = COHORT[:10], COHORT[10:]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--lane", choices=("walk-forward","regime-entry","exits-costs","tradingview"), required=True)
    p.add_argument("--days", type=int, default=180)
    a=p.parse_args()
    fa.get_liquid_symbols=lambda limit=None: list(COHORT)
    out_dir=Path("reports/cohort_validation"); out_dir.mkdir(parents=True, exist_ok=True)
    stem=a.lane.replace("-","_"); out=out_dir/(stem+".json"); csv_path=out_dir/(stem+".csv")
    if a.lane=="walk-forward":
        sys.argv=["backtest_xt.py","--days",str(a.days),"--symbols",str(len(COHORT)),
                  "--train-days","45","--test-days","15","--out",str(out),"--csv",str(csv_path)]
        backtest_xt.main()
    elif a.lane=="regime-entry":
        staged_signal_research.run(a.days,len(COHORT),str(out),str(csv_path))
    elif a.lane=="exits-costs":
        strategy_experiments.run(a.days,len(COHORT),str(out),str(csv_path))
    else:
        tradingview_idea_research.run(a.days,len(COHORT),str(out),str(csv_path))
    report=json.loads(out.read_text(encoding="utf-8"))
    report["cohort_validation"]={
      "cohort_id":"xt-core10-plus-watchlist2-v1","symbols_frozen_before_run":COHORT,
      "core_liquidity_group":CORE,"exploratory_watchlist_group":WATCHLIST,
      "selection_policy":"10 liquid core contracts + STX/1000PEPE watchlist; no post-result substitutions",
      "period_days":a.days,
      "warning":"Fixed-cohort diagnostic on overlapping historical data, not an untouched final holdout. Freeze strategy after this run and use future data for prospective holdout."
    }
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"lane":a.lane,"report":str(out),"cohort":COHORT},ensure_ascii=False))
if __name__=="__main__": main()
