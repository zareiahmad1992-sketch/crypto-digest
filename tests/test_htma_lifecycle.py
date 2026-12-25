import tempfile, unittest, os
from unittest.mock import patch
from pathlib import Path
from htma_lifecycle import advance, create_position, load_state, save_state, migrate_state, run_cycle, UNIVERSE, header, entry_message, is_backtest_highlight, daily_summary_message, refresh_performance_highlights, direction_performance_label, SUPPRESSED_SYMBOLS
from htma_lifecycle import is_short_trade
from htma_short_trend_macd import short_trend_macd_confirmed
BASE=1700000000000
def sig(d="LONG"):
    return {"direction":d,"timestamp_ms":BASE,"entry":100.0,"risk_distance":2.0,"sl":98.0 if d=="LONG" else 102.0}
def bar(n,o=100,h=101,l=99,c=100):
    return {"timestamp_ms":BASE+n*3600000,"open":o,"high":h,"low":l,"close":c}
def qualifying_history():
    return [{"closed":True,"direction":"LONG","realized_r":r} for r in (0.8,0.7,0.6,0.5,-0.2)]
class LifecycleTests(unittest.TestCase):
    def test_strong_performer_badge_is_dynamic_and_visual_only(self):
        state={"symbols":{"aave_usdt":{"history":qualifying_history()},"stx_usdt":{"history":qualifying_history()},"arb_usdt":{"history":qualifying_history()},"btc_usdt":{"history":[{"closed":True,"realized_r":-0.5}]}}}
        refresh_performance_highlights(state)
        for symbol in ("aave_usdt","stx_usdt","arb_usdt"):
            self.assertTrue(is_backtest_highlight(symbol))
            self.assertIn("STRONG",header(create_position(symbol,"1h",sig()))[0])
        self.assertFalse(is_backtest_highlight("btc_usdt"))

    def test_entry_message_marks_strong_performer_without_changing_signal_card(self):
        refresh_performance_highlights({"symbols":{"aave_usdt":{"history":qualifying_history()}}})
        position=create_position("aave_usdt","1h",sig())
        with patch("htma_lifecycle.format_signal", return_value="signal card"):
            message=entry_message(position,sig(),BASE+3600000)
        self.assertIn("Strong Performer",message)
        self.assertIn("signal card",message)
        ordinary=create_position("btc_usdt","1h",sig())
        with patch("htma_lifecycle.format_signal", return_value="signal card"):
            ordinary_message=entry_message(ordinary,sig(),BASE+3600000)
        self.assertNotIn("Strong Performer",ordinary_message)

    def test_directional_profiles_distinguish_long_short_and_both(self):
        state={"symbols":{
            "uni_usdt":{"history":[
                *[{"closed":True,"direction":"LONG","realized_r":r} for r in (1.0,1.0,1.0)],
                *[{"closed":True,"direction":"SHORT","realized_r":r} for r in (0.5,0.5,-0.3)]]},
            "tia_usdt":{"history":[{"closed":True,"direction":"SHORT","realized_r":r}
                                      for r in (1.0,1.0,0.6,-0.0041601)]},
            "btc_usdt":{"history":[{"closed":True,"direction":"LONG","realized_r":r}
                                      for r in (0.8,0.7)]},
        }}
        refresh_performance_highlights(state)
        self.assertTrue(is_backtest_highlight("uni_usdt","LONG"))
        self.assertTrue(is_backtest_highlight("uni_usdt","SHORT"))
        self.assertIn("هر دو جهت",direction_performance_label("uni_usdt","LONG"))
        self.assertTrue(is_backtest_highlight("tia_usdt","SHORT"))
        self.assertFalse(is_backtest_highlight("tia_usdt","LONG"))
        self.assertIn("تأیید نشده",direction_performance_label("tia_usdt","SHORT"))
        self.assertFalse(is_backtest_highlight("btc_usdt","LONG"))

    def test_weak_coins_are_suppressed_from_new_entries(self):
        self.assertEqual(SUPPRESSED_SYMBOLS,{"trx_usdt","grt_usdt","avax_usdt","xrp_usdt",
                                             "mnt_usdt","ena_usdt","xlm_usdt","ada_usdt",
                                             "bch_usdt","sei_usdt","dot_usdt","bnb_usdt"})

    def test_entry_trend_alignment_uses_only_six_prior_closed_candles(self):
        from htma_lifecycle import entry_trend_alignment
        from htma_markittick import INTERVAL_MS
        rising=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"close":100.0+i} for i in range(8)]
        stamp=rising[-1]["timestamp_ms"]
        self.assertTrue(entry_trend_alignment(rising,{"direction":"LONG","timestamp_ms":stamp}))
        self.assertFalse(entry_trend_alignment(rising,{"direction":"SHORT","timestamp_ms":stamp}))
        falling=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"close":108.0-i} for i in range(8)]
        stamp=falling[-1]["timestamp_ms"]
        self.assertTrue(entry_trend_alignment(falling,{"direction":"SHORT","timestamp_ms":stamp}))
        self.assertIsNone(entry_trend_alignment(rising[:5],{"direction":"LONG","timestamp_ms":rising[4]["timestamp_ms"]}))

    def test_live_entry_trend_filter_blocks_countertrend_signal_with_audit_reason(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        stamp=candles[-1]["timestamp_ms"]
        signal={"direction":"LONG","timestamp_ms":stamp,"entry":100.0,"risk_distance":2.0,"sl":98.0}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; calls=[]
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token",
                                        "CHANNEL_ID":"channel","HTMA_REQUIRE_ENTRY_TREND_ALIGNMENT":"1"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":signal,"signals":[signal]}):
                report=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                    fetcher=lambda *args:candles,sender=lambda *args:calls.append(args))
            self.assertEqual(report["signals_opened"],0)
            self.assertEqual(report["signals_blocked_entry_trend"],1)
            self.assertEqual(report["errors"],[])
            self.assertEqual(calls,[])
            self.assertEqual(load_state(path)["signal_audit"][-1]["status"],"blocked_entry_trend_not_aligned")

    def test_unproven_direction_is_sent_as_evaluation_candidate(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        stamp=candles[-1]["timestamp_ms"]
        signal={"direction":"LONG","timestamp_ms":stamp,"entry":100.0,"risk_distance":2.0,"sl":98.0}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; calls=[]
            state={"version":1,"symbols":{"btc_usdt":{"last_signal_ts":0,"active":None,
                "history":[{"closed":True,"direction":"SHORT","realized_r":1.0},
                           {"closed":True,"direction":"SHORT","realized_r":1.0},
                           {"closed":True,"direction":"SHORT","realized_r":1.0}]}},
                "sent_signal_ids":[],"signal_audit":[]}
            save_state(state,path)
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token",
                                        "CHANNEL_ID":"channel","HTMA_DIRECTIONAL_STRONG_ONLY":"1",
                                        "HTMA_REQUIRE_ENTRY_TREND_ALIGNMENT":"0","HTMA_VALIDATE_SYMBOLS":"0",
                                        "HTMA_DAILY_LOSS_LIMIT_R":"0","HTMA_ALLOW_SHORTS":"1"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":signal,"signals":[signal]}), \
                 patch("htma_lifecycle.format_signal",return_value="test signal card"):
                report=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                    fetcher=lambda *args:candles,
                    sender=lambda *args:(calls.append(args) or {"result":{"message_id":123}}))
            self.assertEqual(report["signals_opened"],1)
            self.assertEqual(report["telegram_messages_sent"],1)
            self.assertEqual(report["errors"],[])
            self.assertEqual(len(calls),1)
            self.assertIn("دوره ارزیابی",calls[0][2])
            audit=load_state(path)["signal_audit"][-1]
            self.assertEqual(audit["status"],"sent")
            self.assertIn("not yet proven",audit.get("detail",""))

    def test_known_weak_symbol_still_requires_proven_direction(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        stamp=candles[-1]["timestamp_ms"]
        signal={"direction":"LONG","timestamp_ms":stamp,"entry":100.0,"risk_distance":2.0,"sl":98.0}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; calls=[]
            save_state({"version":1,"symbols":{"trx_usdt":{"last_signal_ts":0,"active":None,"history":[]}},
                        "sent_signal_ids":[],"signal_audit":[]},path)
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel",
                                        "HTMA_REQUIRE_ENTRY_TREND_ALIGNMENT":"0","HTMA_VALIDATE_SYMBOLS":"0",
                                        "HTMA_DAILY_LOSS_LIMIT_R":"0","HTMA_ALLOW_SHORTS":"1"}), \
                 patch("htma_lifecycle.UNIVERSE",["trx_usdt"]), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":signal,"signals":[signal]}):
                report=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                    fetcher=lambda *args:candles,sender=lambda *args:calls.append(args))
            self.assertEqual(report["signals_opened"],0)
            self.assertEqual(report["errors"],[])
            self.assertEqual(calls,[])
            self.assertEqual(load_state(path)["signal_audit"][-1]["status"],"blocked_direction_not_proven")

    def test_long_short_targets(self):
        p=create_position("btc_usdt","1h",sig())
        self.assertEqual(p["targets"],[102,104,106])
        self.assertEqual(p["trace_id"],f"HTMA-BTCUSDT-1H-LONG-{BASE}")
        self.assertEqual(p["signal_id"],p["trace_id"])
        self.assertEqual(create_position("btc_usdt","1h",sig("SHORT"))["targets"],[98,96,94])
    def test_tp1_be_and_tp2_trailing(self):
        p=create_position("btc_usdt","1h",sig()); _,done=advance(p,[bar(1,h=102.2)],"1h"); self.assertFalse(done); self.assertEqual(p["active_stop"],100)
        _,done=advance(p,[bar(2,o=102,h=104.2,l=101)],"1h"); self.assertFalse(done); self.assertEqual(p["active_stop"],102)
    def test_tp3_closes_at_two_r(self):
        p=create_position("btc_usdt","1h",sig()); advance(p,[bar(1,h=102.2),bar(2,o=102,h=104.2,l=101)],"1h")
        _,done=advance(p,[bar(3,o=104,h=106.2,l=103)],"1h"); self.assertTrue(done); self.assertEqual(p["exit_reason"],"TP3"); self.assertAlmostEqual(p["realized_r"],1.9184)
    def test_same_bar_stop_precedes_target(self):
        p=create_position("btc_usdt","1h",sig()); _,done=advance(p,[bar(1,h=102.2,l=97)],"1h"); self.assertTrue(done); self.assertEqual(p["exit_reason"],"SL"); self.assertAlmostEqual(p["realized_r"],-1.0792)
    def test_gap_stop_fills_at_open(self):
        p=create_position("btc_usdt","1h",sig()); _,done=advance(p,[bar(1,o=96,h=99,l=95)],"1h"); self.assertTrue(done); self.assertEqual(p["exit_price"],96); self.assertAlmostEqual(p["realized_r"],-2.0784)
    def test_short_tp1(self):
        p=create_position("btc_usdt","1h",sig("SHORT")); _,done=advance(p,[bar(1,h=101,l=97.8)],"1h"); self.assertFalse(done); self.assertEqual(p["active_stop"],100)
    def test_gap_in_candles_fails_closed(self):
        p=create_position("btc_usdt","1h",sig())
        with self.assertRaisesRegex(RuntimeError,"candle_gap"): advance(p,[bar(2)],"1h")
    def test_corrupt_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"s.json"; p.write_text("{")
            with self.assertRaises(RuntimeError): load_state(p)
    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"s.json"; s={"version":1,"symbols":{},"updated_at":None}; save_state(s,p); self.assertEqual(load_state(p)["version"],1)
    def test_trace_id_is_stable_and_direction_specific(self):
        long_id=create_position("btc_usdt","1h",sig())["trace_id"]
        short_id=create_position("btc_usdt","1h",sig("SHORT"))["trace_id"]
        self.assertNotEqual(long_id,short_id)
        self.assertEqual(long_id,create_position("btc_usdt","1h",sig())["trace_id"])


    def test_legacy_active_id_migrates_and_backfills_dedup(self):
        state={"version":1,"symbols":{"tia_usdt":{"last_signal_ts":BASE,"active":{
            "trade_id":f"tia_usdt:1h:{BASE}","symbol":"tia_usdt","timeframe":"1h",
            "direction":"SHORT","entry_ts":BASE,"trace_id":f"tia_usdt:1h:{BASE}"},"history":[]}}}
        self.assertEqual(migrate_state(state),1)
        expected=f"HTMA-TIAUSDT-1H-SHORT-{BASE}"
        self.assertEqual(state["symbols"]["tia_usdt"]["active"]["trace_id"],expected)
        self.assertIn(expected,state["sent_signal_ids"])
        self.assertEqual(migrate_state(state),0)
        self.assertEqual(state["sent_signal_ids"].count(expected),1)

    def test_closed_history_is_added_to_dedup_registry(self):
        expected=f"HTMA-BTCUSDT-1H-LONG-{BASE}"
        state={"version":1,"symbols":{"btc_usdt":{"last_signal_ts":BASE,"active":None,
            "history":[{"symbol":"btc_usdt","timeframe":"1h","direction":"LONG","entry_ts":BASE}]}},
            "sent_signal_ids":[]}
        migrate_state(state)
        self.assertIn(expected,state["sent_signal_ids"])
        self.assertEqual(state["symbols"]["btc_usdt"]["history"][0]["signal_id"],expected)

    def test_previously_sent_signal_is_suppressed_after_restart(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        stamp=candles[-1]["timestamp_ms"]
        signal={"direction":"LONG","timestamp_ms":stamp,"entry":100.0,"risk_distance":2.0,"sl":98.0}
        signal_id=f"HTMA-BTCUSDT-1H-LONG-{stamp}"
        state={"version":1,"symbols":{"btc_usdt":{"last_signal_ts":0,"active":None,"history":[]}},
               "sent_signal_ids":[signal_id]}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; save_state(state,path); calls=[]
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":signal}):
                report=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                    fetcher=lambda *args:candles,sender=lambda *args:calls.append(args))
            self.assertEqual(calls,[])
            self.assertEqual(report["signals_suppressed"],0)
            self.assertEqual(report["signals_already_sent"],1)
            self.assertEqual(report["signals_opened"],0)


    def test_recent_historical_signal_is_recovered_if_latest_candle_has_no_cross(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        signal={"direction":"LONG","timestamp_ms":candles[-2]["timestamp_ms"],
                "entry":100.0,"risk_distance":2.0,"sl":98.0}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; calls=[]
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":None,"signals":[signal]}), \
                 patch("htma_lifecycle.entry_message",return_value="test entry message"):
                report=run_cycle("1h",1,path,now_ms=candles[-1]["timestamp_ms"]+INTERVAL_MS["1h"],
                    fetcher=lambda *args:candles,sender=lambda *args:calls.append(args))
            self.assertEqual(report["signals_opened"],1)
            self.assertEqual(len(calls),1)
            audit=load_state(path)["signal_audit"]
            self.assertIn("Recovered from recent closed-candle history",audit[-1]["detail"])

    def test_daily_summary_ranks_profitable_coins_and_marks_backtest_highlights(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        stamp=int(datetime(2026,12,15,21,0,tzinfo=ZoneInfo("Asia/Yerevan")).timestamp()*1000)
        state={"symbols":{
            "btc_usdt":{"active":None,"history":[{"exit_ts":stamp,"realized_r":-0.5}]},
            "aave_usdt":{"active":None,"history":[{"exit_ts":stamp,"realized_r":0.8},*qualifying_history()]},
            "arb_usdt":{"active":None,"history":[{"exit_ts":stamp,"realized_r":0.6},*qualifying_history()]},
            "stx_usdt":{"active":None,"history":[{"exit_ts":stamp,"realized_r":0.3},*qualifying_history()]},
        }}
        refresh_performance_highlights(state)
        message=daily_summary_message(state,"2026-12-15")
        self.assertIn("ارزهای سودده امروز",message)
        self.assertIn("🏅 <b>#AAVE</b>",message)
        self.assertIn("🏅 <b>#ARB</b>",message)
        self.assertIn("🏅 <b>#STX</b>",message)
        self.assertNotIn("<b>#BTC</b>",message)

    def test_daily_summary_sends_once_after_local_day_close(self):
        from datetime import datetime, timezone
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        now=int(datetime(2026,12,15,19,58,tzinfo=timezone.utc).timestamp()*1000)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; calls=[]
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":None,"signals":[]}):
                run_cycle("1h",1,path,now_ms=now,fetcher=lambda *args:candles,
                    sender=lambda *args:calls.append(args))
                run_cycle("1h",1,path,now_ms=now+60_000,fetcher=lambda *args:candles,
                    sender=lambda *args:calls.append(args))
            self.assertEqual(len(calls),1)
            self.assertIn("گزارش روزانه HTMA",calls[0][2])


    def test_universe_excludes_delisted_and_uses_exact_xt_contract_symbols(self):
        self.assertNotIn("ton_usdt",UNIVERSE)
        self.assertNotIn("zeta_usdt",UNIVERSE)
        self.assertNotIn("shib_usdt",UNIVERSE)
        self.assertIn("1000shib_usdt",UNIVERSE)
        self.assertGreaterEqual(len(UNIVERSE),40)
        self.assertLessEqual(len(UNIVERSE),50)


    def test_entry_telegram_message_id_is_persisted_for_threaded_updates(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        stamp=candles[-1]["timestamp_ms"]
        signal={"direction":"LONG","timestamp_ms":stamp,"entry":100.0,"risk_distance":2.0,"sl":98.0}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":signal,"signals":[signal]}), \
                 patch("htma_lifecycle.entry_message",return_value="entry"):
                report=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                    fetcher=lambda *args:candles,
                    sender=lambda *args:{"ok":True,"result":{"message_id":98765}})
            self.assertEqual(report["signals_opened"],1)
            active=load_state(path)["symbols"]["btc_usdt"]["active"]
            self.assertEqual(active["telegram_message_id"],98765)


    def test_empty_candle_response_is_retried_with_backoff(self):
        from htma_lifecycle import fetch_with_retry
        from htma_markittick import INTERVAL_MS
        valid=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                "low":99.0,"close":100.0,"volume":1.0} for i in range(102)]
        calls=[]
        def fetch(*args):
            calls.append(args)
            return [] if len(calls)==1 else valid
        with patch("time.sleep"):
            result=fetch_with_retry(fetch,"btc_usdt","1h",300)
        self.assertEqual(len(calls),2)
        self.assertEqual(len(result),102)

    def test_contract_preflight_skips_unlisted_symbols_but_keeps_active_ones(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        active=create_position("eth_usdt","1h",sig())
        state={"version":1,"symbols":{"eth_usdt":{"last_signal_ts":BASE,"active":active,"history":[]}},
               "sent_signal_ids":[],"signal_audit":[]}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; save_state(state,path)
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel",
                                        "HTMA_VALIDATE_SYMBOLS":"1"}), \
                 patch("htma_lifecycle.fetch_contract_symbols",return_value={"btcusdt"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":None,"signals":[]}):
                report=run_cycle("1h",2,path,now_ms=candles[-1]["timestamp_ms"]+INTERVAL_MS["1h"],
                                 fetcher=lambda *args:candles,sender=lambda *args:{"ok":True})
        self.assertEqual(report["universe_requested"],2)
        self.assertEqual(report["symbols_selected"],2)
        self.assertEqual(report["symbols_skipped_unavailable"],[])
        # ETH remains selected because it already has an open simulated position.
        self.assertEqual(report["symbols_processed"],2)

    def test_open_position_stop_is_detected_by_five_minute_monitor(self):
        from htma_markittick import INTERVAL_MS
        position=create_position("btc_usdt","1h",sig())
        position["telegram_message_id"]=12345
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["5m"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(120)]
        # Entry signal candle closes at BASE+1h; the next 5m candle crosses the SL.
        candles[13].update({"open":99.0,"high":100.0,"low":97.5,"close":98.0})
        state={"version":1,"symbols":{"btc_usdt":{"last_signal_ts":BASE,"active":position,"history":[]}},
               "sent_signal_ids":[],"signal_audit":[]}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; save_state(state,path); calls=[]
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel",
                                        "HTMA_POSITION_MONITOR_TIMEFRAME":"5m"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":None,"signals":[]}):
                report=run_cycle("1h",1,path,now_ms=candles[-1]["timestamp_ms"]+INTERVAL_MS["5m"],
                                 fetcher=lambda symbol,tf,limit: candles if tf=="5m" else [
                                     {"timestamp_ms":BASE+36000000-(105-i)*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                                      "low":99.0,"close":100.0,"volume":1.0} for i in range(105)],
                                 sender=lambda *args: calls.append(args) or {"ok":True})
            final=load_state(path)
            self.assertEqual(report["positions_closed"],1,report)
            self.assertIsNone(final["symbols"]["btc_usdt"]["active"])
            self.assertEqual(final["symbols"]["btc_usdt"]["history"][-1]["exit_reason"],"SL")
            self.assertTrue(any(len(call)>3 and call[3]==12345 for call in calls))

    def test_lifecycle_alert_is_persisted_and_retried_after_send_failure(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        candles[-1]["high"]=103.0
        later_candles=candles+[bar(105,o=100,h=101,l=99,c=100)]
        position=create_position("btc_usdt","1h",sig())
        position["telegram_message_id"]=555
        state={"version":1,"symbols":{"btc_usdt":{"last_signal_ts":BASE,"active":position,"history":[]}},
               "sent_signal_ids":[],"signal_audit":[]}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; save_state(state,path)
            def fail(*args): raise RuntimeError("temporary Telegram outage")
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":None,"signals":[]}):
                first=run_cycle("1h",1,path,now_ms=candles[-1]["timestamp_ms"]+INTERVAL_MS["1h"],
                                fetcher=lambda *args:candles,sender=fail)
                queued=load_state(path)
                self.assertEqual(first["notifications_pending"],1)
                self.assertEqual(queued["symbols"]["btc_usdt"]["active"]["next_target_index"],1)
                self.assertEqual(queued["notification_outbox"][0]["attempts"],1)
                # A later stop candle must not overtake the still-undelivered TP1 alert.
                second=run_cycle("1h",1,path,now_ms=later_candles[-1]["timestamp_ms"]+INTERVAL_MS["1h"],
                                 fetcher=lambda *args:later_candles,sender=fail)
                held=load_state(path)
                self.assertEqual(second["notifications_pending"],1)
                self.assertIsNotNone(held["symbols"]["btc_usdt"]["active"])
                self.assertEqual(held["symbols"]["btc_usdt"]["active"]["last_processed_candle_ts"],candles[-1]["timestamp_ms"])
                delivered=[]
                third=run_cycle("1h",1,path,now_ms=later_candles[-1]["timestamp_ms"]+INTERVAL_MS["1h"],
                                fetcher=lambda *args:later_candles,
                                sender=lambda *args: delivered.append(args) or {"ok":True})
            self.assertEqual(third["notifications_pending"],0)
            self.assertEqual(len(delivered),2)
            self.assertEqual(delivered[0][3],555)
            self.assertEqual(delivered[1][3],555)
            final=load_state(path)
            self.assertIsNone(final["symbols"]["btc_usdt"]["active"])
            self.assertEqual(final["symbols"]["btc_usdt"]["history"][-1]["exit_reason"],"SL")

    def test_entry_alert_is_persisted_and_retry_sets_thread_root_id(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        stamp=candles[-1]["timestamp_ms"]
        signal={"direction":"LONG","timestamp_ms":stamp,"entry":100.0,"risk_distance":2.0,"sl":98.0}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":signal,"signals":[signal]}), \
                 patch("htma_lifecycle.entry_message",return_value="entry alert"):
                first=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                                fetcher=lambda *args:candles,
                                sender=lambda *args: (_ for _ in ()).throw(RuntimeError("temporary Telegram outage")))
                queued=load_state(path)
                self.assertEqual(first["notifications_pending"],1)
                self.assertIsNone(queued["symbols"]["btc_usdt"]["active"].get("telegram_message_id"))
                second=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                                 fetcher=lambda *args:candles,
                                 sender=lambda *args: {"ok":True,"result":{"message_id":98765}})
            final=load_state(path)
            self.assertEqual(second["notifications_pending"],0)
            self.assertEqual(final["symbols"]["btc_usdt"]["active"]["telegram_message_id"],98765)
            self.assertEqual(final["signal_audit"][-1]["status"],"sent")


    def test_active_short_lifecycle_is_kept_in_shadow_and_never_sent_to_telegram(self):
        from htma_markittick import INTERVAL_MS
        candles=[{"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":100.0,"high":101.0,
                  "low":99.0,"close":100.0,"volume":1.0} for i in range(105)]
        candles[-1].update({"low":97.5,"close":98.0})
        position=create_position("btc_usdt","1h",sig("SHORT"))
        position["last_processed_candle_ts"]=candles[-2]["timestamp_ms"]
        position["telegram_message_id"]=12345
        state={"version":1,"symbols":{"btc_usdt":{"last_signal_ts":BASE,"active":position,"history":[]}},
               "sent_signal_ids":[],"signal_audit":[]}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"
            save_state(state,path)
            calls=[]
            with patch.dict(os.environ,{"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel",
                                        "HTMA_POSITION_MONITOR_TIMEFRAME":"1h","HTMA_ALLOW_SHORTS":"0"}), \
                 patch("htma_lifecycle.calculate",return_value={"latest_signal":None,"signals":[]}):
                report=run_cycle("1h",1,path,now_ms=candles[-1]["timestamp_ms"]+INTERVAL_MS["1h"],
                                 fetcher=lambda *args:candles,
                                 sender=lambda *args:calls.append(args) or {"ok":True})
            final=load_state(path)
        self.assertEqual(report["positions_closed"],0)
        self.assertEqual(report["notifications_pending"],0)
        self.assertEqual(calls,[])
        self.assertEqual(final["symbols"]["btc_usdt"]["active"]["next_target_index"],1)
        self.assertEqual(len(final.get("shadow_short_events",[])),1)

    def test_short_trend_macd_filter_uses_only_bearish_closed_signal_candle(self):
        from htma_markittick import INTERVAL_MS
        candles=[]
        for i in range(300):
            close=500.0-i*0.5
            candles.append({"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":close+0.1,
                            "high":close+0.3,"low":close-0.3,"close":close,"volume":1.0})
        signal={"direction":"SHORT","timestamp_ms":candles[-1]["timestamp_ms"]}
        self.assertTrue(short_trend_macd_confirmed(candles,signal))
        self.assertFalse(short_trend_macd_confirmed(candles,{**signal,"direction":"LONG"}))
        self.assertFalse(short_trend_macd_confirmed(candles[:150],signal))

    def test_trend_macd_short_route_sends_new_short_while_legacy_short_stays_disabled(self):
        from htma_markittick import INTERVAL_MS
        candles=[]
        for i in range(300):
            close=500.0-i*0.5
            candles.append({"timestamp_ms":BASE+i*INTERVAL_MS["1h"],"open":close+0.1,
                            "high":close+0.3,"low":close-0.3,"close":close,"volume":1.0})
        stamp=candles[-1]["timestamp_ms"]
        signal={"direction":"SHORT","timestamp_ms":stamp,"entry":candles[-1]["close"],
                "atr":1.0,"risk_distance":2.0,"sl":candles[-1]["close"]+2.0}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json"; calls=[]
            env={"HTMA_TELEGRAM_SEND_ENABLED":"1","BOT_TOKEN":"token","CHANNEL_ID":"channel",
                 "HTMA_SHORT_TREND_MACD_ENABLED":"1","HTMA_ALLOW_SHORTS":"0",
                 "HTMA_REQUIRE_ENTRY_TREND_ALIGNMENT":"0","HTMA_VALIDATE_SYMBOLS":"0",
                 "HTMA_DAILY_LOSS_LIMIT_R":"0"}
            with (patch.dict(os.environ,env),
                  patch("htma_lifecycle.UNIVERSE",["btc_usdt"]),
                  patch("htma_lifecycle.calculate",return_value={"latest_signal":signal,"signals":[signal]}),
                  patch("htma_lifecycle.entry_message",return_value="new filtered short")):
                report=run_cycle("1h",1,path,now_ms=stamp+INTERVAL_MS["1h"],
                    fetcher=lambda *args:candles,
                    sender=lambda *args:(calls.append(args) or {"result":{"message_id":54321}}))
            final=load_state(path)
        self.assertEqual(report["signals_opened"],1)
        self.assertEqual(report["telegram_messages_sent"],1)
        self.assertEqual(len(calls),1)
        active=final["symbols"]["btc_usdt"]["active"]
        self.assertEqual(active["strategy"],"TREND_MACD")
        self.assertTrue(active["trace_id"].startswith("HTMA-TM-"))
        self.assertEqual(active["telegram_message_id"],54321)
        self.assertEqual(final["signal_audit"][-1]["strategy"],"TREND_MACD")

    def test_legacy_short_stays_private_and_trend_macd_short_is_public(self):
        legacy=create_position("btc_usdt","1h",sig("SHORT"))
        candidate=create_position("eth_usdt","1h",sig("SHORT"),strategy="TREND_MACD")
        state={"symbols":{"btc_usdt":{"active":legacy,"history":[]},
                          "eth_usdt":{"active":candidate,"history":[]}}}
        self.assertTrue(is_short_trade(state,legacy["trade_id"]))
        self.assertFalse(is_short_trade(state,candidate["trade_id"]))

if __name__=="__main__": unittest.main()
