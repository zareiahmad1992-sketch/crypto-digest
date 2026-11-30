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
    """تنظیم لوریج معامله در فیوچرز XT"""
    if not API_KEY or not API_SECRET:
        return False
    base = symbol.upper().replace("USDT", "").lower()
    sym_pair = f"{base}_usdt"
    url = f"{BASE_URL}/future/user/v1/position/adjust-leverage"
    body = json.dumps({"symbol": sym_pair, "leverage": leverage, "positionType": "CROSSED"})
    try:
        r = requests.post(url, data=body, headers=_get_headers(body=body), timeout=7)
        return r.status_code == 200 and r.json().get("returnCode") == 0
    except Exception as e:
        print(f"[XT TRADER LEVERAGE ERROR] {e}")
        return False

def execute_auto_trade(symbol: str, direction: str, entry_price: float, tp1: float, tp2: float, sl: float, margin_usdt: float = 20.0, leverage: int = 5):
    """
    اجرای سفارش خرید/فروش زنده روی XT Futures
    اگر API_KEY ست نشده باشد، فقط در حالت لاگ/شبیه‌سازی امن کار می‌کند.
    """
    base = symbol.upper().replace("USDT", "").lower()
    sym_pair = f"{base}_usdt"
    
    if not API_KEY or not API_SECRET:
        print(f"[XT AUTO-TRADER] [SIMULATION MODE] Signal: {direction} #{symbol}USDT @ {entry_price:,.4f} | TP1: {tp1:,.4f} | SL: {sl:,.4f}")
        return {"status": "SIMULATED", "order_id": f"sim_{int(time.time())}"}
    
    try:
        # ۱. تنظیم اهرم
        set_leverage(symbol, leverage)
        
        # ۲. محاسبه حجم (تعداد واحد)
        quantity = (margin_usdt * leverage) / entry_price
        
        # ۳. ارسال سفارش مارکت
        order_side = "BUY" if direction == "LONG" else "SELL"
        order_url = f"{BASE_URL}/future/trade/v1/order/create"
        
        payload = {
            "symbol": sym_pair,
            "orderSide": order_side,
            "orderType": "MARKET",
            "origQty": round(quantity, 4),
            "positionSide": "LONG" if direction == "LONG" else "SHORT"
        }
        
        body_str = json.dumps(payload)
        res = requests.post(order_url, data=body_str, headers=_get_headers(body=body_str), timeout=10)
        data = res.json()
        
        if data.get("returnCode") == 0:
            order_id = data.get("result", {}).get("orderId")
            print(f"[XT AUTO-TRADER] [SUCCESS] Placed {direction} on #{symbol} | OrderID: {order_id}")
            return {"status": "FILLED", "order_id": order_id}
        else:
            print(f"[XT AUTO-TRADER ERROR] Order failed: {data.get('msg')}")
            return {"status": "FAILED", "reason": data.get("msg")}
    except Exception as e:
        print(f"[XT AUTO-TRADER EXCEPTION] {e}")
        return {"status": "ERROR", "reason": str(e)}
