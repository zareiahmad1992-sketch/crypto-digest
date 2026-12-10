#!/usr/bin/env python3
"""
Crypto Futures Engine v4 (XT.com, Multi-Timeframe)
"""
import os
import json
import time
import math
import html
import threading
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from simple_mtf_strategy import aligned_direction, opposing_order_block, order_block_target

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "-1004304924585").strip()

MAX_MANUAL_FILL_DRIFT_R = 0.25

DATA_DIR = os.getenv("FUTURES_DATA_DIR", "data")
POSITIONS_FILE = os.path.join(DATA_DIR, "futures_positions.json")
LEGACY_POS_FILE = os.path.join(DATA_DIR, "active_positions.json")
PULSE_FILE = os.path.join(DATA_DIR, "futures_last_pulse.txt")
NEWS_CACHE_FILE = os.path.join(DATA_DIR, "news_calendar_cache.json")
HISTORY_FILE = os.path.join(DATA_DIR, "trade_history.json")
SIGNAL_ARCHIVE_FILE = os.path.join(DATA_DIR, "signal_archive.jsonl")
STATE_FILE = os.path.join(DATA_DIR, "futures_state.json")
CANDLE_CACHE_FILE = os.path.join(DATA_DIR, "candle_cache.json")

CAPITAL_USD = float(os.getenv("ACCOUNT_EQUITY_USD", os.getenv("CAPITAL_USD", "0")))
RISK_PERCENT = 0.01
DEFAULT_RISK_USD = CAPITAL_USD * RISK_PERCENT
TARGET_LEVERAGE = int(os.getenv("TARGET_LEVERAGE", "10"))
MAX_LEVERAGE = max(1, min(20, TARGET_LEVERAGE))
MARGIN_MODE = "CROSS"
MAX_MARGIN_UTILIZATION = max(0.05, min(0.50, float(os.getenv("MAX_MARGIN_UTILIZATION", "0.50"))))
SLIPPAGE_RESERVE = float(os.getenv("SLIPPAGE_RESERVE", "0.0005"))
FUNDING_RESERVE = float(os.getenv("FUNDING_RESERVE", "0.0005"))
TRADING_MODE = os.getenv("TRADING_MODE", "manual").strip().lower()
if TRADING_MODE not in {"manual", "semi_auto", "auto"}:
    TRADING_MODE = "manual"
AUTO_EXECUTION_ENABLED = False
MAKER_FEE = 0.0002
TAKER_FEE = 0.0006
ROUNDTRIP_FEE = 2.0 * TAKER_FEE  # conservative market-entry + market-exit assumption

RSI_LONG = (50.0, 72.0)
RSI_SHORT = (28.0, 50.0)
VOL_MULT = 1.2
MIN_CORE_CONFIRMATIONS = 4
MIN_CONFLUENCE_SCORE = 75
AVAILABLE_CONFIRMATION_RATIO = 0.75
SYMBOL_MIN_SAMPLE = 30
FOCUS_SYMBOL_COUNT = 6
FOCUS_LOOKBACK_DAYS = 90
MAX_EXT_ATR = 1.5
CLOSE_LOC_MIN = 0.6
STOP_ATR_MULT = 1.5
MAX_STOP_ATR = 3.0
MAX_CHASE_ATR = 0.5
MIN_TREND_SPREAD = 0.001
MAX_SIGNAL_AGE_MS = 12 * 60 * 1000

MAX_OPEN_POSITIONS = 8  # Total tracked open positions, including positions after TP1
MAX_NEW_PER_RUN = 1  # Select only the strongest fresh candidate per scan
MAX_FULL_RISK_POSITIONS = 2  # Keep simultaneous full-risk exposure capped
DAILY_LOSS_LIMIT_R = -3.0
COOLDOWN_AFTER_SL_MIN = 180
COOLDOWN_AFTER_OTHER_MIN = 60
MAX_HOLD_HOURS = 48

TP_R = (1.2, 2.5, 4.0)
TP_FRAC = (0.5, 0.25, 0.25)
BE_OFFSET = 0.0015

PULSE_INTERVAL_SEC = 300  # Send an operational heartbeat on each 5-minute scan cycle.
API_RATE_PER_SEC = max(8.0, min(40.0, float(os.getenv("API_RATE_PER_SEC", "40"))))
WORKERS = 12

# Preferred universe: established, broadly traded USDT perpetuals. These are
# prioritized over speculative/new listings; remaining slots are filled by turnover.
CORE_SYMBOLS = [
    "btc_usdt", "eth_usdt", "bnb_usdt", "xrp_usdt", "sol_usdt",
    "ada_usdt", "doge_usdt", "trx_usdt", "ton_usdt", "link_usdt",
    "avax_usdt", "ltc_usdt", "bch_usdt", "dot_usdt", "uni_usdt",
    "aave_usdt", "etc_usdt", "xlm_usdt", "hbar_usdt", "atom_usdt",
    "near_usdt", "apt_usdt", "arb_usdt", "op_usdt", "inj_usdt",
    "sui_usdt", "fil_usdt", "icp_usdt", "render_usdt", "stx_usdt",
]
# Static fallback mirrors the curated core universe when XT metadata is unavailable.
FALLBACK_SYMBOLS = list(CORE_SYMBOLS)
SYMBOLS = FALLBACK_SYMBOLS
# Hard cap at 30: environment configuration may lower the universe, never expand it.
MAX_SCAN_SYMBOLS = max(1, min(30, int(os.getenv("MAX_SCAN_SYMBOLS", "30"))))
MIN_24H_TURNOVER_USDT = max(0.0, float(os.getenv("MIN_24H_TURNOVER_USDT", "250000")))
CORRELATION_THRESHOLD = max(0.5, min(0.99, float(os.getenv("CORRELATION_THRESHOLD", "0.82"))))
CORRELATION_MIN_POINTS = 32
CORRELATION_LOOKBACK = 96

XT_API_BASE = "https://fapi.xt.com"
FF_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000, "4h": 14_400_000}

REASONS_FA = {
    "no_data": "داده‌ی ناکافی / نماد بدون داده",
    "stale": "کندل تریگر قدیمی",
    "trend_mismatch": "روند ۴ساعته و ۱ساعته هم‌جهت نیست",
    "no_order_block": "اوردر بلاک معتبر ۳۰دقیقه پیدا نشد",
    "ob_target_invalid": "هدف اوردر بلاک ۳۰دقیقه برای معامله معتبر نیست",
    "no_pattern": "الگوی ورود تایید نشد",
    "rsi": "RSI خارج از بازه",
    "volume": "حجم ضعیف",
    "extended": "قیمت از EMA20 دور است",
    "weak_close": "بسته‌شدن کندل ضعیف",
    "chase": "قیمت از نقطه تریگر فرار کرده",
    "stop_wide": "حد ضرر بیش‌ازحد دور",
    "cooldown": "در کولداون",
    "dup": "سیگنال تکراری",
    "bad_sizing": "سایزینگ نامعتبر",
    "confirmations": "تعداد تأییدیه‌های مستقل کافی نیست",
    "equity_unconfigured": "موجودی حساب در تنظیمات مشخص نشده",
}

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (XT-Futures-Engine/4.0; Linux x86_64)"})
SESSION.mount("https://", requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16))

def now_ms() -> int:
    return int(time.time() * 1000)

def tehran_now() -> datetime:
    return datetime.fromtimestamp(now_ms() / 1000, timezone(timedelta(hours=3, minutes=30)))

def tehran_str(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone(timedelta(hours=3, minutes=30))).strftime("%Y-%m-%d %H:%M")

def tehran_day_start_ms() -> int:
    t = tehran_now().replace(hour=0, minute=0, second=0, microsecond=0)
    return int(t.timestamp() * 1000)

def display_confirmation_threshold(daily_limit_breached: bool = False, available: int = 9) -> int:
    """Require at least four core checks and 75% of checks that have valid data."""
    return max(MIN_CORE_CONFIRMATIONS, math.ceil(max(0, available) * AVAILABLE_CONFIRMATION_RATIO))

def confirmation_quality(flags: list) -> tuple:
    """Return passed, available and required counts; None means unavailable, not failed."""
    available = sum(flag is not None for flag in flags)
    passed = sum(flag is True for flag in flags)
    required = display_confirmation_threshold(available=available)
    return passed, available, required

def signal_grade(features: dict) -> str:
    """Evidence-aware signal badge; failed hard/soft entry gates are grade C."""
    if features.get("gate_reasons"):
        return "C"
    passed = int(features.get("confirmation_count", 0))
    available = int(features.get("available_confirmation_count", 0))
    score = int(features.get("confluence_score", 0))
    ratio = passed / available if available else 0.0
    if score >= 85 and ratio >= 0.85:
        return "A+"
    if score >= MIN_CONFLUENCE_SCORE and ratio >= AVAILABLE_CONFIRMATION_RATIO:
        return "A"
    if score >= 65 and ratio >= 0.65:
        return "B"
    return "C"

def is_high_quality_signal(features: dict) -> bool:
    """Only A/A+ setups pass; rejected soft gates and missing core checks are never hidden."""
    return not features.get("gate_reasons") and signal_grade(features) in {"A+", "A"}

def get_liquid_symbols(limit: int = None) -> list:
    """Discover active XT USDT perpetuals; degrade gracefully when one public feed is unavailable."""
    limit = limit or MAX_SCAN_SYMBOLS
    configs = http_get_json(f"{XT_API_BASE}/future/market/v3/public/symbol/list", retries=1)
    config_rows = configs.get("result", []) if isinstance(configs, dict) and configs.get("returnCode") == 0 else []
    config_rows = config_rows if isinstance(config_rows, list) else []
    config_source = "v3"
    # XT's documented public symbol-list endpoint is v1. Some edge/API
    # deployments return an empty v3 payload while the v1 endpoint is healthy.
    if not config_rows:
        legacy_configs = http_get_json(f"{XT_API_BASE}/future/market/v1/public/symbol/list", retries=1)
        legacy_rows = legacy_configs.get("result", []) if isinstance(legacy_configs, dict) and legacy_configs.get("returnCode") == 0 else []
        if isinstance(legacy_rows, list) and legacy_rows:
            config_rows = legacy_rows
            config_source = "v1-fallback"
            print(f"[UNIVERSE-RECOVERY] loaded {len(config_rows)} symbol configs from documented v1 endpoint")
    tickers = http_get_json(f"{XT_API_BASE}/future/market/v1/public/q/tickers", retries=1)
    ticker_rows = tickers.get("result", []) if isinstance(tickers, dict) and tickers.get("returnCode") == 0 else []
    ticker_rows = ticker_rows if isinstance(ticker_rows, list) else []

    by_symbol = {}
    for row in config_rows:
        if isinstance(row, dict):
            key = str(row.get("symbol") or row.get("pair") or "").lower()
            if key:
                by_symbol[key] = row

    def eligible(symbol: str, cfg: dict) -> bool:
        if not symbol.endswith("_usdt") or not cfg:
            return False
        contract_type = str(cfg.get("contractType") or "").strip().lower()
        quote = str(cfg.get("quoteCoin") or "usdt").strip().lower()
        if contract_type and contract_type not in {"perpetual", "perpetual_contract"}:
            return False
        if quote and quote != "usdt":
            return False
        if cfg.get("tradeSwitch") is False:
            return False
        return True

    # Only scan the explicit 30-market allowlist. Turnover ranks these approved
    # markets; it must never introduce an unrelated, newly listed or tokenized asset.
    curated_symbols = set(CORE_SYMBOLS)
    ranked = []
    rejected_low_turnover = 0
    for row in ticker_rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("s") or row.get("symbol") or "").lower()
        cfg = by_symbol.get(symbol, {})
        if symbol not in curated_symbols or not eligible(symbol, cfg):
            continue
        try:
            turnover = float(row.get("v") or 0.0)
        except (TypeError, ValueError):
            continue
        if turnover < MIN_24H_TURNOVER_USDT:
            rejected_low_turnover += 1
            continue
        ranked.append((turnover, symbol))

    # If the turnover unit/field changes or the threshold is too restrictive,
    # retain valid active perpetuals rather than silently falling back to 55 names.
    if not ranked and ticker_rows:
        for row in ticker_rows:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("s") or row.get("symbol") or "").lower()
            if symbol in curated_symbols and eligible(symbol, by_symbol.get(symbol, {})):
                try:
                    turnover = float(row.get("v") or 0.0)
                except (TypeError, ValueError):
                    turnover = 0.0
                ranked.append((turnover, symbol))
        if ranked:
            print(f"[UNIVERSE-WARN] turnover threshold excluded all candidates; using {len(ranked)} valid USDT tickers")

    if ranked:
        ranked.sort(reverse=True)
        ranked_symbols = [symbol for _, symbol in ranked]
        ranked_set = set(ranked_symbols)
        selected = [symbol for symbol in CORE_SYMBOLS if symbol in ranked_set][:limit]
        print(
            f"[*] Dynamic XT universe: {len(selected)} USDT-M perpetuals "
            f"(config={len(config_rows)} source={config_source} tickers={len(ticker_rows)} low_turnover={rejected_low_turnover})"
        )
        return selected

    # The configuration endpoint itself is enough to build a valid USDT-M list
    # if the all-tickers endpoint is temporarily unavailable.
    config_symbols = [
        symbol for symbol, cfg in by_symbol.items()
        if symbol in curated_symbols and eligible(symbol, cfg)
    ]
    if config_symbols:
        valid_core = [symbol for symbol in CORE_SYMBOLS if symbol in set(config_symbols)]
        ordered = list(dict.fromkeys(valid_core + sorted(config_symbols)))
        selected = ordered[:limit]
        print(
            f"[UNIVERSE-DEGRADED] ticker feed unavailable/empty; "
            f"using {len(selected)} configured USDT-M perpetuals"
        )
        return selected

    fallback = list(FALLBACK_SYMBOLS[:limit])
    print(
        f"[UNIVERSE-FALLBACK] XT metadata unavailable "
        f"(config_rows={len(config_rows)} ticker_rows={len(ticker_rows)}); "
        f"using {len(fallback)} static symbols"
    )
    return fallback

def _pearson(x: list, y: list) -> float:
    if len(x) != len(y) or len(x) < CORRELATION_MIN_POINTS:
        return 0.0
    mx, my = sum(x) / len(x), sum(y) / len(y)
    dx, dy = [v - mx for v in x], [v - my for v in y]
    denom = math.sqrt(sum(v * v for v in dx) * sum(v * v for v in dy))
    return sum(a * b for a, b in zip(dx, dy)) / denom if denom else 0.0

def directional_return_correlation(a: list, b: list, side_a: str, side_b: str) -> float:
    """Correlation of signed returns on identical candle timestamps."""
    ma = {int(k["time"]): float(k["close"]) for k in a if float(k.get("close", 0)) > 0}
    mb = {int(k["time"]): float(k["close"]) for k in b if float(k.get("close", 0)) > 0}
    common = sorted(set(ma) & set(mb))
    if len(common) < CORRELATION_MIN_POINTS + 1:
        return 0.0
    ra = [ma[t2] / ma[t1] - 1.0 for t1, t2 in zip(common, common[1:])]
    rb = [mb[t2] / mb[t1] - 1.0 for t1, t2 in zip(common, common[1:])]
    corr = _pearson(ra[-CORRELATION_LOOKBACK:], rb[-CORRELATION_LOOKBACK:])
    sa = 1 if side_a == "LONG" else -1
    sb = 1 if side_b == "LONG" else -1
    return corr * sa * sb

def correlated_with_open_positions(setup: dict, positions: dict, series: dict) -> tuple:
    """Block an entry that adds a highly correlated same-direction risk cluster."""
    candidate = series.get(setup["symbol"], [])
    if not candidate:
        return False, None
    for symbol, pos in positions.items():
        other = series.get(symbol, [])
        if not other:
            continue
        corr = directional_return_correlation(candidate, other, setup["side"], pos.get("side", "LONG"))
        if corr >= CORRELATION_THRESHOLD:
            return True, (symbol, round(corr, 3))
    return False, None

