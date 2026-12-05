import os
import time
import hmac
import hashlib
import requests
import json

API_KEY = os.environ.get("XT_API_KEY", "").strip()
API_SECRET = os.environ.get("XT_API_SECRET", "").strip()
BASE_URL = "https://fapi.xt.com"

def _get_headers(params=None, body=""):
    timestamp = str(int(time.time() * 1000))
    recv_window = "5000"
    
    # ساخت رشته امضا
    param_str = ""
    if params:
        sorted_keys = sorted(params.keys())
        param_str = "&".join([f"{k}={params[k]}" for k in sorted_keys])
    
    payload = f"{timestamp}#{param_str}#{body}" if body else f"{timestamp}#{param_str}"
    
    signature = ""
    if API_SECRET:
        signature = hmac.new(API_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        
    return {
        "validate-appkey": API_KEY,
        "validate-timestamp": timestamp,
        "validate-recvwindow": recv_window,
        "validate-signature": signature,
        "Content-Type": "application/json"
    }

def set_leverage(symbol: str, leverage: int = 5):
    """Live leverage changes are blocked until exchange-side risk checks are verified."""
    print("[XT SAFETY] Live leverage changes are disabled; no request was sent.")
    return False


def execute_auto_trade(symbol: str, direction: str, entry_price: float, tp1: float, tp2: float, sl: float, margin_usdt: float = 20.0, leverage: int = 5):
    """Fail-closed execution stub.

    The former implementation sent a market order without placing or verifying
    exchange-side protective SL/TP orders and ignored leverage-adjustment failure.
    Live execution is therefore deliberately blocked until a tested order
    lifecycle (fills, partial fills, reduce-only protection, reconciliation,
    idempotency and emergency close) is implemented.
    """
    if direction not in ("LONG", "SHORT") or entry_price <= 0 or sl <= 0:
        return {"status": "REJECTED", "reason": "Invalid direction, entry or stop price."}
    if not API_KEY or not API_SECRET:
        return {"status": "SIMULATED", "reason": "No XT credentials configured; no order was sent."}
    return {
        "status": "DISABLED",
        "reason": "Live execution is blocked: exchange-side protective SL/TP and fill reconciliation are not implemented and verified.",
    }
