import json
import tempfile
import unittest
from pathlib import Path

from research.btc_lab.paper_safety_latch import PaperSafetyLatch, SafetyLatchError


class PaperSafetyLatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "paper-latch.json"
        self.latch = PaperSafetyLatch(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_state_fails_closed(self):
        with self.assertRaisesRegex(SafetyLatchError, "LATCH_STATE_MISSING"):
            self.latch.read()

    def test_activation_persists_across_restart(self):
        state = self.latch.activate("operator requested paper pause")
        recovered = PaperSafetyLatch(self.path).read()
        self.assertTrue(state["active"])
        self.assertTrue(recovered["active"])
        self.assertEqual(recovered["sequence"], 1)

    def test_activation_can_recover_missing_state_but_not_corruption(self):
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(SafetyLatchError, "CORRUPT"):
            self.latch.activate("recovery attempt")

    def test_reset_requires_exact_explicit_acknowledgement(self):
        self.latch.activate("test")
        with self.assertRaisesRegex(SafetyLatchError, "ACKNOWLEDGEMENT_REQUIRED"):
            self.latch.reset(acknowledgement="yes", reason="reset")
        state = self.latch.reset(
            acknowledgement=PaperSafetyLatch.reset_acknowledgement(),
            reason="reviewed paper-only test state",
        )
        self.assertFalse(state["active"])
        self.assertEqual(state["sequence"], 2)
        self.assertFalse(PaperSafetyLatch(self.path).read()["active"])

    def test_corrupt_or_tampered_state_fails_closed(self):
        self.latch.activate("test")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["active"] = False
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(SafetyLatchError, "INVALID_OR_TAMPERED"):
            self.latch.read()

    def test_reset_cannot_create_missing_state(self):
        with self.assertRaisesRegex(SafetyLatchError, "MISSING"):
            self.latch.reset(
                acknowledgement=PaperSafetyLatch.reset_acknowledgement(),
                reason="should not create a permissive state",
            )


if __name__ == "__main__":
    unittest.main()
