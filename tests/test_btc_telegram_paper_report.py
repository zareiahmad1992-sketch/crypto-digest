import os
import unittest
from unittest.mock import Mock, patch
from research.btc_lab import telegram_paper_report as report

class TelegramPaperReportTests(unittest.TestCase):
 def test_report_is_explicitly_research_only(self):
  text=report.build_report()
  self.assertIn("NO-GO",text)
  self.assertIn("هیچ سفارش واقعی ارسال نشده",text)
  self.assertIn("67.09%",text)
  self.assertIn("۴h+۱h",text)
  self.assertIn("Order Block مخالف ۳۰m",text)
  self.assertIn("هنوز به دریافت زنده",text)
 def test_forward_report_metrics_are_dynamic_and_non_promotional(self):
  report_data={"metadata":{"prospective_data_available":True,"live_tail_collection":{"status":"HTTP_451"}},"summary":{"observations_total":7,"confirmed":3,"matured":1,"pending_horizon":2}}
  text=report.build_report(report_data)
  self.assertIn("تعداد مشاهدات: 7",text)
  self.assertIn("تأییدشده: 3 | بالغ‌شده: 1",text)
  self.assertIn("HTTP_451",text)
  self.assertIn("NO-GO",text)
 def test_send_requires_explicit_paper_mode(self):
  with patch.dict(os.environ,{"PAPER_TELEGRAM_MODE":"0","BOT_TOKEN":"x","CHANNEL_ID":"y"}), self.assertRaises(SystemExit):
   report.main([])
 def test_missing_credentials_fail_closed(self):
  with patch.dict(os.environ,{"PAPER_TELEGRAM_MODE":"1","BOT_TOKEN":"","CHANNEL_ID":""}), self.assertRaises(SystemExit):
   report.main([])
 @patch.dict(os.environ,{"PAPER_TELEGRAM_MODE":"1","BOT_TOKEN":"dummy-token","CHANNEL_ID":"dummy-chat"})
 @patch("research.btc_lab.telegram_paper_report.requests.Session")
 def test_success_requires_authenticated_bot_and_telegram_ok(self, session_cls):
  session=session_cls.return_value
  me=Mock(status_code=200); me.json.return_value={"ok":True,"result":{"username":"test_bot"}}
  sent=Mock(status_code=200); sent.json.return_value={"ok":True,"result":{"message_id":42}}
  session.get.return_value=me; session.post.return_value=sent
  report.main([])
  session.get.assert_called_once()
  self.assertEqual(session.post.call_args.kwargs["json"]["chat_id"],"dummy-chat")
  self.assertIn("NO-GO",session.post.call_args.kwargs["json"]["text"])

if __name__=="__main__": unittest.main()
