"""Independent boundaries for the B7 business-number pilot."""
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("context_score", Path(__file__).resolve().parents[1] / "tools/b7-number-score.py")
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)


def word(text, x, y=20, width=9, height=10):
    return {"text": text, "box": [x, y, width, height]}


class ContextFixtures(unittest.TestCase):
    def evidence(self, tail):
        return {"question": "How many units are listed for BIRCH?", "reason": "unique_pair", "action": "keep",
                "words": [word("BIRCH", 0, width=20), word("123", 35, width=20), *tail]}

    def test_protected_explicit_and_implicit(self):
        derive = lambda tail: score.derive(self.evidence(tail))
        self.assertEqual(derive([word("(Order", 70), word("ID)", 82)]), ("fallback", "reference_cue", ["order", "id"]))
        self.assertEqual(derive([word("units", 58), word("(order", 78), word("ID)", 90)])[1], "unit_before_reference")
        self.assertEqual(derive([word("waybill", 58)])[1], "no_reference_cue")
        self.assertEqual(derive([word("ID", 58), word("units", 80)])[1], "reference_cue")

    def test_inclusive_overlap_and_gap(self):
        self.assertEqual(score.derive(self.evidence([word("ID", 135, 25)]))[1], "reference_cue")
        self.assertEqual(score.derive(self.evidence([word("ID", 136, 25)]))[1], "no_reference_cue")
        self.assertEqual(score.derive(self.evidence([word("ID", 135, 26)]))[1], "no_reference_cue")
        self.assertEqual(score.derive(self.evidence([word("ID", 70, width=0)]))[2], [])

    def test_order_and_normalization(self):
        words = [word("...", 58), word("X", 59), word("Y", 59), word("z", 60), word("ID", 62)]
        self.assertEqual(score.derive(self.evidence(words))[2], ["x", "y", "z"])
        self.assertEqual(score.normalize("\ufeff(REF.) "), "ref")
        self.assertEqual(score.normalize("(İD)"), "İd")
        self.assertEqual(score.normalize("ref-erence"), "ref-erence")
        self.assertEqual(score.derive({"reason": "ocr_error", "action": "fallback"}), ("fallback", "ocr_error", []))

    def test_paired_denom_and_empty_sensitivity(self):
        def row(initial, old, new, cls, error=False):
            return dict(initial_both=initial, legacy_action=old, context_action=new, header_action="fallback",
                        original_bytes=100, first_kind="crop", page_class=cls,
                        context_reason="ocr_error" if error else "reference_cue")
        rows = [row(False,"keep","fallback","distractor"),row(True,"keep","fallback","legitimate"),
                row(False,"fallback","fallback","distractor",True),row(True,"keep","keep","legitimate")]
        group = score.aggregate(rows)
        self.assertEqual((group["newly_recovered"],group["newly_redundant"]), (1,1))
        self.assertEqual(group["policies"]["context"]["extra_original_bytes"],300)
        self.assertEqual(group["policies"]["context"]["adequate_keep_fraction"],0.5)
        self.assertEqual(group["policies"]["error_as_keep"]["final_both"],3)
        self.assertIsNone(score.aggregate([])["policies"]["context"]["rescue_fraction"])
        with self.assertRaises(ValueError):
            score.aggregate([row(False,"fallback","keep","distractor")])

if __name__ == "__main__":
    unittest.main()
