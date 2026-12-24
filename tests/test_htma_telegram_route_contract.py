from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class TelegramRouteContractTests(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text(encoding="utf-8")

    def test_htma_and_boswaves_share_only_the_intended_bitmahdi_route(self):
        htma = self.read(".github/workflows/htma-markittick-telegram.yml")
        bos = self.read(".github/workflows/boswaves-supertrend-telegram.yml")
        self.assertIn("BOT_TOKEN: ${{ secrets.BOT_TOKEN }}", htma)
        self.assertIn("CHANNEL_ID: ${{ secrets.CHANNEL_ID }}", htma)
        self.assertIn("BOT_TOKEN: ${{ secrets.BOT_TOKEN }}", bos)
        self.assertIn("CHANNEL_ID: ${{ secrets.CHANNEL_ID }}", bos)
        self.assertIn("HTMA-", self.read("htma_lifecycle.py"))
        self.assertIn("BOSWaves", self.read("supertrend_extensions.py"))

    def test_six_indicator_uses_its_own_route_and_is_checked_against_bitmahdi(self):
        six = self.read(".github/workflows/six-indicator-mtf-telegram.yml")
        htma = self.read(".github/workflows/htma-markittick-telegram.yml")
        self.assertIn("BOT_TOKEN: ${{ secrets.TOKEN_BOT_6ANDIKATOR }}", six)
        self.assertIn("INDICATOR_CHAT_ID: ${{ secrets.INDICATOR_CHAT_ID }}", six)
        self.assertIn("BITMAHDI_TOKEN: ${{ secrets.BOT_TOKEN }}", htma)
        self.assertIn("SIX_TOKEN: ${{ secrets.TOKEN_BOT_6ANDIKATOR }}", htma)
        self.assertIn("BITMAHDI_CHAT: ${{ secrets.CHANNEL_ID }}", htma)
        self.assertIn("SIX_CHAT: ${{ secrets.INDICATOR_CHAT_ID }}", htma)

if __name__ == "__main__":
    unittest.main()