def select_focus_symbols(history: list = None, now: int = None) -> list:
    """Use a stable 12-symbol core until enough per-symbol evidence supports a narrower six."""
    now = now or now_ms()
    rows = load_history() if history is None else history
    cutoff = now - FOCUS_LOOKBACK_DAYS * 86_400_000
    by_symbol = {}
    for trade in rows:
        if not isinstance(trade, dict) or "r_net" not in trade:
            continue
        # Do not mix migrated/legacy-engine outcomes into current-engine symbol selection.
        if str(trade.get("id") or "").startswith("L"):
            continue
        features = trade.get("features")
        if not isinstance(features, dict) or "confirmation_count" not in features:
            continue
        close_ms = int(trade.get("close_ms") or 0)
        symbol = str(trade.get("symbol") or "").lower()
        if close_ms < cutoff or close_ms > now or not symbol:
            continue
        by_symbol.setdefault(symbol, []).append((close_ms, float(trade["r_net"])))
    qualified = []
    for symbol in CORE_SYMBOLS:
        trades = sorted(by_symbol.get(symbol, []))
        if len(trades) < SYMBOL_MIN_SAMPLE:
            continue
        rs = [r for _, r in trades]
        gains = sum(r for r in rs if r > 0)
        losses = -sum(r for r in rs if r < 0)
        pf = gains / losses if losses > 0 else (float("inf") if gains > 0 else 0.0)
        expectancy = sum(rs) / len(rs)
        equity = peak = drawdown = 0.0
        for value in rs:
            equity += value
            peak = max(peak, equity)
            drawdown = max(drawdown, peak - equity)
        if expectancy > 0 and pf >= 1.2 and drawdown <= 8.0:
            qualified.append((expectancy, pf, -drawdown, len(rs), symbol))
    if len(qualified) < FOCUS_SYMBOL_COUNT:
        return list(CORE_SYMBOLS)
    qualified.sort(reverse=True)
    return [row[-1] for row in qualified[:FOCUS_SYMBOL_COUNT]]

def daily_loss_status(state: dict, history: list = None, now: int = None) -> tuple:
    """Latch the daily loss lock until the next Tehran calendar day."""
    now = now or now_ms()
    local_now = datetime.fromtimestamp(now / 1000, timezone(timedelta(hours=3, minutes=30)))
    day_start = int(local_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    day_key = local_now.strftime("%Y-%m-%d")
    lock = state.get("daily_loss_lock")
    if not isinstance(lock, dict) or lock.get("day") != day_key:
        lock = {"day": day_key, "locked": False}
        state["daily_loss_lock"] = lock
    rows = load_history() if history is None else history
    today_rows = sorted(
        (t for t in rows if isinstance(t, dict) and day_start <= t.get("close_ms", 0) <= now and "r_net" in t),
        key=lambda t: int(t.get("close_ms", 0)),
    )
    today_r = 0.0
    worst_intraday_r = 0.0
    for trade in today_rows:
        today_r += float(trade.get("r_net", 0.0) or 0.0)
        worst_intraday_r = min(worst_intraday_r, today_r)
    if not lock.get("locked") and worst_intraday_r <= DAILY_LOSS_LIMIT_R:
        lock.update({"locked": True, "triggered_at_ms": now, "r_at_lock": round(worst_intraday_r, 4)})
    return bool(lock.get("locked")), today_r

def fmt_price(p: float) -> str:
    p = float(p)
    a = abs(p)
    d = 2 if a >= 1000 else 4 if a >= 1 else 5 if a >= 0.01 else 8
    s = f"{p:.{d}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s

def esc(x) -> str:
    return html.escape(str(x), quote=False)

class RateLimiter:
    def __init__(self, per_sec: float):
        self.iv = 1.0 / per_sec
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.iv
        d = t - now
        if d > 0:
            time.sleep(d)

    def backoff(self, seconds: float = 1.0):
        with self.lock:
            self.iv = min(max(self.iv * 1.5, 0.025), 0.5)
            self.next = max(self.next, time.monotonic() + max(0.5, seconds))

RATE = RateLimiter(API_RATE_PER_SEC)

# Persist short-lived candle snapshots between 5-minute GitHub Actions runs.
# Closed-candle filtering still happens after retrieval.
CANDLE_CACHE_TTL_BY_INTERVAL = {"15m": 60, "30m": 120, "1h": 540, "4h": 540}
CANDLE_CACHE_TTL_SEC = max(60, min(600, int(os.getenv("CANDLE_CACHE_TTL_SEC", "540"))))
_CANDLE_CACHE_LOCK = threading.RLock()
_CANDLE_CACHE = None
_CANDLE_CACHE_DIRTY = False

def _load_candle_cache():
    global _CANDLE_CACHE
    with _CANDLE_CACHE_LOCK:
        if _CANDLE_CACHE is not None:
            return _CANDLE_CACHE
        try:
            with open(CANDLE_CACHE_FILE, "r", encoding="utf-8") as f:
                payload = json.load(f)
            _CANDLE_CACHE = payload if isinstance(payload, dict) else {}
        except (OSError, ValueError, TypeError):
            _CANDLE_CACHE = {}
        return _CANDLE_CACHE

def save_candle_cache():
    global _CANDLE_CACHE_DIRTY
    with _CANDLE_CACHE_LOCK:
        cache = _load_candle_cache()
        if not _CANDLE_CACHE_DIRTY:
            return True
        try:
            os.makedirs(os.path.dirname(CANDLE_CACHE_FILE) or ".", exist_ok=True)
            tmp = CANDLE_CACHE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, CANDLE_CACHE_FILE)
            _CANDLE_CACHE_DIRTY = False
            print(f"[*] Candle cache persisted entries={len(cache)}")
            return True
        except Exception as exc:
            print(f"[WARN] candle cache persistence failed: {type(exc).__name__}")
            return False

def http_get_json(url: str, params: dict = None, retries: int = 2, timeout: int = 10):
    for attempt in range(retries + 1):
        RATE.wait()
        status_code = None
        try:
            r = SESSION.get(url, params=params, timeout=timeout)
            status_code = r.status_code
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                try:
                    retry_after = float(r.headers.get("Retry-After", 1.0))
                except (TypeError, ValueError):
                    retry_after = 1.0
                RATE.backoff(retry_after)
                print(f"[API-THROTTLE] HTTP=429 retry_after={retry_after:g}s")
            elif r.status_code not in (500, 502, 503, 504):
                print(f"[API-ERROR] HTTP={r.status_code} endpoint={url.rsplit('/', 1)[-1]}")
                return None
        except Exception as exc:
            print(f"[API-ERROR] {type(exc).__name__} endpoint={url.rsplit('/', 1)[-1]}")
        if attempt < retries and status_code != 429:
            time.sleep(0.4 * (attempt + 1))
    return None

def telegram_send_enabled() -> bool:
    """Single fail-closed switch for every outbound Telegram operation."""
    return os.getenv("TELEGRAM_SEND_ENABLED", "0").strip().lower() in ("1", "true", "yes", "on")


def tg_send(text: str, reply_markup: dict = None, retries: int = 3, chat_id: str = None) -> bool:
    destination_chat = str(chat_id or CHANNEL_ID).strip()
    # Display-only safety gate: Telegram delivery is disabled by default.
    if not telegram_send_enabled():
        print("[TG-SUPPRESSED] outbound Telegram message blocked in display-only mode")
        return False
    if not BOT_TOKEN or not destination_chat:
        print("[TG-ERROR] credentials_missing")
        return False
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": destination_chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    for attempt in range(retries):
        try:
            r = SESSION.post(url, json=payload, timeout=12)
            try:
                data = r.json()
            except Exception:
                data = {}
            if r.status_code == 200 and data.get("ok") is True:
                message_id = data.get("result", {}).get("message_id", "unknown")
                print(f"[TG-SUCCESS] HTTP=200 message_id={message_id}")
                return True
            if r.status_code == 429:
                try:
                    wait = int(data.get("parameters", {}).get("retry_after", 3))
                except Exception:
                    wait = 3
                print(f"[TG-RETRY] HTTP=429 retry_after={wait}s")
                time.sleep(min(wait, 20))
                continue
            if r.status_code == 400 and payload.get("parse_mode"):
                import re
                payload["text"] = re.sub(r"<[^>]+>", "", html.unescape(text))
                payload.pop("parse_mode", None)
                continue
            description = str(data.get("description", "non_json_or_unspecified_error"))[:160]
            error_code = data.get("error_code", r.status_code)
            print(f"[TG-ERROR] HTTP={r.status_code} error_code={error_code} description={description}")
        except Exception as exc:
            # Do not print exception text: some HTTP clients include the secret-bearing URL.
            print(f"[TG-EXCEPTION] type={type(exc).__name__}")
        time.sleep(1.5 * (attempt + 1))
    return False

def display_status_report(text: str) -> bool:
    """Display only the new position-status report; never expose legacy alert text."""
    if telegram_send_enabled():
        return tg_send(text)
    preview = text.replace("\n", " | ")
    print(f"[TG-STATUS-DISPLAY-ONLY] {preview}")
    return True


def notify(text: str, state: dict, reply_markup: dict = None):
    if not telegram_send_enabled():
        print("[TG-SUPPRESSED] legacy notification hidden in display-only mode")
        return
    if not tg_send(text, reply_markup):
        ob = state.setdefault("outbox", [])
        ob.append(text)
        del ob[:-20]

def flush_outbox(state: dict):
    ob = state.get("outbox") or []
    if not telegram_send_enabled():
        if ob:
            print(f"[TG-OUTBOX-DISCARDED] stale Telegram notifications={len(ob)}")
        state["outbox"] = []
        return
    keep = []
    for i, t in enumerate(ob):
        if not tg_send(t, retries=1):
            keep = ob[i:]
            break
    state["outbox"] = keep

def get_xt_trade_button(sym: str) -> dict:
    labels = {
        "manual": "↗️ بازکردن XT برای ثبت دستی",
        "semi_auto": "↗️ بازکردن XT برای ثبت دستی پس از تأیید",
        "auto": "⛔ اجرای خودکار غیرفعال — بازکردن XT",
    }
    return {"inline_keyboard": [[{"text": labels[TRADING_MODE],
                                  "url": f"https://www.xt.com/en/futures/trade/{sym.lower()}"}]]}


def get_approval_keyboard(signal_id: str) -> dict:
    """Return owner-action callback buttons; neither button places an order."""
    approve = f"approve:{signal_id}"
    reject = f"reject:{signal_id}"
    if max(len(approve.encode("utf-8")), len(reject.encode("utf-8"))) > 64:
        raise ValueError("Telegram callback_data exceeds the 64-byte limit")
    return {"inline_keyboard": [[
        {"text": "✅ تأیید بررسی و بازکردن XT", "callback_data": approve},
        {"text": "❌ رد فرصت", "callback_data": reject},
    ]]}


def format_approval_request(setup: dict, signal_id: str) -> str:
    return format_entry_signal(setup, signal_id) + "\n\n" + "\n".join([
        "⏳ <b>در انتظار تأیید مالک — هنوز پوزیشنی ثبت نشده است.</b>",
        "با تأیید شما فقط لینک ثبت دستی در XT باز می‌شود؛ ربات سفارش واقعی ارسال نمی‌کند.",
        "پس از ثبت دستی سفارش، در گفت‌وگوی خصوصی ربات دستور زیر را بفرست:",
        f"<code>/filled {setup['symbol']} AVERAGE_FILL_PRICE</code>",
        "بدون گزارش قیمت اجرای واقعی، پوزیشن وارد سیستم پایش نمی‌شود.",
    ])


def format_approved_manual_entry(pending: dict) -> str:
    setup = pending["setup"]
    return "\n".join([
        "✅ <b>درخواست ورود توسط مالک تأیید شد.</b>",
        f"🪙 {disp(setup['symbol'])} | {side_icon(setup['side'])}",
        f"ورود مرجع: <code>{fmt_price(setup['entry'])}</code> | حد ضرر: <code>{fmt_price(setup['sl'])}</code>",
        "⛔ این پیام سفارش نیست؛ هیچ سفارش خودکاری در XT ثبت نشده است.",
        "پس از ورود دستی، میانگین قیمت اجرای واقعی را در گفت‌وگوی خصوصی ربات ثبت کن:",
        f"<code>/filled {setup['symbol']} AVERAGE_FILL_PRICE</code>",
        f"حداکثر انحراف مجاز از ورود مرجع: {MAX_MANUAL_FILL_DRIFT_R:.2f}R.",
    ])


def telegram_get_updates(offset: int = 0):
    """Fetch callback/message updates. None means a transport/API failure; [] is clean."""
    if not BOT_TOKEN:
        return None
    params = {
        "timeout": 0,
        "allowed_updates": json.dumps(["callback_query", "message"]),
    }
    if int(offset or 0) > 0:
        params["offset"] = int(offset)
    try:
        response = SESSION.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
            params=params,
            timeout=8,
        )
        try:
            payload = response.json()
        except Exception:
            payload = {}
        if response.status_code == 200 and payload.get("ok") is True:
            rows = payload.get("result", [])
            return rows if isinstance(rows, list) else []
        print(
            f"[TG-UPDATES-ERROR] HTTP={response.status_code} "
            f"error_code={payload.get('error_code', 'unknown')}"
        )
    except Exception as exc:
        print(f"[TG-UPDATES-EXCEPTION] type={type(exc).__name__}")
    return None


def telegram_answer_callback(callback_id: str, message: str, show_alert: bool = True) -> bool:
    if not telegram_send_enabled() or not BOT_TOKEN or not callback_id:
        return False
    try:
        response = SESSION.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery",
            json={
                "callback_query_id": callback_id,
                "text": str(message)[:180],
                "show_alert": bool(show_alert),
            },
            timeout=8,
        )
        try:
            payload = response.json()
        except Exception:
            payload = {}
        return response.status_code == 200 and payload.get("ok") is True
    except Exception as exc:
        print(f"[TG-CALLBACK-ANSWER-ERROR] type={type(exc).__name__}")
        return False


def _telegram_chat_matches(chat_id) -> bool:
    return bool(CHANNEL_ID) and str(chat_id or "").strip() == str(CHANNEL_ID).strip()


def _telegram_user_is_channel_admin(user_id) -> bool:
    """Fail-closed Telegram authorization: only channel owners/admins may act."""
    if not BOT_TOKEN or not CHANNEL_ID or not user_id:
        return False
    try:
        numeric_user_id = int(user_id)
        response = SESSION.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getChatMember",
            params={"chat_id": CHANNEL_ID, "user_id": numeric_user_id},
            timeout=8,
        )
        payload = response.json()
        if response.status_code != 200 or payload.get("ok") is not True:
            print(f"[TG-ADMIN-CHECK-ERROR] HTTP={response.status_code} error_code={payload.get('error_code', 'unknown')}")
            return False
        member = payload.get("result") or {}
        return member.get("status") in {"creator", "administrator"}
    except (TypeError, ValueError):
        return False
    except Exception as exc:
        print(f"[TG-ADMIN-CHECK-EXCEPTION] type={type(exc).__name__}")
        return False


def _expire_pending_approvals(state: dict, now: int = None) -> bool:
    now = now_ms() if now is None else int(now)
    pending = state.setdefault("pending_approvals", {})
    changed = False
    for record in pending.values():
        if not isinstance(record, dict):
            continue
        if record.get("status") in {"pending", "approved"} and now > int(record.get("expires_at_ms", 0) or 0):
            record["status"] = "expired"
            record["expired_at_ms"] = now
            changed = True
    # Keep a bounded audit trail while preserving the newest pending/approved records.
    if len(pending) > 200:
        ordered = sorted(
            pending.items(),
            key=lambda item: int((item[1] or {}).get("created_at_ms", 0) or 0),
            reverse=True,
        )
        state["pending_approvals"] = dict(ordered[:200])
        changed = True
    return changed


