"""Conservative extraction of structured trade ideas from public analyst posts.

Extracted ideas are research records only, never executable trading instructions.
Low-confidence or incomplete posts are retained as unstructured commentary.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone

DATA_DIR = "data"
SIGNALS_FILE = os.path.join(DATA_DIR, "analyst_signals.json")

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
SYMBOLS = {
    "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX", "SUI", "LINK",
    "DOT", "LTC", "BCH", "TRX", "TON", "NEAR", "APT", "ARB", "OP", "INJ",
    "TIA", "FET", "TAO", "RENDER", "UNI", "AAVE", "PEPE", "WIF", "ONDO",
}
NUMBER = r"([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?|[0-9]+\.[0-9]+)"


def _number(value):
    if value is None:
        return None
    try:
        return float(value.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def _extract_price(text: str, labels: str):
    match = re.search(rf"(?:{labels})\s*[:：=@-]?\s*{NUMBER}", text, re.I)
    return _number(match.group(1)) if match else None


def extract_trade_idea(text: str) -> dict:
    normalized = str(text or "").translate(DIGITS)
    upper = normalized.upper()
    symbol = None
    for candidate in sorted(SYMBOLS, key=len, reverse=True):
        if re.search(rf"(?<![A-Z0-9])(?:\$|#)?{re.escape(candidate)}(?:USDT|/USDT)?(?![A-Z0-9])", upper):
            symbol = candidate
            break

    long_terms = r"\bLONG\b|\bBUY\b|لانگ|خرید|صعودی"
    short_terms = r"\bSHORT\b|\bSELL\b|شورت|فروش|نزولی"
    has_long = bool(re.search(long_terms, normalized, re.I))
    has_short = bool(re.search(short_terms, normalized, re.I))
    side = "LONG" if has_long and not has_short else "SHORT" if has_short and not has_long else None

    entry = _extract_price(normalized, r"(?:ENTRY|ENTRIES|ورود|نقطه\s*ورود)")
    stop = _extract_price(normalized, r"(?:SL|STOP\s*LOSS|STOPLOSS|حد\s*ضرر|استاپ)")
    targets = []
    for label in (r"TP\s*1|TP1|هدف\s*اول|هدف\s*۱", r"TP\s*2|TP2|هدف\s*دوم|هدف\s*۲", r"TP\s*3|TP3|هدف\s*سوم|هدف\s*۳"):
        targets.append(_extract_price(normalized, label))
    timeframe_match = re.search(r"\b(1m|3m|5m|15m|30m|1h|2h|4h|1d|1w)\b", normalized, re.I)

    fields = sum(x is not None for x in (symbol, side, entry, stop)) + sum(x is not None for x in targets)
    confidence = min(100, 15 * int(symbol is not None) + 15 * int(side is not None)
                     + 20 * int(entry is not None) + 20 * int(stop is not None)
                     + 8 * sum(x is not None for x in targets) + 6 * int(timeframe_match is not None))
    candidate = bool(symbol and side and (entry is not None or stop is not None))
    return {
        "symbol": symbol,
        "side": side,
        "entry": entry,
        "stop_loss": stop,
        "take_profits": [x for x in targets if x is not None],
        "timeframe": timeframe_match.group(1).lower() if timeframe_match else None,
        "confidence": confidence,
        "candidate": candidate,
        "field_count": fields,
        "requires_human_review": True,
    }


def record_analyst_post(channel: str, post_id: str, url: str, text: str) -> dict:
    os.makedirs(DATA_DIR, exist_ok=True)
    key = hashlib.sha256(f"{channel}:{post_id}".encode("utf-8")).hexdigest()
    records = []
    if os.path.exists(SIGNALS_FILE):
        try:
            with open(SIGNALS_FILE, "r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, list):
                records = loaded
        except (OSError, ValueError):
            records = []
    existing = {row.get("key") for row in records if isinstance(row, dict)}
    if key not in existing:
        idea = extract_trade_idea(text)
        records.append({
            "key": key,
            "channel": channel,
            "post_id": str(post_id),
            "url": url,
            "published_text": str(text)[:8000],
            "extracted": idea,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        })
        records = records[-3000:]
        temp = SIGNALS_FILE + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(records, handle, ensure_ascii=False, indent=2)
        os.replace(temp, SIGNALS_FILE)
    return extract_trade_idea(text)
