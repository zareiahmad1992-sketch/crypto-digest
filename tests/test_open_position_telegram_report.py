import futures_alerts as alerts


def make_position(symbol="1000shib_usdt", result_price=0.003397):
    return {
        "id": "T1796825796751-28-1000SHIB",
        "side": "LONG",
        "entry": 0.003342,
        "initial_sl": 0.003342 - 0.000016,
        "sl": 0.00337073,
        "remaining": 0.5,
        "realized_r": 0.9,
        "stage": "TP2_HIT",
        "last_price": result_price,
    }


def test_open_position_report_uses_simple_persian_labels():
    position = make_position()
    messages = alerts.format_active_radar(
        {"1000shib_usdt": position},
        {"1000shib_usdt": 0.003397},
        "BULLISH",
    )

    assert len(messages) == 1
    message = messages[0]
    assert "📡 <b>پوزیشن‌های باز</b>" in message
    assert "روند ۱ساعته بیت‌کوین: 🟢 صعودی" in message
    assert "تعداد پوزیشن‌ها:" in message
    assert "لانگ" in message
    assert "شناسه:" in message
    assert "قیمت فعلی:" in message
    assert "حد ضرر:" in message
    assert "وضعیت: هدف ۲ زده شد" in message
    assert "مجموع نتیجه پوزیشن‌ها:" in message
    assert "LONG" not in message
    assert "بعد از هدف ۲" not in message


def test_open_position_report_splits_long_lists_and_summarizes_on_last_message():
    positions = {f"coin{i}_usdt": make_position() for i in range(6)}
    prices = {symbol: position["last_price"] for symbol, position in positions.items()}

    messages = alerts.format_active_radar(positions, prices, "BEARISH")

    assert len(messages) == 2
    assert "تعداد پوزیشن‌ها:" in messages[0]
    assert "ادامه وضعیت در پیام بعدی" in messages[0]
    assert "مجموع نتیجه پوزیشن‌ها:" not in messages[0]
    assert "مجموع نتیجه پوزیشن‌ها:" in messages[1]
    assert "تعداد پوزیشن‌ها:" in messages[1]