def revalidate_pending_approval(pending: dict, positions: dict, btc_trend: str = None, now: int = None,
                                btc_trend_4h: str = None):
    """Rebuild a still-fresh four-timeframe candidate before owner approval."""
    now = now_ms() if now is None else int(now)
    symbol = str(pending.get("symbol", "")).lower()
    trigger_time = int(pending.get("trigger_time", 0) or 0)
    if not symbol or not trigger_time or now - trigger_time > MAX_SIGNAL_AGE_MS:
        return None, "signal_expired"
    if symbol in positions:
        return None, "symbol_already_tracked"
    try:
        candles = closed_only(get_klines(symbol, "15m", 100), "15m", now)
        candles_30m = closed_only(get_klines(symbol, "30m", 80), "30m", now)
        candles_1h = closed_only(get_klines(symbol, "1h", 80), "1h", now)
        candles_4h = closed_only(get_klines(symbol, "4h", 80), "4h", now)
        for snapshot, interval in (
            (candles, "15m"), (candles_30m, "30m"),
            (candles_1h, "1h"), (candles_4h, "4h"),
        ):
            valid, validation_reason = validate_closed_candles(snapshot, interval, now)
            if not valid:
                return None, f"market_data_invalid:{interval}:{validation_reason}"
        btc_trend_4h = btc_trend_4h or get_4h_trend("btc_usdt")
        symbol_1h, symbol_4h = symbol_trends_from_closed_candles(candles_1h, candles_4h)
        symbol_direction = aligned_direction(symbol_4h, symbol_1h)
        side = "LONG" if symbol_direction == "BULLISH" else "SHORT"
        ob = opposing_order_block(candles_30m, side) if symbol_direction and len(candles_30m) >= 40 else None
        mtf_context = {
            "btc_4h": btc_trend_4h, "btc_1h": btc_trend,
            "symbol_4h": symbol_4h, "symbol_1h": symbol_1h,
            "order_block_30m": ob,
        }
        fresh, reason = evaluate_setup(
            symbol,
            candles,
            symbol_direction,
            lambda: get_live_price(symbol),
            lambda: symbol_1h,
            now,
            research_mode=True,
            mtf_context=mtf_context,
        )
    except Exception as exc:
        print(f"[APPROVAL-REVALIDATION-ERROR] {symbol} type={type(exc).__name__}")
        return None, "market_data_unavailable"
    if not fresh or int(fresh.get("trigger_time", 0) or 0) != trigger_time:
        return None, reason or "signal_changed"
    if not is_high_quality_signal(fresh.get("features", {})):
        return None, "quality_gate_failed"

    market_series = {symbol: candles[-(CORRELATION_LOOKBACK + 1):]}
    for open_symbol in positions:
        try:
            other = closed_only(get_klines(open_symbol, "15m", 100), "15m", now)
        except Exception:
            return None, "correlation_data_unavailable"
        if len(other) < CORRELATION_MIN_POINTS + 1:
            return None, "correlation_data_unavailable"
        market_series[open_symbol] = other[-(CORRELATION_LOOKBACK + 1):]
    blocked, detail = correlated_with_open_positions(fresh, positions, market_series)
    if blocked:
        return None, f"correlation_blocked:{detail}"
    fresh["grade"] = signal_grade(fresh["features"])
    fresh["features"]["correlation_blocked"] = False
    fresh["features"]["correlation_with"] = None
    fresh["display_eligible"] = True
    return fresh, None


def _approved_fill_position(signal_id: str, pending: dict, positions: dict, state: dict,
                            fill_price: float, now: int):
    setup = pending.get("setup") or {}
    symbol = str(pending.get("symbol", "")).lower()
    if not symbol or symbol in positions:
        return False, "symbol_already_tracked"
    if pending.get("status") != "approved":
        return False, "approval_not_active"
    if now > int(pending.get("expires_at_ms", 0) or 0):
        pending["status"] = "expired"
        return False, "approval_expired"
    side = str(setup.get("side", "")).upper()
    planned_entry = float(setup.get("entry", 0) or 0)
    sl = float(setup.get("sl", 0) or 0)
    tp1, tp2, tp3 = (float(setup.get(key, 0) or 0) for key in ("tp1", "tp2", "tp3"))
    original_risk = abs(planned_entry - sl)
    if planned_entry <= 0 or sl <= 0 or original_risk <= 0 or not math.isfinite(fill_price) or fill_price <= 0:
        return False, "invalid_fill_or_stop"
    if abs(fill_price - planned_entry) > original_risk * MAX_MANUAL_FILL_DRIFT_R:
        return False, "fill_deviation_exceeds_0_25R"
    if side == "LONG":
        valid_geometry = sl < fill_price < tp1 < tp2 < tp3
    elif side == "SHORT":
        valid_geometry = tp3 < tp2 < tp1 < fill_price < sl
    else:
        valid_geometry = False
    if not valid_geometry:
        return False, "fill_breaks_stop_or_target_geometry"
    capacity = entry_capacity(
        positions,
        state.get("pending_approvals", {}),
        exclude_reservation_id=signal_id,
    )
    if capacity["entry_slots"] <= 0:
        return False, "position_capacity_reached"
    sizing = compute_position_size(
        fill_price,
        sl,
        side,
        equity_usd=CAPITAL_USD,
        leverage=MAX_LEVERAGE,
    )
    if not sizing:
        return False, "fill_sizing_rejected"
    record = normalize_position(symbol, {
        "id": signal_id,
        "side": side,
        "entry": fill_price,
        "sl": sl,
        "initial_sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "risk_usd": sizing["risk_usd"],
        "margin": sizing["required_margin"],
        "leverage": sizing["safe_leverage"],
        "notional": sizing["notional"],
        "open_ms": now,
        "last_check_ms": now,
        "open_time": tehran_str(now),
        "last_price": fill_price,
        "features": setup.get("features", {}),
        "remaining": 1.0,
        "realized_r": 0.0,
        "legs": [],
    })
    record["entry_source"] = "manual_user_reported"
    record["exchange_fill_verified"] = False
    record["approval_signal_id"] = signal_id
    record["intended_entry"] = planned_entry
    positions[symbol] = record
    pending["status"] = "entered"
    pending["filled_at_ms"] = now
    pending["reported_fill_price"] = float(fill_price)
    pending["entry_source"] = "manual_user_reported"
    return True, None


def process_telegram_updates(state: dict, positions: dict, can_persist: bool,
                             entry_allowed: bool, btc_trend: str, now: int = None,
                             btc_trend_4h: str = None) -> bool:
    """Process channel-admin approvals and private manual fill reports; never sends exchange orders."""
    if not can_persist or not BOT_TOKEN:
        return False
    now = now_ms() if now is None else int(now)
    offset = int(state.get("telegram_update_offset", 0) or 0)
    updates = telegram_get_updates(offset)
    if updates is None:
        # A webhook conflict (409), API error or network failure means buttons
        # cannot be consumed. Persist the unavailable state so the scanner
        # suppresses approval cards until a clean poll succeeds again.
        was_ready = state.get("telegram_updates_ready") is True
        state["telegram_updates_ready"] = False
        print("[APPROVAL-BLOCKED] Telegram getUpdates unavailable; approval cards are suppressed.")
        return was_ready

    changed = _expire_pending_approvals(state, now)
    if state.get("telegram_updates_ready") is not True:
        state["telegram_updates_ready"] = True
        changed = True
    pending_rows = state.setdefault("pending_approvals", {})
    next_offset = offset
    for update in updates:
        if not isinstance(update, dict):
            continue
        try:
            update_id = int(update.get("update_id", -1))
        except (TypeError, ValueError):
            update_id = -1
        if update_id >= 0:
            next_offset = max(next_offset, update_id + 1)

        callback = update.get("callback_query")
        if isinstance(callback, dict):
            callback_id = str(callback.get("id") or "")
            actor = (callback.get("from") or {}).get("id")
            message = callback.get("message") or {}
            chat_id = (message.get("chat") or {}).get("id")
            data = str(callback.get("data") or "")
            action, _, signal_id = data.partition(":")
            if not _telegram_chat_matches(chat_id) or not _telegram_user_is_channel_admin(actor):
                telegram_answer_callback(callback_id, "این عملیات فقط برای مدیران کانال مجاز است.")
                continue
            record = pending_rows.get(signal_id)
            if not isinstance(record, dict) or record.get("status") != "pending":
                telegram_answer_callback(callback_id, "این درخواست دیگر در انتظار تأیید نیست.")
                continue
            if now > int(record.get("expires_at_ms", 0) or 0):
                record["status"] = "expired"
                changed = True
                telegram_answer_callback(callback_id, "اعتبار سیگنال تمام شده است.")
                continue
            if action == "reject":
                record["status"] = "rejected"
                record["rejected_at_ms"] = now
                changed = True
                telegram_answer_callback(callback_id, "فرصت رد شد؛ هیچ پوزیشنی ساخته نشد.")
                tg_send(f"❌ درخواست ورود {disp(record['symbol'])} توسط مالک رد شد؛ هیچ سفارش یا پوزیشنی ایجاد نشد.")
                continue
            if action != "approve":
                telegram_answer_callback(callback_id, "عملیات ناشناخته است.")
                continue
            if not entry_allowed or CAPITAL_USD <= 0:
                telegram_answer_callback(callback_id, "یکی از قفل‌های ریسک فعال است؛ تأیید انجام نشد.")
                continue
            capacity = entry_capacity(positions, pending_rows)
            if capacity["entry_slots"] <= 0:
                telegram_answer_callback(callback_id, "ظرفیت ریسک/پوزیشن در حال حاضر پر است.")
                continue
            fresh, reason = revalidate_pending_approval(record, positions, btc_trend, now, btc_trend_4h)
            if not fresh:
                record["status"] = "invalidated"
                record["invalidated_at_ms"] = now
                record["invalidated_reason"] = reason
                changed = True
                telegram_answer_callback(callback_id, "سیگنال دیگر معتبر نیست؛ ورود تأیید نشد.")
                continue
            record["setup"] = fresh
            record["status"] = "approved"
            record["approved_at_ms"] = now
            record["expires_at_ms"] = min(
                int(record.get("expires_at_ms", now) or now),
                now + 5 * 60_000,
            )
            record["approval_notice_sent"] = False
            changed = True
            telegram_answer_callback(callback_id, "تأیید ثبت شد؛ اکنون ثبت دستی در XT در دسترس است.", show_alert=False)
            continue

        message = update.get("message")
        if not isinstance(message, dict):
            continue
        text_value = str(message.get("text") or "").strip()
        chat_id = (message.get("chat") or {}).get("id")
        actor = (message.get("from") or {}).get("id")
        command = text_value.split()[0].split("@")[0].lower() if text_value.split() else ""
        if command not in {"/filled", "/entered"}:
            continue
        # Average fill prices are account-sensitive. Accept /filled only in a
        # channel administrator's private chat, never in the public signal room.
        if str(chat_id) != str(actor) or not _telegram_user_is_channel_admin(actor):
            tg_send("⛔ ثبت اجرای دستی فقط برای مدیران کانال و در گفت‌وگوی خصوصی مجاز است.", chat_id=chat_id)
            continue
        parts = text_value.split()
        if len(parts) != 3:
            tg_send("قالب صحیح: <code>/filled SYMBOL AVERAGE_FILL_PRICE</code>", chat_id=chat_id)
            continue
        if not entry_allowed:
            tg_send("⛔ قفل ریسک جدید فعال است؛ گزارش اجرای دستی ثبت نشد.", chat_id=chat_id)
            continue
        symbol = parts[1].lower().replace("/", "_")
        try:
            fill_price = float(parts[2].replace(",", ""))
        except (TypeError, ValueError):
            tg_send("قیمت اجرای گزارش‌شده معتبر نیست.", chat_id=chat_id)
            continue
        matches = [
            (signal_id, record) for signal_id, record in pending_rows.items()
            if isinstance(record, dict) and record.get("status") == "approved"
            and str(record.get("symbol", "")).lower() == symbol
        ]
        if not matches:
            tg_send(f"درخواست تأییدشده و فعالی برای {disp(symbol)} پیدا نشد.", chat_id=chat_id)
            continue
        signal_id, record = max(
            matches,
            key=lambda item: int(item[1].get("approved_at_ms", 0) or 0),
        )
        ok, reason = _approved_fill_position(
            signal_id, record, positions, state, fill_price, now
        )
        if not ok:
            tg_send(f"⛔ ورود {disp(symbol)} در سیستم ثبت نشد: {esc(reason)}.", chat_id=chat_id)
            continue
        changed = True
        tg_send(
            f"✅ قیمت اجرای دستی {disp(symbol)} روی <code>{fmt_price(fill_price)}</code> ثبت شد و وارد پایش شد. "
            "این گزارش از طرف مالک است و با API صرافی تطبیق/تأیید نشده؛ هیچ سفارش خودکاری ارسال نشده است.",
            chat_id=chat_id,
        )

    if next_offset > offset:
        state["telegram_update_offset"] = next_offset
        changed = True

    changed = _expire_pending_approvals(state, now) or changed
    for signal_id, record in pending_rows.items():
        if not isinstance(record, dict) or record.get("status") != "approved":
            continue
        if record.get("approval_notice_sent"):
            continue
        if now > int(record.get("expires_at_ms", 0) or 0):
            record["status"] = "expired"
            changed = True
            continue
        setup = record.get("setup") or {}
        message_text = format_approved_manual_entry(record)
        if tg_send(message_text, reply_markup=get_xt_trade_button(setup.get("symbol", ""))):
            record["approval_notice_sent"] = True
            record["approval_notice_sent_at_ms"] = now
            changed = True
    return changed


def has_write_permission() -> bool:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        p = os.path.join(DATA_DIR, ".write_test")
        with open(p, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(p)
        return True
    except Exception as exc:
        print(f"[WARN] state persistence write-check failed: {type(exc).__name__}")
        return False

def _load_json(path, default):
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"[WARN] load {path}: {e}")
    return default

def _save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)

def load_state() -> dict:
    s = _load_json(STATE_FILE, {})
    if not isinstance(s, dict):
        s = {}
    s.setdefault("counter", 0)
    s.setdefault("cooldowns", {})
    s.setdefault("last_signal", {})
    s.setdefault("last_watch_alert", {})
    s.setdefault("pending_approvals", {})
    s.setdefault("telegram_update_offset", 0)
    s.setdefault("telegram_updates_ready", False)
    s.setdefault("approval_setup_notice", {})
    s.setdefault("outbox", [])
    s.setdefault("daily_loss_lock", {})
    return s

def save_state(state: dict):
    now = now_ms()
    state["cooldowns"] = {k: v for k, v in state["cooldowns"].items() if v > now}
    _save_json(STATE_FILE, state)

def load_history() -> list:
    h = _load_json(HISTORY_FILE, [])
    if not isinstance(h, list):
        return []
    # Deterministic migration for historical duplicate or missing trade IDs.
    seen = set()
    changed = False
    for index, row in enumerate(h):
        if not isinstance(row, dict):
            continue
        raw_id = str(row.get("id") or "").strip()
        if not raw_id:
            raw_id = f"LEGACY-{str(row.get('symbol', 'UNKNOWN')).upper()}-{row.get('open_ms') or row.get('close_ms') or index}"
        candidate = raw_id
        if candidate in seen:
            row.setdefault("legacy_id", raw_id)
            suffix = row.get("open_ms") or row.get("close_ms") or index
            candidate = f"{raw_id}-{str(row.get('symbol', 'UNKNOWN')).upper()}-{suffix}"
            serial = 2
            while candidate in seen:
                candidate = f"{raw_id}-{str(row.get('symbol', 'UNKNOWN')).upper()}-{suffix}-{serial}"
                serial += 1
            row["id"] = candidate
            changed = True
        elif not row.get("id"):
            row["id"] = candidate
            changed = True
        seen.add(candidate)
    if changed:
        try:
            _save_json(HISTORY_FILE, h)
        except Exception as exc:
            print(f"[WARN] history ID migration could not be persisted: {type(exc).__name__}")
    return h

def append_history(rec: dict):
    h = load_history()
    rec_id = str(rec.get("id") or "").strip()
    if rec_id:
        for index, old in enumerate(h):
            if isinstance(old, dict) and str(old.get("id") or "") == rec_id:
                h[index] = rec
                _save_json(HISTORY_FILE, h)
                return
    h.append(rec)
    _save_json(HISTORY_FILE, h)

