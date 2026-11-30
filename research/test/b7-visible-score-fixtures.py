"""Tests for the visible-quantity alignment and conditional denominators."""

import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "vqscore", Path(__file__).resolve().parents[1] / "tools/b7-visible-score.py"
)
vq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vq)


class VisibleScoreTest(unittest.TestCase):
    def test_centers_half_open_and_scale(self):
        self.assertTrue(vq.aligned([0, 0, 6, 6], [101, 201, 2, 2], (100, 200, 3)))
        self.assertFalse(vq.aligned([6, 6, 6, 6], [101, 201, 2, 2], (100, 200, 3)))
        self.assertTrue(vq.aligned([0, 0, 2, 2], [1, 1, 1, 1], (0, 0, 1)))

    def test_token_identity_not_just_value(self):
        def word(text, x, w=12):
            return {"text": text, "box": [x, 10, w, 10]}

        words = [word("BIRCH", 0, 35), word("123", 70, 20), word("(order", 95), word("ID)", 110, 17)]
        gold = {"site": "BIRCH", "units": 123}
        ink = [word("BIRCH", 0, 35), word("123", 70, 20), word("(order", 95), word("ID)", 110, 17)]
        r = vq.recognition(words, gold, ink, (0, 0, 1))
        self.assertTrue(r["joint"])
        self.assertEqual(r["window"], ["order", "id"])
        wrong = [dict(w) for w in ink]
        wrong[-1] = word("ID)", 150)
        self.assertFalse(vq.recognition(words, gold, wrong, (0, 0, 1))["joint"])
        self.assertFalse(vq.recognition(words, {"site": "BIRCH", "units": 132}, ink, (0, 0, 1))["joint"])
        missing = [word("BIRCH", 0, 35), word("12x", 70, 20), word("ID)", 110, 17)]
        self.assertFalse(vq.recognition(missing, gold, ink, (0, 0, 1))["joint"])

    def test_qualified_and_implicit(self):
        words = [
            {"text": t, "box": [x, 10, w, 10]}
            for t, x, w in [
                ("BIRCH", 0, 35),
                ("123", 70, 20),
                ("units", 91, 16),
                ("(order", 108, 19),
                ("ID)", 130, 12),
            ]
        ]
        g = {"site": "BIRCH", "units": 123}
        self.assertTrue(vq.recognition(words, g, words, (0, 0, 1))["unit_before"])
        implicit = [*words[:2], {"text": "(waybill)", "box": [93, 10, 40, 10]}]
        self.assertIsNone(vq.recognition(implicit, g, implicit, (0, 0, 1))["joint"])

    def test_null_rates_and_nonexposed_false_requests(self):
        self.assertIsNone(vq.aggregate([])["trigger_rate_among_joint"])
        r = {
            "adequate": True,
            "amount_ok": True,
            "joint": False,
            "unit_before": False,
            "context_reason": "reference_cue",
            "legacy_action": "keep",
            "context_action": "fallback",
            "bytes_original": 90,
            "error": False,
        }
        m = vq.aggregate([r])
        self.assertIsNone(m["trigger_rate_among_joint"])
        self.assertEqual(
            (m["reference_cue_all"], m["reference_cue_joint"], m["additional_original_bytes"]), (1, 0, 90)
        )


if __name__ == "__main__":
    unittest.main()
