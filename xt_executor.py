#!/usr/bin/env python3
"""Open an XT market page for a human to review and place an order manually.

This helper never fills order forms, clicks Buy/Sell, submits orders, or bypasses
authentication. A successful page load is NOT a successful trade.
"""
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

USER_DATA_DIR = os.path.expanduser(os.getenv("XT_BROWSER_PROFILE", "~/xt_trade_session"))


def open_xt_trade_for_manual_review(symbol: str, side: str, entry: float | None = None,
                                    stop_loss: float | None = None, take_profit: float | None = None):
    normalized = re.sub(r"[^A-Z0-9]", "", str(symbol).upper())
    if normalized.endswith("USDT"):
        normalized = normalized[:-4]
    if not re.fullmatch(r"[A-Z0-9]{2,20}", normalized) or side.upper() not in ("LONG", "SHORT"):
        return {"status": "REJECTED", "reason": "Invalid symbol or direction."}

    pair = normalized.lower() + "_usdt"
    url = f"https://www.xt.com/en/futures/trade/{pair}"
    summary = {"symbol": normalized + "/USDT", "side": side.upper(),
               "entry": entry, "stop_loss": stop_loss, "take_profit": take_profit}

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=USER_DATA_DIR,
            headless=False,
            viewport={"width": 1440, "height": 960},
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(20000)
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            print("XT page opened. Review the market, margin mode, leverage, size and protective orders.")
            print("No order was entered or submitted by this script.")
            print(summary)
            if sys.stdin.isatty():
                input("After reviewing/placing manually in XT, press Enter to close this browser window...")
            return {"status": "OPENED_FOR_MANUAL_REVIEW", "url": url, "order_submitted": False}
        except Exception as exc:
            return {"status": "FAILED_TO_OPEN", "reason": type(exc).__name__, "order_submitted": False}
        finally:
            context.close()


def execute_xt_trade(symbol: str, side: str):
    """Backward-compatible name; this function only opens the manual review page."""
    return open_xt_trade_for_manual_review(symbol, side)


if __name__ == "__main__":
    sym = sys.argv[1] if len(sys.argv) > 1 else "BTC"
    direction = sys.argv[2] if len(sys.argv) > 2 else "LONG"
    result = open_xt_trade_for_manual_review(sym, direction)
    print(result)