def append_signal_archive(setup: dict):
    """Append each qualified setup once for research; this is not an executed trade."""
    symbol = str(setup.get("symbol", "")).lower()
    trigger_time = int(setup.get("trigger_time", 0) or 0)
    if not symbol or trigger_time <= 0:
        return
    key = f"{symbol}:{trigger_time}"
    try:
        if os.path.exists(SIGNAL_ARCHIVE_FILE):
            with open(SIGNAL_ARCHIVE_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        row = json.loads(line)
                        if row.get("archive_key") == key:
                            return
                    except Exception:
                        continue
        record = {
            "archive_key": key,
            "archived_at_ms": now_ms(),
            "trigger_time": trigger_time,
            "symbol": symbol,
            "side": setup.get("side"),
            "entry": setup.get("entry"),
            "sl": setup.get("sl"),
            "tp1": setup.get("tp1"),
            "tp2": setup.get("tp2"),
            "tp3": setup.get("tp3"),
            "features": setup.get("features", {}),
            "sizing": setup.get("sizing", {}),
            "status": "research_candidate_not_execution",
            "grade": signal_grade(setup.get("features", {})),
            "display_eligible": bool(setup.get("display_eligible", False)),
            "correlation_blocked": bool(setup.get("features", {}).get("correlation_blocked", False)),
            "correlation_with": setup.get("features", {}).get("correlation_with"),
            "daily_limit_breached": bool(setup.get("daily_limit_breached", False)),
            "display_confirmation_threshold": int(setup.get("display_confirmation_threshold", MIN_CORE_CONFIRMATIONS)),
        }
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(SIGNAL_ARCHIVE_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
    except Exception as exc:
        print(f"[WARN] signal archive write failed: {type(exc).__name__}")

def r_of(pos: dict, price: float) -> float:
    d = abs(pos["entry"] - pos["initial_sl"])
    if d <= 0:
        return 0.0
    sign = 1 if pos["side"] == "LONG" else -1
    return sign * (price - pos["entry"]) / d

def normalize_position(sym: str, raw: dict) -> dict:
    side = str(raw.get("side", "LONG")).upper()
    entry = float(raw.get("entry", 0.0))
    sl = float(raw.get("sl", 0.0))
    initial_sl = float(raw.get("initial_sl", sl))
    tp1, tp2, tp3 = (float(raw.get(k, 0.0)) for k in ("tp1", "tp2", "tp3"))
    stage = raw.get("stage", "OPEN")
    n = now_ms()
    pos = {
        "id": raw.get("id", f"L-{sym.split('_')[0].upper()}-{n // 1000}"),
        "symbol": sym, "side": side, "entry": entry, "sl": sl, "initial_sl": initial_sl,
        "tp1": tp1, "tp2": tp2, "tp3": tp3,
        "risk_usd": float(raw.get("risk_usd", DEFAULT_RISK_USD)),
        "margin": float(raw.get("margin", 0.0)),
        "leverage": int(raw.get("leverage", 10)),
        "notional": float(raw.get("notional", 0.0)),
        "stage": stage,
        "be_applied": bool(raw.get("be_applied", stage != "OPEN")),
        "open_time": raw.get("open_time", tehran_str(n)),
        "open_ms": int(raw.get("open_ms", n)),
        "last_check_ms": int(raw.get("last_check_ms", n)),
        "last_price": float(raw.get("last_price", entry)),
        "remaining": raw.get("remaining"),
        "realized_r": raw.get("realized_r"),
        "legs": raw.get("legs"),
        "mfe_r": float(raw.get("mfe_r", 0.0)),
        "mae_r": float(raw.get("mae_r", 0.0)),
        "warned_flip": bool(raw.get("warned_flip", False)),
        "features": raw.get("features", {}),
    }
    d = abs(entry - initial_sl)
    sign = 1 if side == "LONG" else -1

    def m(p):
        return sign * (p - entry) / d if d > 0 else 0.0

    if pos["remaining"] is None:
        pos["remaining"] = {"OPEN": 1.0, "TP1_HIT": 0.5, "TP2_HIT": 0.25}.get(stage, 1.0)
        legs = []
        if stage in ("TP1_HIT", "TP2_HIT"):
            legs.append({"name": "TP1", "price": tp1, "frac": 0.5, "r": 0.5 * m(tp1)})
        if stage == "TP2_HIT":
            legs.append({"name": "TP2", "price": tp2, "frac": 0.25, "r": 0.25 * m(tp2)})
        pos["legs"] = legs
        pos["realized_r"] = sum(l["r"] for l in legs)
    pos["remaining"] = float(pos["remaining"])
    pos["realized_r"] = float(pos["realized_r"] or 0.0)
    pos["legs"] = pos["legs"] or []
    return pos

def load_positions() -> dict:
    pos = {}
    for p_file in [POSITIONS_FILE, LEGACY_POS_FILE]:
        data = _load_json(p_file, None)
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, dict):
                    pos[k] = normalize_position(k, v)
            if pos:
                break
    return pos

def save_positions(positions: dict):
    for p_file in [POSITIONS_FILE, LEGACY_POS_FILE]:
        try:
            _save_json(p_file, positions)
        except Exception as e:
            print(f"[WARN] save {p_file}: {e}")

def read_last_pulse(pulse_file: str = None) -> float:
    pulse_file = pulse_file or PULSE_FILE
    try:
        if os.path.exists(pulse_file):
            with open(pulse_file, "r", encoding="utf-8") as f:
                return float(f.read().strip() or 0)
    except Exception:
        pass
    return 0.0

def write_last_pulse(ts: float, pulse_file: str = None) -> bool:
    pulse_file = pulse_file or PULSE_FILE
    tmp_file = pulse_file + ".tmp"
    try:
        os.makedirs(os.path.dirname(pulse_file) or ".", exist_ok=True)
        with open(tmp_file, "w", encoding="utf-8") as f:
            f.write(str(int(ts)))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_file, pulse_file)
        return True
    except Exception as exc:
        print(f"[WARN] pulse timestamp write failed: {type(exc).__name__}")
        try:
            if os.path.exists(tmp_file):
                os.remove(tmp_file)
        except Exception:
            pass
        return False

def radar_heartbeat_due(last_pulse: float, now_ts: float, event_name: str = None) -> bool:
    """Always report on scheduled 5-minute workflow ticks; throttle manual/push runs."""
    event = str(event_name if event_name is not None else os.getenv("GITHUB_EVENT_NAME", "")).lower()
    if event == "schedule":
        return True
    return last_pulse == 0 or (now_ts - last_pulse) >= PULSE_INTERVAL_SEC


def get_klines(sym: str, interval: str = "15m", limit: int = 100) -> list:
    global _CANDLE_CACHE_DIRTY
    cache_key = f"{sym.lower()}:{interval}:{int(limit)}"
    now_sec = time.time()
    with _CANDLE_CACHE_LOCK:
        cache = _load_candle_cache()
        cached = cache.get(cache_key)
        if isinstance(cached, dict):
            try:
                age = now_sec - float(cached.get("ts", 0))
                rows = cached.get("rows")
                ttl = min(CANDLE_CACHE_TTL_SEC, CANDLE_CACHE_TTL_BY_INTERVAL.get(interval, 60))
                if 0 <= age <= ttl and isinstance(rows, list):
                    return rows
            except (TypeError, ValueError):
                pass

    res = http_get_json(f"{XT_API_BASE}/future/market/v1/public/q/kline",
                        {"symbol": sym.lower(), "interval": interval, "limit": limit})
    out = []
    try:
        if res and res.get("returnCode") == 0 and res.get("result"):
            for k in res["result"]:
                t = int(k.get("t", 0))
                if t < 10 ** 11:
                    t *= 1000
                out.append({"time": t, "open": float(k["o"]), "high": float(k["h"]),
                            "low": float(k["l"]), "close": float(k["c"]),
                            "volume": float(k.get("v", 0.0) or 0.0)})
            out.sort(key=lambda x: x["time"])
    except Exception as e:
        print(f"[ERR] get_klines {sym} {interval}: {type(e).__name__}")
        return []
    if out:
        with _CANDLE_CACHE_LOCK:
            cache = _load_candle_cache()
            cache[cache_key] = {"ts": now_sec, "rows": out}
            _CANDLE_CACHE_DIRTY = True
    return out

def closed_only(kl: list, interval: str, now: int = None) -> list:
    now = now or now_ms()
    iv = INTERVAL_MS[interval]
    return [k for k in kl if k["time"] + iv <= now]

def validate_closed_candles(kl: list, interval: str, now: int = None,
                            max_latest_age_intervals: float = 2.0) -> tuple:
    """Reject stale, duplicate, unordered, or materially gapped closed-candle snapshots."""
    now = now or now_ms()
    iv = INTERVAL_MS[interval]
    if not isinstance(kl, list) or len(kl) < 2:
        return False, "no_data"
    times = [int(row.get("time", 0) or 0) for row in kl]
    if any(t <= 0 for t in times) or times != sorted(set(times)):
        return False, "candle_order"
    if any(int(row["time"]) + iv > now for row in kl):
        return False, "incomplete_candle"
    latest_close = times[-1] + iv
    if now - latest_close > iv * max_latest_age_intervals:
        return False, "stale_data"
    # The last two completed candles must be adjacent; older history may contain
    # exchange maintenance gaps without making the current trigger unsafe.
    if len(times) >= 2 and times[-1] - times[-2] > iv * 1.5:
        return False, "candle_gap"
    return True, "ok"

def get_live_price(sym: str) -> float:
    res = http_get_json(f"{XT_API_BASE}/future/market/v1/public/q/ticker", {"symbol": sym.lower()}, retries=1, timeout=8)
    try:
        if res and res.get("returnCode") == 0 and "result" in res:
            r = res["result"]
            if isinstance(r, list) and r:
                r = r[0]
            p = 0.0
            for key in ("p", "c", "lastPrice", "last", "close", "markPrice"):
                try:
                    p = float(r.get(key) or 0.0)
                except Exception:
                    p = 0.0
                if p > 0:
                    break
            if p > 0:
                return p
    except Exception:
        pass
    kl = get_klines(sym, "1m", 2)
    return kl[-1]["close"] if kl else 0.0

def calc_ema(values: list, period: int) -> float:
    if len(values) < period:
        return values[-1] if values else 0.0
    mult = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = (v - ema) * mult + ema
    return ema

def calc_atr(klines: list, period: int = 14) -> float:
    if len(klines) < period + 1:
        return 0.0
    trs = []
    for i in range(1, len(klines)):
        h, l, pc = klines[i]["high"], klines[i]["low"], klines[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr

def calc_rsi(klines: list, period: int = 14) -> float:
    if len(klines) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(klines)):
        d = klines[i]["close"] - klines[i - 1]["close"]
        gains.append(max(0.0, d))
        losses.append(max(0.0, -d))
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
    if al == 0.0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + ag / al)

def trend_from_closed_1h(kl_closed: list) -> str:
    if len(kl_closed) < 55:
        return "UNKNOWN"
    closes = [k["close"] for k in kl_closed]
    e20, e50 = calc_ema(closes, 20), calc_ema(closes, 50)
    if e20 > e50 * (1 + MIN_TREND_SPREAD):
        return "BULLISH"
    if e20 < e50 * (1 - MIN_TREND_SPREAD):
        return "BEARISH"
    return "NEUTRAL"

def get_1h_trend(sym: str) -> str:
    kl = closed_only(get_klines(sym, "1h", 80), "1h")
    return trend_from_closed_1h(kl)


def _confirmed_swing_points(candles: list, left: int = 2, right: int = 2):
    """Return confirmed (index, price) swing highs and lows; no future bars used."""
    highs, lows = [], []
    for i in range(left, len(candles) - right):
        window = candles[i-left:i+right+1]
        high, low = float(candles[i]["high"]), float(candles[i]["low"])
        if high == max(float(x["high"]) for x in window) and sum(float(x["high"]) == high for x in window) == 1:
            highs.append((i, high))
        if low == min(float(x["low"]) for x in window) and sum(float(x["low"]) == low for x in window) == 1:
            lows.append((i, low))
    return highs, lows


def trend_from_closed_4h(kl_closed: list) -> str:
    """4H regime: EMA alignment plus confirmed higher-high/higher-low structure."""
    if len(kl_closed) < 60:
        return "UNKNOWN"
    closes = [float(k["close"]) for k in kl_closed]
    e20, e50 = calc_ema(closes, 20), calc_ema(closes, 50)
    highs, lows = _confirmed_swing_points(kl_closed[-40:])
    if len(highs) < 2 or len(lows) < 2:
        return "NEUTRAL"
    hh = highs[-1][1] > highs[-2][1]
    hl = lows[-1][1] > lows[-2][1]
    lh = highs[-1][1] < highs[-2][1]
    ll = lows[-1][1] < lows[-2][1]
    if e20 > e50 * (1 + MIN_TREND_SPREAD) and closes[-1] > e20 and hh and hl:
        return "BULLISH"
    if e20 < e50 * (1 - MIN_TREND_SPREAD) and closes[-1] < e20 and lh and ll:
        return "BEARISH"
    return "NEUTRAL"


def get_4h_trend(sym: str) -> str:
    kl = closed_only(get_klines(sym, "4h", 80), "4h")
    return trend_from_closed_4h(kl)

def symbol_trends_from_closed_candles(candles_1h: list, candles_4h: list) -> tuple:
    """Apply each timeframe's dedicated regime classifier to its own closed candles."""
    return trend_from_closed_1h(candles_1h), trend_from_closed_4h(candles_4h)

def check_news_guard() -> tuple:
    """Fail closed: calendar outages or malformed data block NEW entries."""
    now_ts = time.time()
    cache = _load_json(NEWS_CACHE_FILE, None)
    events = None
    if isinstance(cache, dict):
        try:
            age = now_ts - float(cache.get("ts", 0))
            cached_events = cache.get("events")
            if 0 <= age < 21600 and isinstance(cached_events, list):
                events = cached_events
        except (TypeError, ValueError):
            events = None

    if events is None:
        try:
            response = SESSION.get(FF_CALENDAR_URL, timeout=10)
            if response.status_code != 200:
                return (False, f"News calendar unavailable (HTTP {response.status_code}); new entries paused")
            payload = response.json()
            if not isinstance(payload, list):
                return (False, "News calendar returned invalid data; new entries paused")
            if not payload:
                return (False, "News calendar returned an empty event list; new entries paused")
            if any(not isinstance(ev, dict) for ev in payload):
                return (False, "News calendar contains malformed events; new entries paused")
            events = payload
            _save_json(NEWS_CACHE_FILE, {"ts": now_ts, "events": events})
        except Exception as exc:
            return (False, f"News calendar unavailable ({type(exc).__name__}); new entries paused")

    if not isinstance(events, list) or not events or any(not isinstance(ev, dict) for ev in events):
        return (False, "News calendar cache is empty or malformed; new entries paused")
    now_utc = datetime.now(timezone.utc)
    for ev in events:
        if not all(key in ev for key in ("country", "impact", "date")):
            return (False, "News calendar event is missing required fields; new entries paused")
        try:
            ev_dt = datetime.fromisoformat(str(ev.get("date", "")).replace("Z", "+00:00"))
            if ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=timezone.utc)
            diff = abs((ev_dt - now_utc).total_seconds()) / 60.0
        except (TypeError, ValueError):
            return (False, "News calendar contains an invalid event; new entries paused")
        if ev.get("country") == "USD" and ev.get("impact") == "High" and diff <= 45.0:
            return (False, f"USD High Impact: {ev.get('title', 'News')} in {int(diff)}m")
    return (True, "Clear")

def compute_position_size(entry: float, sl: float, side: str, risk_usd: float = None,
                         equity_usd: float = None, leverage: int = None) -> dict:
    """Size a position to <=1% equity loss at stop, including fee/slippage reserve.

    Cross collateral/liquidation cannot be safely modeled without live exchange
    equity, maintenance-margin tier and all account positions. This is a signal
    sizing estimate only; it does not authorize live order placement.
    """
    equity = CAPITAL_USD if equity_usd is None else float(equity_usd)
    risk_budget = min(float(risk_usd if risk_usd is not None else equity * RISK_PERCENT),
                      equity * RISK_PERCENT)
    lev = max(1, min(20, int(leverage or MAX_LEVERAGE)))
    dist = abs(entry - sl)
    if entry <= 0 or sl <= 0 or dist <= 0 or equity <= 0 or risk_budget <= 0:
        return None
    if side not in ("LONG", "SHORT") or (side == "LONG" and sl >= entry) or (side == "SHORT" and sl <= entry):
        return None
    stop_pct = dist / entry
    if stop_pct >= 0.5:
        return None
    cost_rate = ROUNDTRIP_FEE + SLIPPAGE_RESERVE + FUNDING_RESERVE
    notional_by_risk = risk_budget / (stop_pct + cost_rate)
    max_notional_by_margin = equity * lev * MAX_MARGIN_UTILIZATION
    notional = min(notional_by_risk, max_notional_by_margin)
    estimated_loss = notional * (stop_pct + cost_rate)
    margin = notional / lev
    return {
        "risk_usd": round(estimated_loss, 2),
        "risk_budget_usd": round(risk_budget, 2),
        "risk_pct_equity": round(estimated_loss / equity * 100, 4),
        "equity_usd": round(equity, 2),
        "notional": round(notional, 2),
        "required_margin": round(margin, 2),
        "safe_leverage": lev,
        "margin_mode": MARGIN_MODE,
        "stop_pct": round(stop_pct * 100, 3),
        "estimated_cost_usd": round(notional * cost_rate, 2),
        "margin_utilization_pct": round(margin / equity * 100, 3),
        "size_limited_by_margin": notional < notional_by_risk,
        "live_execution_allowed": False,
    }

