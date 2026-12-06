"""Run with python -B research/test/b6-evidence-regression.py (no image archive needed)."""

import copy
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1]
RESULTS = RESEARCH / "results/b6-product-evidence"
PLAN = json.loads((RESULTS / "plan.json").read_bytes())
SCORED = json.loads((RESULTS / "scored.json").read_bytes())
VIEW = RESULTS / "views.jsonl"
CHECK = RESEARCH / "tools/b6-product-verify.py"
independent = runpy.run_path(str(CHECK))


def verify(plan, scored):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for name, data in (("plan", plan), ("scored", scored)):
            (base / name).write_text(json.dumps(data), encoding="utf8")
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(CHECK),
                str(RESEARCH / "results/exp2-heldout"),
                str(base / "plan"),
                str(base / "scored"),
                "--views",
                str(VIEW),
            ],
            capture_output=True,
            check=False,
            text=True,
        )


class EvidenceRegression(unittest.TestCase):
    def test_actual_recorded_cases(self):
        result = verify(PLAN, SCORED)
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = {s["id"]: s for s in SCORED}
        self.assertEqual(entries["F02"]["componentRegion"]["month_label"], "none")
        self.assertEqual(
            entries["F10"]["componentRegion"]["value_with_currency"], "none"
        )
        self.assertEqual(
            entries["F16"]["componentRegion"],
            {"card_label": "full", "value": "partial"},
        )
        self.assertEqual(
            entries["C08"]["componentRegion"],
            {"row_label": "full", "value": "full", "column_header": "none"},
        )
        self.assertEqual(entries["F06"]["goldRegion"], "full")
        self.assertIsNone(entries["F15"]["goldRegion"])

    def test_edge_contact_does_not_overlap(self):
        classify = independent["classify"]
        self.assertEqual(classify((2, 3, 1, 2), (0, 0, 2, 5)), "none")
        self.assertEqual(classify((1, 3, 2, 2), (0, 0, 2, 5)), "partial")
        self.assertEqual(classify((1, 3, 1, 2), (0, 0, 2, 5)), "full")

    def test_corrupt_inputs(self):
        for field, value in (("pairedWith", "C18"), ("region", None), ("id", "C01")):
            with self.subTest(field=field):
                plan = copy.deepcopy(PLAN)
                plan["rows"][0][field] = value
                self.assertNotEqual(verify(plan, SCORED).returncode, 0)
        plan = copy.deepcopy(PLAN)
        plan["rows"][0]["modelScores"]["gpt4o"]["dCorrect"] = not plan["rows"][0][
            "modelScores"
        ]["gpt4o"]["dCorrect"]
        self.assertNotEqual(verify(plan, SCORED).returncode, 0)

    def test_score_and_rejection_mutations(self):
        scored = copy.deepcopy(SCORED)
        scored[0]["goldRegion"] = "full"
        self.assertNotEqual(verify(PLAN, scored).returncode, 0)
        scored[0].update(
            regionStatus="error",
            goldRegion=None,
            componentRegion=dict.fromkeys(scored[0]["componentRegion"]),
        )
        result = verify(PLAN, scored)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("replay status differs", result.stderr)


if __name__ == "__main__":
    unittest.main()