def evaluate_setup(sym: str, kl15_closed: list, direction: str, price_fn, sym_trend_fn,
                   now: int = None, diag: dict = None, research_mode: bool = False,
                   mtf_context: dict = None):
    """Per-symbol 4H/1H aligned trend, 30m opposing OB target, 15m trigger."""
    diag = diag if diag is not None else {}
    now = now or now_ms()
    if len(kl15_closed) < 60:
        return None, "no_data"
    if direction not in ("BULLISH", "BEARISH"):
        return None, "trend_mismatch"

    target_ob = None
    if mtf_context is not None:
        mtf_direction = aligned_direction(
            mtf_context.get("symbol_4h"), mtf_context.get("symbol_1h"),
        )
        if mtf_direction != direction:
            return None, "trend_mismatch"
        target_ob = mtf_context.get("order_block_30m")
        if not isinstance(target_ob, dict):
            return None, "no_order_block"

    trig = kl15_closed[-1]
    if now - (trig["time"] + INTERVAL_MS["15m"]) > MAX_SIGNAL_AGE_MS:
        return None, "stale"

    closes = [float(k["close"]) for k in kl15_closed]
    ema20, ema50 = calc_ema(closes, 20), calc_ema(closes, 50)
    atr = calc_atr(kl15_closed, 14)
    rsi = calc_rsi(kl15_closed, 14)
    if atr <= 0:
        return None, "no_data"

    prev_vol = [float(k["volume"]) for k in kl15_closed[-21:-1]]
    avg_vol = sum(prev_vol) / len(prev_vol) if prev_vol else 0.0
    vol_ratio = float(trig["volume"]) / avg_vol if avg_vol > 0 else 0.0
    c, o = float(trig["close"]), float(trig["open"])
    rng = float(trig["high"]) - float(trig["low"])
    long = direction == "BULLISH"

    if long:
        if not (c > ema20 > ema50 and c > o):
            return None, "no_pattern"
        rlo, rhi = RSI_LONG
        close_loc = (c - float(trig["low"])) / rng if rng > 0 else 0.0
        extension = (c - ema20) / atr
    else:
        if not (c < ema20 < ema50 and c < o):
            return None, "no_pattern"
        rlo, rhi = RSI_SHORT
        close_loc = (float(trig["high"]) - c) / rng if rng > 0 else 0.0
        extension = (ema20 - c) / atr

    gate_reasons = []
    if not (rlo <= rsi <= rhi):
        gate_reasons.append("rsi")
    if vol_ratio < VOL_MULT:
        gate_reasons.append("volume")
    if extension > MAX_EXT_ATR:
        gate_reasons.append("extended")
    if close_loc < CLOSE_LOC_MIN:
        gate_reasons.append("weak_close")
    diag.update({"rsi": rsi, "vol_ratio": vol_ratio, "atr": atr})
    if gate_reasons and not research_mode:
        return None, gate_reasons[0]

    sym_trend = (mtf_context or {}).get("symbol_1h") or sym_trend_fn()
    if sym_trend != direction:
        return None, "trend_mismatch"

    entry = price_fn()
    if not entry or entry <= 0:
        entry = c
    adverse = (entry - c) if long else (c - entry)
    if adverse > MAX_CHASE_ATR * atr:
        return None, "chase"
    if (long and entry <= ema20) or ((not long) and entry >= ema20):
        return None, "chase"

    if long:
        sl = min(float(trig["low"]), entry - STOP_ATR_MULT * atr)
        r_dist = entry - sl
    else:
        sl = max(float(trig["high"]), entry + STOP_ATR_MULT * atr)
        r_dist = sl - entry
    if r_dist <= 0 or r_dist > MAX_STOP_ATR * atr:
        return None, "stop_wide"

    sign = 1 if long else -1
    tps = [entry + sign * multiple * r_dist for multiple in TP_R]
    if target_ob:
        ob_target = order_block_target(target_ob, "LONG" if long else "SHORT")
        if ob_target is None or (long and ob_target <= tps[1]) or ((not long) and ob_target >= tps[1]):
            return None, "ob_target_invalid"
        tps[2] = ob_target

    sizing = compute_position_size(
        entry, sl, "LONG" if long else "SHORT",
        equity_usd=CAPITAL_USD, leverage=MAX_LEVERAGE,
    )
    if not sizing:
        return None, "bad_sizing"

    passed = max(0, 4 - len(gate_reasons))
    score = max(0, 100 - 25 * len(gate_reasons))
    setup = {
        "symbol": sym, "side": "LONG" if long else "SHORT",
        "entry": round(entry, 8), "sl": round(sl, 8),
        "tp1": round(tps[0], 8), "tp2": round(tps[1], 8), "tp3": round(tps[2], 8),
        "sizing": sizing, "trigger_time": trig["time"],
        "trigger_age_min": round((now - (trig["time"] + INTERVAL_MS["15m"])) / 60000.0, 1),
        "features": {
            "strategy_mode": "simple_4tf",
            "rsi": round(rsi, 1), "vol_ratio": round(vol_ratio, 2),
            "ext_atr": round(extension, 2), "atr_pct": round(atr / entry * 100, 3),
            "stop_pct": sizing["stop_pct"], "close_loc": round(close_loc, 2),
            "symbol_direction": direction, "sym_trend": sym_trend,
            "trend_4h": (mtf_context or {}).get("symbol_4h"),
            "trend_1h": (mtf_context or {}).get("symbol_1h"),
            "btc_trend_4h": (mtf_context or {}).get("btc_4h"),
            "btc_trend_1h": (mtf_context or {}).get("btc_1h"),
            "symbol_trend_4h": (mtf_context or {}).get("symbol_4h"),
            "symbol_trend_1h": (mtf_context or {}).get("symbol_1h"),
            "order_block_30m": target_ob,
            "tp3_source": "30m_order_block" if target_ob else "fixed_R_legacy",
            "confluence_score": score,
            "confirmation_count": passed,
            "available_confirmation_count": 4,
            "required_confirmation_count": 4,
            "gate_reasons": gate_reasons,
        },
    }
    if gate_reasons and not research_mode:
        return None, gate_reasons[0]
    return setup, gate_reasons[0] if gate_reasons else "ok"

def _close_remaining(pos: dict, px: float, reason: str, t_ms: int):
    sign = 1 if pos["side"] == "LONG" else -1
    d = abs(pos["entry"] - pos["initial_sl"])
    frac = pos["remaining"]
    r = frac * sign * (px - pos["entry"]) / d
    pos["legs"].append({"name": reason, "price": px, "frac": frac, "r": r})
    pos["realized_r"] += r
    pos["remaining"] = 0.0
    pos["closed"] = True
    pos["exit_price"] = px
    pos["exit_reason"] = reason
    pos["close_ms"] = t_ms
    fee_scale = pos["entry"] / d
    pos["fee_cost_r"] = ROUNDTRIP_FEE * fee_scale
    pos["slippage_cost_r"] = 2.0 * SLIPPAGE_RESERVE * fee_scale
    if pos.get("funding_history_complete"):
        pos["funding_reserve_r"] = 0.0
        pos["funding_source"] = "historical_xt"
        pos["funding_cost_r"] = float(pos.get("funding_cost_r", 0.0))
    else:
        pos["funding_reserve_r"] = FUNDING_RESERVE * fee_scale
        pos["funding_source"] = "configured_reserve"
        pos["funding_cost_r"] = pos["funding_reserve_r"]
    pos["fee_r"] = pos["fee_cost_r"] + pos["slippage_cost_r"] + pos["funding_cost_r"]
    pos["r_net"] = pos["realized_r"] - pos["fee_r"]
    pos["pnl_usd"] = pos["r_net"] * pos["risk_usd"]

def advance_position(pos: dict, candles: list) -> list:
    events = []
    if pos.get("closed"):
        return events
    long = pos["side"] == "LONG"
    sign = 1 if long else -1
    entry = pos["entry"]
    d = abs(entry - pos["initial_sl"])
    if d <= 0:
        return events

    def m(p):
        return sign * (p - entry) / d

    for c in candles:
        hi, lo, op = c["high"], c["low"], c["open"]
        if pos.get("funding_history_complete"):
            funding_events = pos.get("funding_records") or []
            funding_index = int(pos.get("funding_index", 0))
            while funding_index < len(funding_events) and funding_events[funding_index]["time"] <= c["time"]:
                event = funding_events[funding_index]
                if pos["open_ms"] < event["time"] <= c["time"]:
                    pos["funding_cost_r"] = float(pos.get("funding_cost_r", 0.0)) + (
                        sign * float(event["funding_rate"]) * op * pos["remaining"] / d
                    )
                funding_index += 1
            pos["funding_index"] = funding_index
        pos["mfe_r"] = max(pos["mfe_r"], m(hi if long else lo))
        pos["mae_r"] = min(pos["mae_r"], m(lo if long else hi))
        pos["last_price"] = c["close"]
        sl = pos["sl"]
        if (lo <= sl) if long else (hi >= sl):
            px = min(sl, op) if long else max(sl, op)
            reason = {"OPEN": "SL", "TP1_HIT": "BE_STOP", "TP2_HIT": "TP1_STOP"}[pos["stage"]]
            _close_remaining(pos, px, reason, c["time"])
            events.append({"type": "EXIT", "reason": reason, "price": px})
            return events
        while True:
            st = pos["stage"]
            if st == "OPEN":
                name, tp, frac, nxt = "TP1", pos["tp1"], TP_FRAC[0], "TP1_HIT"
            elif st == "TP1_HIT":
                name, tp, frac, nxt = "TP2", pos["tp2"], TP_FRAC[1], "TP2_HIT"
            else:
                name, tp, frac, nxt = "TP3", pos["tp3"], pos["remaining"], "DONE"
            if not ((hi >= tp) if long else (lo <= tp)):
                break
            if nxt == "DONE":
                _close_remaining(pos, tp, "TP3", c["time"])
                events.append({"type": "EXIT", "reason": "TP3", "price": tp})
                return events
            r_leg = frac * m(tp)
            pos["legs"].append({"name": name, "price": tp, "frac": frac, "r": r_leg})
            pos["realized_r"] += r_leg
            pos["remaining"] -= frac
            pos["stage"] = nxt
            if name == "TP1":
                pos["be_applied"] = True
                pos["sl"] = round(entry * (1 + sign * BE_OFFSET), 8)
            else:
                pos["sl"] = pos["tp1"]
            events.append({"type": "TP", "name": name, "price": tp, "leg_r": r_leg,
                           "frac": frac, "realized_r": pos["realized_r"],
                           "remaining": pos["remaining"], "new_sl": pos["sl"]})
    return events

def force_close(pos: dict, price: float, reason: str, t_ms: int) -> dict:
    _close_remaining(pos, price, reason, t_ms)
    return {"type": "EXIT", "reason": reason, "price": price}

def build_trade_record(pos: dict) -> dict:
    return {
        "id": pos["id"], "symbol": pos["symbol"], "side": pos["side"],
        "open_ms": pos["open_ms"], "close_ms": pos["close_ms"],
        "open_time": pos["open_time"], "close_time": tehran_str(pos["close_ms"]),
        "entry": pos["entry"], "initial_sl": pos["initial_sl"],
        "tp1": pos["tp1"], "tp2": pos["tp2"], "tp3": pos["tp3"],
        "exit_price": pos["exit_price"],
        "exit_reason": pos["exit_reason"],
        "legs": pos["legs"],
        "r_gross": round(pos["realized_r"], 4),
        "fee_r": round(pos["fee_r"], 4),
        "r_net": round(pos["r_net"], 4),
        "pnl_usd": round(pos["pnl_usd"], 2),
        "risk_usd": pos["risk_usd"],
        "leverage": pos["leverage"],
        "margin": pos["margin"],
        "hold_min": round((pos["close_ms"] - pos["open_ms"]) / 60000.0, 1),
        "mfe_r": round(pos["mfe_r"], 3),
        "mae_r": round(pos["mae_r"], 3),
        "features": pos.get("features", {}),
    }

def fetch_position_candles(pos: dict, now: int) -> list:
    cursor = max(int(pos["last_check_ms"]), int(pos["open_ms"]))
    gap = max(0, now - cursor)
    interval = "1m" if gap <= 4 * 3600_000 else "5m"
    iv = INTERVAL_MS[interval]
    # Start at the first full candle strictly after the persisted cursor and entry.
    expected = max(((cursor // iv) + 1) * iv, ((int(pos["open_ms"]) + iv - 1) // iv) * iv)
    limit = int(min(1000, max(4, gap // iv + 4)))
    kl = get_klines(pos["symbol"], interval, limit)
    by_time = {int(k["time"]): k for k in kl if int(k["time"]) + iv <= now}
    contiguous = []
    # Do not jump the cursor over a missing candle. A later run retries the gap.
    while expected in by_time:
        contiguous.append({**by_time[expected], "_interval_ms": iv})
        expected += iv
    return contiguous

def L(s) -> str:
    return f"⁦{s}⁩"

def sr(x: float) -> str:
    return L(f"{x:+.2f}R")

def sd(x: float) -> str:
    return L(f"{'+' if x >= 0 else '-'}${abs(x):,.2f}")

def side_icon(side):
    return "🟢 لانگ (LONG)" if side == "LONG" else "🔴 شورت (SHORT)"

def disp(sym: str) -> str:
    return L(sym.upper().replace("_", "/"))

def format_entry_signal(setup: dict, tid: str) -> str:
    s, f = setup["sizing"], setup["features"]
    long = setup["side"] == "LONG"
    head = "🟢 سیگنال خرید (لانگ)" if long else "🔴 سیگنال فروش (شورت)"
    lines = [
        f"⚡️ <b>{head}</b>",
        ("ℹ️ حد ضرر روزانه لمس شده؛ این سیگنال فقط به‌دلیل عبور از فیلتر کیفیت ثابت سیستم نمایش داده شده است." if setup.get("daily_limit_breached") else ""),
        f"🪙 <b>{disp(setup['symbol'])}</b>   🏷 {L(tid)}",
        "━━━━━━━━━━━━━━━━━━",
        f"📍 ورود: <code>{fmt_price(setup['entry'])}</code>",
        f"🛑 حد ضرر: <code>{fmt_price(setup['sl'])}</code>  ({L(str(s['stop_pct']) + '%')})",
        "",
        "🎯 <b>اهداف سود</b>",
        f"1️⃣ <code>{fmt_price(setup['tp1'])}</code>  ← {L('+1.2R')} | ۵۰٪ حجم را ببند، حد ضرر را روی ورود بگذار",
        f"2️⃣ <code>{fmt_price(setup['tp2'])}</code>  ← {L('+2.5R')} | ۲۵٪ حجم، حد ضرر روی هدف ۱",
        f"3️⃣ <code>{fmt_price(setup['tp3'])}</code>  ← {L('Order Block تایم ۳۰ دقیقه')} | ۲۵٪ باقی‌مانده، خروج کامل",
        "",
        "📐 <b>مدیریت سرمایه (Cross)</b>",
        f"مارجین تخمینی ${s['required_margin']} | Cross {s['safe_leverage']}x | زیان برآوردی تا SL ${s['risk_usd']} ({s['risk_pct_equity']}% Equity)",
        f"حالت اجرا: {TRADING_MODE} | سفارش واقعی توسط ربات ثبت نشده است.",
        f"فیلتر هم‌گرایی: {f.get('confirmation_count', 0)}/{f.get('available_confirmation_count', 0)} شاخص موجود (حداقل {f.get('required_confirmation_count', MIN_CORE_CONFIRMATIONS)}) و امتیاز حداقل {MIN_CONFLUENCE_SCORE}/100 | سقف اهرم محاسباتی {MAX_LEVERAGE}x.",
        "⚠️ بک‌تست ۹۰روزه XT فعلاً بازده خالص مثبت را تأیید نکرده است؛ درجه A/A+ فقط هم‌گرایی تکنیکال است، نه احتمال برد یا تضمین سود. سفارش واقعی غیرفعال است.",
        f"🧭 روند ۴H/۱H: {f.get('trend_4h', 'legacy')} / {f.get('trend_1h', 'legacy')} | نماد: {f.get('symbol_trend_4h', 'legacy')} / {f.get('symbol_trend_1h', 'legacy')}",
        f"🏅 درجه هم‌گرایی تکنیکال: {signal_grade(f)} | امتیاز: {f.get('confluence_score', 0)}/100",
        f"🧩 تأییدیه‌های معتبر: {f.get('confirmation_count', 0)}/{f.get('available_confirmation_count', 0)} | حداقل لازم: {f.get('required_confirmation_count', MIN_CORE_CONFIRMATIONS)} | اولویت: {setup.get('selection_rank', 1)} از {setup.get('selection_total', 1)}",
        (f"🅱️ پلن B: {disp(setup['plan_b']['symbol'])} {setup['plan_b']['side']} | امتیاز {setup['plan_b']['score']}/100 | تأییدیه {setup['plan_b']['confirmations']}/9 | سن سیگنال {setup['plan_b']['age_min']} دقیقه. فقط اگر پلن A دیگر قابل ورود نبود و این گزینه هنوز تازه و بدون Chase بود دوباره بررسی شود." if setup.get('plan_b') else "🅱️ پلن B: گزینه جایگزین هم‌زمانی وجود ندارد؛ منتظر سیگنال تازه بمان."),
        "",
        f"🔬 RSI {L(f['rsi'])} | حجم {L(str(f['vol_ratio']) + 'x')} | فاصله از EMA20: {L(str(f['ext_atr']) + ' ATR')}",
        "━━━━━━━━━━━━━━━━━━",
        "🔔 تا بسته‌شدن معامله، هر مرحله همین‌جا اعلام می‌شود.",
        "🆔 @crypto_digest_ir",
    ]
    return "\n".join(lines)

def format_tp_update(pos: dict, ev: dict) -> str:
    pnl = ev["leg_r"] * pos["risk_usd"]
    nm = ev["name"]
    num = "1️⃣" if nm == "TP1" else "2️⃣"
    todo = ["۵۰٪ از حجم را ببند.", "حد ضرر را روی نقطه‌ی ورود بگذار (معامله ریسک‌فری می‌شود)."] if nm == "TP1" else \
        ["۲۵٪ دیگر را ببند.", "حد ضرر را روی هدف ۱ بگذار (سود قفل می‌شود)."]
    lines = [
        f"🎯 <b>هدف {num} رسید</b>  {disp(pos['symbol'])}  🏷 {L(pos['id'])}",
        f"{side_icon(pos['side'])}",
        "━━━━━━━━━━━━━━━━━━",
        f"📍 ورود <code>{fmt_price(pos['entry'])}</code>  ←  هدف <code>{fmt_price(ev['price'])}</code>",
        f"💰 سود این بخش: <b>{sd(pnl)}</b> ({sr(ev['leg_r'])})",
        f"🔒 سود قفل‌شده تا الان: <b>{sr(ev['realized_r'])}</b>",
        f"📦 حجم باقی‌مانده: {L(str(int(round(ev['remaining'] * 100))) + '%')}",
        "",
        "✅ <b>کارهای لازم:</b>",
        f"• {todo[0]}",
        f"• {todo[1]}",
        f"• حد ضرر جدید: <code>{fmt_price(ev['new_sl'])}</code>",
        "━━━━━━━━━━━━━━━━━━",
        "🆔 @crypto_digest_ir",
    ]
    return "\n".join(lines)

EXIT_TITLES = {
    "TP3": ("🏆", "هدف ۳ رسید؛ معامله کامل بسته شد"),
    "SL": ("🛑", "حد ضرر فعال شد"),
    "BE_STOP": ("🟡", "خروج در نقطه ورود (بعد از هدف ۱)"),
    "TP1_STOP": ("🟢", "خروج با حد ضرر متحرک (سود قفل‌شده)"),
    "TIME_EXIT": ("⏰", "خروج زمانی (سقف نگهداری)"),
}
LEG_FA = {"TP1": "هدف ۱", "TP2": "هدف ۲", "TP3": "هدف ۳", "SL": "حد ضرر", "BE_STOP": "خروج ورود",
          "TP1_STOP": "خروج روی هدف ۱", "TIME_EXIT": "خروج زمانی"}

def format_exit_signal(pos: dict) -> str:
    icon, title = EXIT_TITLES.get(pos["exit_reason"], ("ℹ️", "معامله بسته شد"))
    win = pos["r_net"] > 0.1
    loss = pos["r_net"] < -0.1
    verdict = "✅ سودده" if win else ("❌ ضررده" if loss else "⚪️ تقریباً سربه‌سر")
    roi = pos["pnl_usd"] / pos["margin"] * 100 if pos.get("margin") else 0.0
    hours = (pos["close_ms"] - pos["open_ms"]) / 3600000.0
    legs = [f"{LEG_FA.get(l['name'], l['name'])} {int(round(l['frac'] * 100))}٪ ← {sr(l['r'])}" for l in pos["legs"]]
    lines = [
        f"{icon} <b>{title}</b>",
        f"{disp(pos['symbol'])}  🏷 {L(pos['id'])}  |  {side_icon(pos['side'])}",
        "━━━━━━━━━━━━━━━━━━",
        f"📍 ورود <code>{fmt_price(pos['entry'])}</code>  ←  خروج <code>{fmt_price(pos['exit_price'])}</code>",
        f"{verdict}: <b>{sd(pos['pnl_usd'])}</b>  ({sr(pos['r_net'])})",
        f"📊 بازده روی مارجین: {L(format(roi, '+.0f') + '%')}",
        "",
        "🧮 <b>جزئیات:</b>",
        *[f"• {x}" for x in legs],
        f"• کارمزد: {sr(-pos['fee_r'])}",
        "",
        f"📈 بیشترین سود شناور: {sr(pos['mfe_r'])} | بیشترین افت: {sr(pos['mae_r'])}",
        f"⌛ مدت: {L(format(hours, '.1f'))} ساعت",
        "━━━━━━━━━━━━━━━━━━",
        "🆔 @crypto_digest_ir",
    ]
    return "\n".join(lines)

def format_flip_warning(pos: dict, btc_trend: str, cur_r: float) -> str:
    fa_t = "صعودی" if btc_trend == "BULLISH" else "نزولی"
    return "\n".join([
        f"⚠️ <b>هشدار: روند بیت‌کوین برگشت</b>  {disp(pos['symbol'])}  🏷 {L(pos['id'])}",
        f"روند ۱ساعته‌ی بیت‌کوین {fa_t} شد و برخلاف پوزیشن {side_icon(pos['side'])} است.",
        f"وضعیت فعلی: {sr(cur_r)} | حد ضرر فعلی: <code>{fmt_price(pos['sl'])}</code>",
        "تصمیم با توست: طبق برنامه نگه دار یا ریسک را دستی کم کن. (ربات خودکار نمی‌بندد.)",
        "🆔 @crypto_digest_ir",
    ])

def format_active_radar(positions: dict, live_prices: dict, btc_trend: str) -> list:
    """Build a compact Persian status report for currently open positions."""
    trend = (
        "🟢 صعودی" if btc_trend == "BULLISH"
        else "🔴 نزولی" if btc_trend == "BEARISH"
        else "⚪️ خنثی"
    )
    total_result = 0.0
    for sym, pos in positions.items():
        price = float(live_prices.get(sym) or pos.get("last_price") or pos["entry"])
        total_result += r_of(pos, price) * pos["remaining"] + pos["realized_r"]

    items = list(positions.items())
    messages = []
    chunk_size = 5
    stage_labels = {
        "OPEN": "در انتظار هدف ۱",
        "TP1_HIT": "هدف ۱ زده شد",
        "TP2_HIT": "هدف ۲ زده شد",
    }

    for offset in range(0, len(items), chunk_size):
        chunk = items[offset:offset + chunk_size]
        lines = [
            "📡 <b>پوزیشن‌های باز</b>",
            f"روند ۱ساعته بیت‌کوین: {trend}",
            f"تعداد پوزیشن‌ها: {L(len(items))}",
            "━━━━━━━━━━━━━━━━━━",
        ]
        for sym, pos in chunk:
            price = float(live_prices.get(sym) or pos.get("last_price") or pos["entry"])
            result_r = r_of(pos, price) * pos["remaining"] + pos["realized_r"]
            positive = result_r >= 0
            side = "لانگ" if pos["side"] == "LONG" else "شورت"
            stage = stage_labels.get(pos.get("stage"), "در حال مدیریت")
            lines.extend([
                f"{'🟢' if positive else '🔴'} <b>{disp(sym)}</b> | {side} | شناسه: {L(pos['id'])}",
                f"ورود: <code>{fmt_price(pos['entry'])}</code> | قیمت فعلی: <code>{fmt_price(price)}</code>",
                f"حد ضرر: <code>{fmt_price(pos['sl'])}</code>",
                f"وضعیت: {stage} | نتیجه: <b>{sr(result_r)}</b>",
                "",
            ])

        if offset + chunk_size >= len(items):
            lines.extend([
                f"📊 <b>مجموع نتیجه پوزیشن‌ها: {sr(total_result)}</b>",
                "━━━━━━━━━━━━━━━━━━",
                "🆔 @crypto_digest_ir",
            ])
        else:
            lines.append("ادامه وضعیت در پیام بعدی")
        messages.append("\n".join(lines))
    return messages

def format_flat_radar(btc_price: float, btc_trend: str, news_status: str, diag_counts: dict,
                      paused: str = "") -> str:
    te = "🟢 صعودی" if btc_trend == "BULLISH" else ("🔴 نزولی" if btc_trend == "BEARISH" else "⚪️ رِنج/خنثی")
    ne = "🟢 عادی" if "Clear" in str(news_status) else f"🔴 فعال ({esc(news_status)})"
    lines = ["📡 <b>رادار بازار</b> (بدون پوزیشن باز)", "━━━━━━━━━━━━━━━━━━",
             f"روند ۱ساعته بیت‌کوین: {te}",
             f"قیمت بیت‌کوین: {L('$' + format(btc_price, ',.1f'))}" if btc_price > 0 else "قیمت بیت‌کوین: نامشخص",
             f"اخبار مهم دلار: {ne}", f"تعداد ارزهای تحت پایش: {L(len(SYMBOLS))}"]
    if paused:
        lines.append(f"⏸ ورود جدید متوقف است: {paused}")
    if diag_counts:
        lines += ["", "🔎 <b>چرا سیگنالی نیامد (آخرین اسکن):</b>"]
        for k, v in sorted(diag_counts.items(), key=lambda x: -x[1])[:6]:
            lines.append(f"• {REASONS_FA.get(k, k)}: {L(v)}")
    lines += ["━━━━━━━━━━━━━━━━━━", "🆔 @crypto_digest_ir"]
    return "\n".join(lines)

def manage_positions(positions: dict, state: dict, btc_trend: str, live_prices: dict) -> bool:
    changed = False
    now = now_ms()
    items = list(positions.items())

    def fetch(item):
        sym, pos = item
        return sym, fetch_position_candles(pos, now), get_live_price(sym)

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        fetched = list(ex.map(fetch, items))

    for sym, candles, live in fetched:
        pos = positions[sym]
        if live and live > 0:
            live_prices[sym] = live
            if now > pos["open_ms"]:
                candles = candles + [{"time": now, "open": live, "high": live, "low": live, "close": live, "volume": 0}]
        events = advance_position(pos, candles)
        # Advance only to the end of the latest fully processed exchange candle.
        # If the API returned no completed candles, leave the cursor untouched so
        # the next run retries the missing interval instead of silently skipping it.
        completed = [k for k in candles if k.get("_interval_ms")]
        if completed:
            processed_until = max(k["time"] + k["_interval_ms"] for k in completed)
            pos["last_check_ms"] = max(int(pos.get("last_check_ms", 0)), processed_until)
            changed = True
        if events:
            changed = True
        if not pos.get("closed") and live and live > 0 and (now - pos["open_ms"]) > MAX_HOLD_HOURS * 3600_000:
            events.append(force_close(pos, live, "TIME_EXIT", now))
        for ev in events:
            if ev["type"] == "TP":
                notify(format_tp_update(pos, ev), state)
        if pos.get("closed"):
            notify(format_exit_signal(pos), state)
            append_history(build_trade_record(pos))
            mins = COOLDOWN_AFTER_SL_MIN if pos["exit_reason"] == "SL" else COOLDOWN_AFTER_OTHER_MIN
            state["cooldowns"][sym] = now + mins * 60_000
            changed = True
        elif not pos["warned_flip"] and btc_trend in ("BULLISH", "BEARISH") and \
                ((btc_trend == "BULLISH") != (pos["side"] == "LONG")):
            px = live or pos["last_price"]
            notify(format_flip_warning(pos, btc_trend, r_of(pos, px)), state)
            pos["warned_flip"] = True
            changed = True
    for sym in [s for s, p in positions.items() if p.get("closed")]:
        del positions[sym]
    return changed

def rank_setup_candidates(setups: list) -> list:
    """Rank eligible entries only; rejected candidates must never leak into Plan B."""
    ranked = sorted(setups, key=lambda s: (
        s["features"].get("confluence_score", 0),
        s["features"].get("confirmation_count", 0),
        s["features"].get("vol_ratio", 0),
        -s.get("trigger_age_min", 999),
        -s["features"].get("stop_pct", 100),
    ), reverse=True)
    eligible = [setup for setup in ranked if setup.get("display_eligible", True)]
    for setup in ranked:
        setup["selection_rank"] = None
        setup["selection_total"] = len(eligible)
        setup["plan_b"] = None
    for rank, setup in enumerate(eligible, start=1):
        setup["selection_rank"] = rank
    if len(eligible) > 1:
        backup = eligible[1]
        eligible[0]["plan_b"] = {
            "symbol": backup["symbol"], "side": backup["side"],
            "score": backup["features"].get("confluence_score", 0),
            "confirmations": backup["features"].get("confirmation_count", 0),
            "age_min": backup.get("trigger_age_min", 0),
        }
    return ranked

def count_full_risk_positions(positions: dict) -> int:
    """Count active positions that have not reached TP1 and still carry full risk."""
    return sum(
        1 for pos in positions.values()
        if isinstance(pos, dict) and not pos.get("closed")
        and pos.get("stage", "OPEN") == "OPEN"
    )


def entry_capacity(positions: dict, pending_approvals: dict = None,
                   exclude_reservation_id: str = None) -> dict:
    """Count tracked positions plus approved manual-entry reservations."""
    total_open = sum(
        1 for pos in positions.values()
        if isinstance(pos, dict) and not pos.get("closed")
    )
    full_risk = count_full_risk_positions(positions)
    now = now_ms()
    reservations = []
    for signal_id, pending in (pending_approvals or {}).items():
        if signal_id == exclude_reservation_id or not isinstance(pending, dict):
            continue
        if pending.get("status") != "approved":
            continue
        if now > int(pending.get("expires_at_ms", 0) or 0):
            continue
        symbol = str(pending.get("symbol", "")).lower()
        if symbol and symbol not in positions:
            reservations.append(symbol)
    total_open += len(reservations)
    full_risk += len(reservations)
    free_position_slots = max(0, MAX_OPEN_POSITIONS - total_open)
    free_full_risk_slots = max(0, MAX_FULL_RISK_POSITIONS - full_risk)
    slots = min(MAX_NEW_PER_RUN, free_position_slots, free_full_risk_slots)
    return {
        "total_open": total_open,
        "full_risk": full_risk,
        "pending_reservations": len(reservations),
        "free_position_slots": free_position_slots,
        "free_full_risk_slots": free_full_risk_slots,
        "entry_slots": max(0, slots),
    }


def available_entry_slots(positions: dict, pending_approvals: dict = None) -> int:
    """Backward-compatible convenience wrapper for capacity checks."""
    return entry_capacity(positions, pending_approvals)["entry_slots"]


def is_exceptional_candidate(setup: dict) -> bool:
    """A high-confluence watch threshold; never grants permission to enter."""
    features = setup.get("features", {}) if isinstance(setup, dict) else {}
    try:
        score = float(features.get("confluence_score", 0) or 0)
        confirmations = int(features.get("confirmation_count", 0) or 0)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(score) and score >= 80 and confirmations >= 6


def format_watch_candidate(setup: dict, pause_reason: str) -> str:
    """Format a non-executable discovery alert; human approval is always required."""
    features = setup.get("features", {})
    side = "لانگ" if str(setup.get("side", "")).upper() == "LONG" else "شورت"
    return "\n".join([
        "🔔 <b>فرصت معاملاتی شناسایی شد — هشدار رصد</b>",
        "⏳ <b>هنوز هیچ ورودی انجام نشده است؛ ورود فقط پس از تأیید انسانی مجاز است.</b>",
        f"🪙 <b>{disp(str(setup.get('symbol', 'UNKNOWN')))}</b> | جهت: {side}",
        "━━━━━━━━━━━━━━━━━━",
        f"📍 ورود مرجع: <code>{fmt_price(setup['entry'])}</code>",
        f"🛑 حد ضرر تحلیلی: <code>{fmt_price(setup['sl'])}</code>",
        f"🎯 اهداف تحلیلی: <code>{fmt_price(setup['tp1'])}</code> / <code>{fmt_price(setup['tp2'])}</code> / <code>{fmt_price(setup['tp3'])}</code>",
        f"⭐ امتیاز هم‌گرایی: <b>{features.get('confluence_score', 0)}/100</b> | تأییدیه‌ها: <b>{features.get('confirmation_count', 0)}</b>",
        f"⏸ علت توقف ورود: {esc(pause_reason or 'قفل مدیریت ریسک')}",
        "این پیام صرفاً برای پایش است؛ نه توصیهٔ ورود، نه ثبت سفارش و نه ایجاد پوزیشن.",
        "━━━━━━━━━━━━━━━━━━",
        "🆔 @crypto_digest_ir",
    ])



def send_watch_candidates(candidates: list, state: dict, pause_reason: str) -> int:
    """Retry delivery for qualified watch candidates; never creates entry intent."""
    sent = state.setdefault("last_watch_alert", {})
    delivered = 0
    for setup in candidates:
        symbol = str(setup.get("symbol") or "").lower()
        trigger = str(int(setup.get("trigger_time", 0) or 0))
        if not symbol or not trigger or sent.get(symbol) == trigger:
            continue
        if tg_send(format_watch_candidate(setup, pause_reason)):
            sent[symbol] = trigger
            delivered += 1
            print(f"[WATCH-ONLY] {symbol} trigger={trigger} delivered=True")
        else:
            print(f"[WARN] watch-only alert for {symbol} not delivered; retry next scan")
    return delivered


def empty_scan_report() -> dict:
    """Per-run scan facts; counts are populated only by completed scanner work."""
    return {"discovered": 0, "checked": 0, "rejected": 0, "qualified": 0,
            "cooldown": 0, "skipped_reason": "", "best": [], "symbol_trends": []}


def accumulate_scan_report(state: dict, report: dict) -> dict:
    """Accumulate real scan results until a periodic Telegram report is delivered."""
    window = state.setdefault("scan_report_window", {
        "cycles": 0, "discovered": 0, "checked": 0, "rejected": 0,
        "qualified": 0, "cooldown": 0, "skipped": {}, "best": [], "symbol_trends": [],
    })
    window["cycles"] = int(window.get("cycles", 0)) + 1
    for key in ("discovered", "checked", "rejected", "qualified", "cooldown"):
        window[key] = int(window.get(key, 0)) + int(report.get(key, 0) or 0)
    reason = str(report.get("skipped_reason") or "")
    if reason:
        skipped = window.setdefault("skipped", {})
        skipped[reason] = int(skipped.get(reason, 0)) + 1
    candidates = {x.get("symbol"): x for x in window.get("best", []) if x.get("symbol")}
    for item in report.get("best", []):
        if item.get("symbol"):
            candidates[item["symbol"]] = item
    window["best"] = sorted(
        candidates.values(),
        key=lambda x: (int(x.get("score", 0)), int(x.get("confirmations", 0))),
        reverse=True,
    )[:3]
    trends = {x.get("symbol"): x for x in window.get("symbol_trends", []) if x.get("symbol")}
    for item in report.get("symbol_trends", []):
        if item.get("symbol"):
            trends[item["symbol"]] = item
    window["symbol_trends"] = [trends[key] for key in sorted(trends)]
    return window


def format_scan_report(report: dict) -> str:
    """Readable Persian radar digest grouped by each symbol's independent 4H trend."""
    rows = [x for x in (report.get("symbol_trends") or []) if isinstance(x, dict)]
    labels = {"BULLISH": "صعودی", "BEARISH": "نزولی", "NEUTRAL": "خنثی", "UNKNOWN": "نامشخص"}
    icons = {"BULLISH": "🟢", "BEARISH": "🔴", "NEUTRAL": "⚪️", "UNKNOWN": "⚫️"}
    groups = [
        ("BULLISH", "روند ۴ساعته صعودی"),
        ("BEARISH", "روند ۴ساعته نزولی"),
        ("NEUTRAL", "روند ۴ساعته خنثی"),
        ("UNKNOWN", "داده ناکافی"),
    ]
    aligned = sum(1 for row in rows if row.get("trend_4h") in {"BULLISH", "BEARISH"} and row.get("trend_4h") == row.get("trend_1h"))
    mismatch = sum(1 for row in rows if row.get("trend_4h") in {"BULLISH", "BEARISH"} and row.get("trend_1h") in {"BULLISH", "BEARISH"} and row.get("trend_4h") != row.get("trend_1h"))
    lines = [
        "🧭 <b>گزارش رصد مستقل ارزها</b>",
        f"🔎 شناسایی‌شده: <b>{int(report.get('discovered', 0))}</b> | 🧪 بررسی‌شده: <b>{int(report.get('checked', 0))}</b>",
        f"⭐ فرصت واجد شرایط: <b>{int(report.get('qualified', 0))}</b> | ⛔ فیلترشده: <b>{int(report.get('rejected', 0))}</b>",
        f"🧩 هم‌جهت ۴H/۱H: <b>{aligned}</b> | ↔️ ناهمسو: <b>{mismatch}</b>",
    ]
    if int(report.get("cycles", 0)) > 1:
        lines.append(f"🔁 چرخه‌های تجمیع‌شده: <b>{int(report.get('cycles', 0))}</b>")
    if int(report.get("cooldown", 0)):
        lines.append(f"⏳ کول‌داون: <b>{int(report.get('cooldown', 0))}</b>")
    skipped = report.get("skipped") or {}
    if skipped:
        reason, count = max(skipped.items(), key=lambda x: x[1])
        lines.append(f"⏸ چرخه‌های متوقف‌شده: {esc(reason)} ({int(count)})")
    for trend, heading in groups:
        members = [row for row in rows if row.get("trend_4h", "UNKNOWN") == trend]
        if not members:
            continue
        lines.extend(["", f"{icons[trend]} <b>{heading} ({len(members)})</b>"])
        for item in sorted(members, key=lambda x: str(x.get("symbol", ""))):
            t4_key, t1_key = item.get("trend_4h", "UNKNOWN"), item.get("trend_1h", "UNKNOWN")
            agreement = "✅ هم‌جهت" if t4_key == t1_key and t4_key in {"BULLISH", "BEARISH"} else (
                "⚠️ ناهمسو" if t4_key in {"BULLISH", "BEARISH"} and t1_key in {"BULLISH", "BEARISH"} else "➖ بدون جهت مشترک"
            )
            lines.append(
                f"• <b>{disp(str(item.get('symbol', '')))}</b>  {agreement}\n"
                f"   ۴H {icons.get(t4_key, '⚫️')} {labels.get(t4_key, 'نامشخص')} | "
                f"۱H {icons.get(t1_key, '⚫️')} {labels.get(t1_key, 'نامشخص')}\n"
                f"   وضعیت: {esc(item.get('status') or 'بررسی شد')}"
            )
    best = report.get("best") or []
    lines.extend(["", "🏆 <b>بهترین فرصت‌های این بازه</b>"])
    if best:
        for index, item in enumerate(best[:3], 1):
            side = "لانگ" if item.get("side") == "LONG" else "شورت"
            lines.append(f"{index}) <b>{disp(str(item.get('symbol', '')))}</b> | {side} | امتیاز {int(item.get('score', 0))}/100 | تأییدیه {int(item.get('confirmations', 0))}")
    else:
        lines.append("در این بازه فرصت واجد شرایطی پیدا نشد.")
    lines.extend(["", "<i>این گزارش فقط وضعیت رصد است؛ ورود واقعی همچنان به تأیید انسانی نیاز دارد.</i>", "🆔 @crypto_digest_ir"])
    return "\n".join(lines)


def split_telegram_report(text: str, max_chars: int = 2800) -> list:
    """Split long multi-symbol radar reports into Telegram-safe messages."""
    chunks, current = [], ""
    for line in str(text).splitlines():
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > max_chars and current:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks or [""]


def _duration_percentile_ms(samples: list, percentile: float) -> float:
    """Nearest-rank duration percentile for bounded scan telemetry."""
    values = sorted(float(value) for value in samples if value is not None)
    if not values:
        return 0.0
    rank = max(1, min(len(values), math.ceil((max(0.0, min(100.0, percentile)) / 100.0) * len(values))))
    return round(values[rank - 1], 2)


def scan_for_entries(
    positions: dict,
    state: dict,
    btc_trend: str,
    can_persist: bool,
    diag_counts: dict,
    daily_locked: bool = False,
    allow_entries: bool = True,
    pause_reason: str = "",
    watch_alerts_enabled: bool = False,
    btc_trend_4h: str = None,
    scan_report: dict = None,
) -> bool:
    scan_started = time.perf_counter()
    now = now_ms()
    scan_report = scan_report if scan_report is not None else empty_scan_report()
    universe_started = time.perf_counter()
    focus_symbols = get_liquid_symbols(MAX_SCAN_SYMBOLS)
    universe_elapsed_ms = (time.perf_counter() - universe_started) * 1000.0
    scan_report["discovered"] = len(focus_symbols)
    print(f"[SCAN-TIMING] phase=universe elapsed_ms={universe_elapsed_ms:.2f} discovered={len(focus_symbols)}")
    # Every universe symbol gets an independent 1H/4H trend check every cycle.
    # Open positions and cooldowns suppress entries, never trend visibility.
    cand = list(focus_symbols)
    cooldown_symbols = {sym for sym in cand if state["cooldowns"].get(sym, 0) > now}

    def work(sym):
        try:
            # Fetch higher timeframes first. Only aligned symbols need lower-timeframe entry data.
            is_open = sym in positions
            is_cooldown = sym in cooldown_symbols
            kl1h = closed_only(get_klines(sym, "1h", 80), "1h", now)
            kl4h = closed_only(get_klines(sym, "4h", 80), "4h", now)
            valid_1h, reason_1h = validate_closed_candles(kl1h, "1h", now)
            valid_4h, reason_4h = validate_closed_candles(kl4h, "4h", now)
            if not valid_1h or not valid_4h:
                reason = reason_1h if not valid_1h else reason_4h
                return sym, None, reason, [], {
                    "symbol": sym, "trend_1h": "UNKNOWN", "trend_4h": "UNKNOWN",
                    "status": "داده نامعتبر/قدیمی",
                }
            symbol_1h, symbol_4h = symbol_trends_from_closed_candles(kl1h, kl4h)
            trend_row = {"symbol": sym, "trend_1h": symbol_1h, "trend_4h": symbol_4h, "status": "در حال بررسی"}
            unknown_trend = symbol_1h == "UNKNOWN" or symbol_4h == "UNKNOWN"
            if is_open:
                trend_row["status"] = "پوزیشن باز" if not unknown_trend else "پوزیشن باز؛ داده ناکافی"
                return sym, None, "position_open", [], trend_row
            if is_cooldown:
                trend_row["status"] = "کول‌داون" if not unknown_trend else "کول‌داون؛ داده ناکافی"
                return sym, None, "cooldown", [], trend_row
            if unknown_trend:
                trend_row["status"] = "داده ناکافی"
                return sym, None, "no_data", [], trend_row
            symbol_direction = aligned_direction(symbol_4h, symbol_1h)
            if not symbol_direction:
                trend_row["status"] = "روندها ناهمسو"
                return sym, None, "trend_mismatch", [], trend_row
            kl = closed_only(get_klines(sym, "15m", 100), "15m", now)
            kl30 = closed_only(get_klines(sym, "30m", 80), "30m", now)
            valid_15m, reason_15m = validate_closed_candles(kl, "15m", now)
            valid_30m, reason_30m = validate_closed_candles(kl30, "30m", now)
            if not valid_15m or not valid_30m:
                reason = reason_15m if not valid_15m else reason_30m
                trend_row["status"] = "داده نامعتبر/قدیمی"
                return sym, None, reason, [], trend_row
            side = "LONG" if symbol_direction == "BULLISH" else "SHORT"
            ob = opposing_order_block(kl30, side) if len(kl30) >= 40 else None
            mtf_context = {
                "btc_4h": btc_trend_4h, "btc_1h": btc_trend,
                "symbol_4h": symbol_4h, "symbol_1h": symbol_1h,
                "order_block_30m": ob,
            }
            setup, reason = evaluate_setup(
                sym, kl, symbol_direction, lambda: get_live_price(sym),
                lambda: symbol_1h, now, research_mode=False, mtf_context=mtf_context,
            )
            if unknown_trend and not setup:
                reason = "no_data"
            elif not unknown_trend:
                trend_row["status"] = "فرصت بالقوه" if setup else (
                    "روندها ناهمسو" if reason == "trend_mismatch" else "فیلتر شد"
                )
            return sym, setup, reason, kl, trend_row
        except Exception as exc:
            print(f"[ERROR] scan {sym}: {type(exc).__name__}")
            return sym, None, "no_data", [], {
                "symbol": sym, "trend_1h": "UNKNOWN", "trend_4h": "UNKNOWN", "status": "خطای داده",
            }

    results = []
    watch_sent = state.setdefault("last_watch_alert", {})
    watch_candidates = []
    immediate_delivered = 0
    approval_sent_symbols = set()
    # Load open-position return windows before scanning candidates so correlation
    # checks are available without waiting for every universe symbol.
    market_series = {}
    if positions:
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            active_rows = list(ex.map(
                lambda sym: (sym, closed_only(get_klines(sym, "15m", 100), "15m", now)),
                list(positions.keys()),
            ))
        for active_symbol, active_kl in active_rows:
            if active_kl:
                market_series[active_symbol] = active_kl[-(CORRELATION_LOOKBACK + 1):]

    # Reserve available capacity once; only this coordinator thread mutates state.
    initial_capacity = entry_capacity(positions, state.get("pending_approvals"))
    entries_allowed_now = bool(allow_entries) and not bool(daily_locked)
    fast_slots = initial_capacity["entry_slots"] if entries_allowed_now else 0
    pending_approvals = state.setdefault("pending_approvals", {})

    symbol_durations_ms = []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        future_to_symbol = {}
        future_started_at = {}
        for sym in cand:
            future = ex.submit(work, sym)
            future_to_symbol[future] = sym
            future_started_at[future] = time.perf_counter()
        for future in as_completed(future_to_symbol):
            result = future.result()
            symbol_durations_ms.append((time.perf_counter() - future_started_at[future]) * 1000.0)
            results.append(result)
            sym, setup, reason, kl, trend_row = result
            if kl:
                market_series[sym] = kl[-(CORRELATION_LOOKBACK + 1):]
            if not (can_persist and setup):
                continue
            trigger_time = int(setup.get("trigger_time", 0) or 0)
            trigger = str(trigger_time)
            if not trigger or state.get("last_signal", {}).get(sym) == trigger_time:
                continue
            features = setup.setdefault("features", {})
            setup["grade"] = signal_grade(features)
            blocked, detail = correlated_with_open_positions(setup, positions, market_series)
            features["correlation_blocked"] = bool(blocked)
            features["correlation_with"] = detail
            quality_ok = is_high_quality_signal(features)
            setup["watch_eligible"] = quality_ok
            setup["entry_eligible"] = quality_ok and not blocked
            setup["display_eligible"] = setup["entry_eligible"]

            can_send_approval_now = (
                quality_ok and not blocked and entries_allowed_now and fast_slots > 0
                and bool(BOT_TOKEN) and bool(CHANNEL_ID)
                and state.get("telegram_updates_ready") is True
            )
            if can_send_approval_now:
                tid = f"T{now}-{int(state.get('counter', 0)) + 1}-{sym.split('_')[0].upper()}"
                expiry = min(now + MAX_SIGNAL_AGE_MS, trigger_time + MAX_SIGNAL_AGE_MS)
                record = {
                    "signal_id": tid, "symbol": sym, "trigger_time": trigger_time,
                    "created_at_ms": now, "expires_at_ms": expiry, "status": "pending",
                    "setup": setup, "approval_notice_sent": False,
                }
                dispatch_started = time.perf_counter()
                delivered = tg_send(format_approval_request(setup, tid), reply_markup=get_approval_keyboard(tid))
                dispatch_elapsed_ms = (time.perf_counter() - dispatch_started) * 1000.0
                trigger_age_ms = max(0, now_ms() - trigger_time)
                print(
                    f"[ALERT-LATENCY] kind=approval symbol={sym} "
                    f"trigger_age_ms={trigger_age_ms} dispatch_ms={dispatch_elapsed_ms:.2f} delivered={delivered}"
                )
                if delivered:
                    pending_approvals[tid] = record
                    state["counter"] = int(state.get("counter", 0)) + 1
                    state.setdefault("last_signal", {})[sym] = trigger_time
                    fast_slots -= 1
                    approval_sent_symbols.add(sym)
                    setup["_approval_sent"] = True
                    immediate_delivered += 1
                    print(f"[FAST-APPROVAL] {sym} approval_sent signal_id={tid} trigger={trigger}")
                    continue
                print(f"[WARN] immediate approval request for {sym} failed; watch fallback queued")

            if quality_ok and watch_sent.get(sym) != trigger:
                if blocked:
                    watch_reason = f"ریسک همبستگی با {(detail[0] if detail else 'پوزیشن باز')}؛ فقط رصد."
                elif not entries_allowed_now:
                    watch_reason = pause_reason or "محدودیت ریسک فعال است؛ ورود جدید متوقف است."
                elif fast_slots <= 0:
                    watch_reason = "ظرفیت ورود تکمیل است؛ این پیام فقط هشدار رصد است."
                elif not state.get("telegram_updates_ready"):
                    watch_reason = "وضعیت دریافت تأیید تلگرام آماده نیست؛ فقط هشدار رصد."
                else:
                    watch_reason = "فرصت تازه شناسایی شد؛ ورود فقط پس از دریافت و تأیید درخواست مجاز است."
                dispatch_started = time.perf_counter()
                delivered = tg_send(format_watch_candidate(setup, watch_reason))
                dispatch_elapsed_ms = (time.perf_counter() - dispatch_started) * 1000.0
                trigger_age_ms = max(0, now_ms() - trigger_time)
                print(
                    f"[ALERT-LATENCY] kind=watch symbol={sym} "
                    f"trigger_age_ms={trigger_age_ms} dispatch_ms={dispatch_elapsed_ms:.2f} delivered={delivered}"
                )
                if delivered:
                    watch_sent[sym] = trigger
                    immediate_delivered += 1
                    setup["_watch_sent"] = True
                    print(f"[WATCH-ONLY] {sym} trigger={trigger} delivered=True")
                else:
                    watch_candidates.append(setup)
                    print(f"[WARN] immediate watch alert for {sym} failed; final retry queued")
    trend_rows = [row for _, _, _, _, row in results]
    scan_report["symbol_trends"] = trend_rows
    scan_report["checked"] = sum(
        1 for row in trend_rows
        if row.get("trend_1h") != "UNKNOWN" and row.get("trend_4h") != "UNKNOWN"
    )
    scan_report["cooldown"] = sum(1 for row in trend_rows if row.get("status") == "کول‌داون")
    rejected_count = 0
    setups = []
    trend_by_symbol = {row["symbol"]: row for row in trend_rows}
    for sym, setup, reason, kl, trend_row in results:
        if kl:
            market_series[sym] = kl[-(CORRELATION_LOOKBACK + 1):]
        if setup:
            if setup.get("_approval_sent"):
                setups.append(setup)
                continue
            if state["last_signal"].get(sym) == setup["trigger_time"]:
                diag_counts["dup"] = diag_counts.get("dup", 0) + 1
                trend_by_symbol[sym]["status"] = "سیگنال تکراری"
                rejected_count += 1
                continue
            setups.append(setup)
        else:
            if reason not in {"position_open", "cooldown", "no_data"}:
                rejected_count += 1
            if reason not in {"position_open", "cooldown"}:
                diag_counts[reason] = diag_counts.get(reason, 0) + 1
                print(f"[-] {sym}: {reason}")

    for setup in setups:
        features = setup.get("features", {})
        setup["grade"] = signal_grade(features)
        blocked, detail = correlated_with_open_positions(setup, positions, market_series)
        features["correlation_blocked"] = bool(blocked)
        features["correlation_with"] = detail
        setup["watch_eligible"] = is_high_quality_signal(features)
        setup["entry_eligible"] = setup["watch_eligible"] and not blocked
        setup["display_eligible"] = setup["entry_eligible"]  # legacy field: approval eligibility only
        trend_by_symbol[setup["symbol"]]["status"] = (
            "فرصت واجد شرایط" if setup["watch_eligible"] and not blocked else
            "فرصت رصد؛ ورود به علت همبستگی مسدود" if setup["watch_eligible"] and blocked else
            "فیلتر کیفیت"
        )
        if not setup["watch_eligible"]:
            rejected_count += 1
        setup["daily_limit_breached"] = bool(daily_locked)
        setup["display_confirmation_threshold"] = int(features.get("required_confirmation_count", MIN_CORE_CONFIRMATIONS))
        if blocked:
            diag_counts["correlation"] = diag_counts.get("correlation", 0) + 1
        if can_persist:
            append_signal_archive(setup)

    setups = rank_setup_candidates(setups)
    hidden = sum(1 for setup in setups if not setup.get("display_eligible"))
    if hidden:
        diag_counts["below_display_threshold"] = hidden
    watch_setups = [setup for setup in setups if setup.get("watch_eligible")]
    display_setups = [setup for setup in setups if setup.get("entry_eligible")]
    scan_report["qualified"] = len(watch_setups)
    scan_report["rejected"] = rejected_count
    scan_report["best"] = [{
        "symbol": item["symbol"], "side": item["side"],
        "score": int(item.get("features", {}).get("confluence_score", 0)),
        "confirmations": int(item.get("features", {}).get("confirmation_count", 0)),
    } for item in watch_setups[:3]]

    # Retry failed immediate deliveries once before returning from this scan.
    retry_started = time.perf_counter()
    retry_delivered = send_watch_candidates(
        watch_candidates, state, "فرصت شناسایی شده است؛ ورود فقط با تأیید انسانی مجاز است."
    ) if can_persist else 0
    retry_elapsed_ms = (time.perf_counter() - retry_started) * 1000.0
    print(
        "[SCAN-TIMING] phase=complete "
        f"elapsed_ms={(time.perf_counter() - scan_started) * 1000.0:.2f} "
        f"universe_ms={universe_elapsed_ms:.2f} symbols={len(cand)} checked={scan_report.get('checked', 0)} "
        f"rejected={scan_report.get('rejected', 0)} qualified={scan_report.get('qualified', 0)} "
        f"symbol_p50_ms={_duration_percentile_ms(symbol_durations_ms, 50):.2f} "
        f"symbol_p95_ms={_duration_percentile_ms(symbol_durations_ms, 95):.2f} "
        f"symbol_max_ms={max(symbol_durations_ms, default=0.0):.2f} "
        f"immediate_alerts={immediate_delivered} retry_alerts={retry_delivered} retry_ms={retry_elapsed_ms:.2f}"
    )
    changed = immediate_delivered > 0 or retry_delivered > 0
    capacity = entry_capacity(positions, state.get("pending_approvals"))
    entries_allowed = bool(allow_entries) and not bool(daily_locked)
    slots = capacity["entry_slots"] if entries_allowed else 0
    print(
        "[CAPACITY] "
        f"tracked={capacity['total_open']}/{MAX_OPEN_POSITIONS} "
        f"full_risk={capacity['full_risk']}/{MAX_FULL_RISK_POSITIONS} "
        f"free_tracked={capacity['free_position_slots']} "
        f"free_full_risk={capacity['free_full_risk_slots']} "
        f"entry_slots={slots} qualified={len(setups)} "
        f"entries_allowed={entries_allowed}"
    )

    if not entries_allowed:
        # Continue discovery/archive under a risk pause, but never send an
        # entry-style message or create a tracked paper position.
        if setups:
            print(
                f"[ENTRY-PAUSED] qualified={len(setups)} "
                f"reason={pause_reason or 'risk_pause'}; candidates archived, no entry sent"
            )
        return changed

    if slots <= 0:
        if display_setups:
            reason = (
                "position_capacity" if capacity["free_position_slots"] == 0
                else "full_risk_capacity" if capacity["free_full_risk_slots"] == 0
                else "no_entry_slot"
            )
            print(
                f"[ENTRY-SKIP] qualified={len(watch_setups)} reason={reason}; "
                "watch alerts dispatched independently; no entry created"
            )
        return changed

    pending_approvals = state.setdefault("pending_approvals", {})
    if BOT_TOKEN and state.get("telegram_updates_ready") is not True:
        print("[APPROVAL-BLOCKED] Telegram update polling unhealthy; watch alerts were already dispatched independently")
        return changed

    if not BOT_TOKEN or not CHANNEL_ID:
        print("[APPROVAL-BLOCKED] BOT_TOKEN/CHANNEL_ID is not configured; watch-only alerts only")
        for setup in watch_setups:
            tg_send(format_watch_candidate(
                setup, "تنظیمات اتصال تلگرام کامل نیست؛ این پیام فقط هشدار رصد بازار است."
            ))
        return changed

    for setup in [item for item in display_setups if not item.get("_approval_sent")][:slots]:
        sym = setup["symbol"]
        trigger = str(int(setup.get("trigger_time", 0) or 0))
        tid = f"T{now}-{state['counter'] + 1}-{sym.split('_')[0].upper()}"
        expiry = min(
            now + MAX_SIGNAL_AGE_MS,
            int(setup.get("trigger_time", now) or now) + MAX_SIGNAL_AGE_MS,
        )
        record = {
            "signal_id": tid,
            "symbol": sym,
            "trigger_time": int(setup["trigger_time"]),
            "created_at_ms": now,
            "expires_at_ms": expiry,
            "status": "pending",
            "setup": setup,
            "approval_notice_sent": False,
        }
        if tg_send(format_approval_request(setup, tid), reply_markup=get_approval_keyboard(tid)):
            pending_approvals[tid] = record
            state["counter"] += 1
            state["last_signal"][sym] = setup["trigger_time"]
            changed = True
            print(f"[APPROVAL-PENDING] {sym} {setup['side']} trigger={trigger} signal_id={tid}")
        else:
            print(f"[WARN] approval request for {sym} not delivered; no position created")
    return changed


def main():
    can_persist = has_write_permission()
    print(f"[*] State persistence writable={can_persist} data_dir={DATA_DIR}")
    state = load_state()
    positions = load_positions()
    live_prices = {}
    print(f"[*] Loaded {len(positions)} active positions.")
    flush_outbox(state)

    btc_trend = get_1h_trend("btc_usdt")
    news_ok, news_status = check_news_guard()
    btc_trend_4h = get_4h_trend("btc_usdt")
    print(f"[*] BTC 4H: {btc_trend_4h} | BTC 1H: {btc_trend} | News: {news_status}")

    manage_positions(positions, state, btc_trend, live_prices)

    paused = ""
    daily_locked, today_r = daily_loss_status(state)
    if not can_persist:
        paused = "ذخیره‌سازی وضعیت در دسترس نیست؛ برای جلوگیری از ورود بدون کنترل ریسک، ورودهای جدید متوقف شد."
    elif not news_ok:
        paused = "سپر اخبار فعال"

    diag_counts = {}
    scan_report = empty_scan_report()
    if CAPITAL_USD <= 0:
        paused = "ACCOUNT_EQUITY_USD تنظیم نشده؛ برای جلوگیری از سایزینگ اشتباه ورود متوقف شد."

    # Poll Telegram updates even when BTC/news/daily-loss gates are closed so
    # channel-admin rejection and status handling remain available. Approval/fill
    # operations still fail closed unless every entry gate is clear.
    entry_allowed = (
        can_persist
        and CAPITAL_USD > 0
        and not bool(paused)
        and not daily_locked
    )
    if can_persist and BOT_TOKEN:
        process_telegram_updates(
            state,
            positions,
            can_persist=can_persist,
            entry_allowed=entry_allowed,
            btc_trend=btc_trend,
            btc_trend_4h=btc_trend_4h,
        )

    # BTC is market context only. It must never stop independent symbol scans.
    # Global safety/news pauses may suppress entries, but discovery and research continue.
    if can_persist:
        pause_reason = paused
        if daily_locked and not pause_reason:
            pause_reason = f"قفل ضرر روزانه فعال است ({today_r:+.1f}R)"
        scan_for_entries(
            positions, state, btc_trend, can_persist, diag_counts,
            daily_locked=daily_locked,
            allow_entries=entry_allowed,
            pause_reason=pause_reason,
            watch_alerts_enabled=(daily_locked and not bool(paused)),
            btc_trend_4h=btc_trend_4h,
            scan_report=scan_report,
        )
    else:
        scan_report["skipped_reason"] = paused or "شرایط لازم برای اسکن برقرار نبود"
        print("[*] Candidate scan skipped: writable state and positive equity are required.")

    if paused:
        print(f"[*] New entries paused: {paused}")

    now_ts = time.time()
    last_pulse = read_last_pulse()
    pulse_due = radar_heartbeat_due(last_pulse, now_ts)
    print(f"[*] Radar heartbeat due={pulse_due} now={int(now_ts)} last={int(last_pulse)} interval={PULSE_INTERVAL_SEC}s")
    report_window = accumulate_scan_report(state, scan_report)
    if pulse_due:
        if daily_locked and not paused:
            paused = f"محدودیت نمایش روزانه فعال ({today_r:+.1f}R): فقط سیگنال‌های دارای حداقل ۷/۹ شاخص تأییدی نمایش داده می‌شوند؛ پایش و آرشیو ادامه دارد."
        if positions:
            for sym in positions:
                if not live_prices.get(sym):
                    p = get_live_price(sym)
                    if p > 0:
                        live_prices[sym] = p
            msgs = format_active_radar(positions, live_prices, btc_trend)
        else:
            btc_p = live_prices.get("btc_usdt") or get_live_price("btc_usdt")
            msgs = [format_flat_radar(btc_p, btc_trend, news_status, diag_counts, paused)]
        
        report_messages = split_telegram_report(format_scan_report(report_window))
        msgs.extend(report_messages)
        all_sent = True
        for msg in msgs:
            if not display_status_report(msg):
                all_sent = False
        print(f"[*] Radar heartbeat send_all_success={all_sent}")
        if all_sent and can_persist:
            state["scan_report_window"] = {
                "cycles": 0, "discovered": 0, "checked": 0, "rejected": 0,
                "qualified": 0, "cooldown": 0, "skipped": {}, "best": [], "symbol_trends": [],
            }
            if write_last_pulse(now_ts):
                print(f"[*] Radar heartbeat timestamp persisted={int(now_ts)}")
            else:
                print("[WARN] Radar heartbeat delivered but pulse timestamp persistence failed.")
        elif all_sent:
            print("[WARN] Radar heartbeat delivered but timestamp not persisted because state storage is unavailable.")

    if can_persist:
        save_candle_cache()
        save_positions(positions)
        save_state(state)
    print("[+] run completed.")

if __name__ == "__main__":
    main()
