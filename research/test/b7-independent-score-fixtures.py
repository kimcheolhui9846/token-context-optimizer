"""Offline end-to-end fixtures for the independent B7 adjudication."""
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SCORER = Path(__file__).resolve().parents[1] / "tools" / "b7-independent-score.py"
SITES = ("ASPEN", "BIRCH", "CEDAR", "ELM", "MAPLE", "PINE")


def write_json(path, data):
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def image_stage(root, name, kind, region, color):
    x, y, width, height = region
    file = f"images/{name}"
    path = root / file
    Image.new("RGB", (width, height), color).save(path)
    return dict(kind=kind, file=file, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                width=width, height=height, mime={"crop": "image/jpeg", "original": "image/png"}[kind],
                region=dict(left=x, top=y, width=width, height=height))


class ScoreFixtures(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.corpus, self.prepared = (self.root / key for key in ("corpus", "prepared"))
        public = self.corpus / "public"
        for root in (public, self.prepared):
            (root / "images").mkdir(parents=True)
        self.gold, self.pages, self.views, self.neighbor, self.context = [], [], [], [], []
        for i in range(24):
            page_id = f"p{i+1:02}"
            lookup, broad = f"q{2*i+1:03}", f"q{2*i+2:03}"
            site = SITES[i % 6]
            question = f"How many units are listed for {site}?"
            full = image_stage(public, page_id + ".png", "original", (0, 0, 960, 880), (i*10, 1, 2))
            (self.prepared / full["file"]).write_bytes((public / full["file"]).read_bytes())
            source = full["sha256"]
            self.pages.append(dict(id=page_id, file=full["file"], sha256=source,
                                   width=960, height=880, questions=[
                                       dict(id=lookup, text=question),
                                       dict(id=broad, text="What is the total number of units?")]))
            self.gold.append(dict(id=lookup, pageId=page_id, site=site, units=i*10+(i % 6),
                                  qualified=i >= 12 and i % 6 < 3, layout=["a", "b"][i//6 % 2],
                                  siteBox=[5, 5, 10, 10], unitsBox=[24, 5, 30, 10],
                                  rows=[dict(site=s, units=i*10+j) for j, s in enumerate(SITES)],
                                  sourceSha256=source, noteWords=[],
                                  **{"class": "business" if i < 12 else "quantity"}))
            original = i not in range(6)
            first = full if original else image_stage(
                self.prepared, lookup + ".jpg", "crop",
                (0, 0, 30 if i in (1, 3, 5) else 29, 10), (i*20, 1, 2))
            self.views.extend([
                dict(id=lookup, pageId=page_id, question=question, sourceSha256=source,
                     first=first, original=full, retry=False),
                dict(id=broad, pageId=page_id, question="What is the total number of units?",
                     sourceSha256=source, first=full, original=full, retry=False)])
            identity = dict(id=lookup, pageId=page_id, sourceSha256=source, firstSha256=first["sha256"])
            old_action = "fallback" if i in (2, 3, 5) else "keep"
            new_action = "fallback" if i in (0, 1, 2, 3, 5) else "keep"
            old_reason = "ocr_error" if i == 5 else "original" if original else (
                "unique_pair" if old_action == "keep" else "no_pair")
            new_reason = "reference_cue" if i in (0, 1) else old_reason
            self.neighbor.append(dict(**identity, question=question, firstKind=first["kind"],
                                      action=old_action, reason=old_reason, words=[]))
            self.context.append(dict(**identity, action=new_action, reason=new_reason, windowTokens=[]))

    def score(self):
        write_json(self.corpus / "gold.json", {"pages": self.gold})
        write_json(self.corpus / "public" / "manifest.json", {"pages": self.pages})
        write_jsonl(self.prepared / "views.jsonl", self.views)
        neighbor, context, out = (self.root / key for key in ("neighbor.jsonl", "context.jsonl", "out"))
        write_jsonl(neighbor, self.neighbor)
        write_jsonl(context, self.context)
        result = subprocess.run(
            [sys.executable, "-B", str(SCORER), "--corpus", str(self.corpus), "--prepared",
             str(self.prepared), "--neighbor", str(neighbor), "--context", str(context),
             "--out", str(out)], capture_output=True, text=True, check=False)
        self.assertTrue((out / "summary.json").is_file(), result.stderr)
        with (out / "observations.csv").open(encoding="utf-8", newline="") as handle:
            rows = {row["id"]: row for row in csv.DictReader(handle)}
        summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 24)
        self.assertEqual(result.returncode, 0 if summary["status"] == "complete" else 1, result.stderr)
        return summary, rows

    def test_paired_outcomes_half_open_coverage_denominators_and_originals(self):
        summary, rows = self.score()
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(rows["q001"]["initial_both"], "False")
        self.assertEqual(rows["q003"]["initial_both"], "True")
        self.assertEqual(rows["q013"]["first_kind"], "original")
        total = summary["total"]
        self.assertEqual(total["opportunities"]["adequate_crop_baseline_keep"]["denominator"], 1)
        self.assertEqual(total["opportunities"]["inadequate_crop_baseline_keep"]["denominator"], 2)
        self.assertEqual(total["transitions"]["keep/request"]["inadequate"], 1)
        self.assertEqual(total["transitions"]["keep/request"]["adequate"], 1)
        self.assertEqual(total["transitions"]["keep/keep"]["inadequate"], 1)
        self.assertEqual(total["transitions"]["request/request"]["inadequate"], 1)
        self.assertEqual(total["policies"]["#182"]["projected_terminal_evidence"], 22)
        self.assertEqual(total["policies"]["#184"]["projected_terminal_evidence"], 23)
        self.assertEqual(total["policies"]["#184"]["false_keeps"], 1)
        self.assertEqual(total["policies"]["#184"]["redundant_requests"], 3)
        self.assertEqual(total["policies"]["#184"]["requests"], 5)
        expected_bytes = sum((self.corpus / "public" / f"images/p{i:02}.png").stat().st_size
                             for i in (1, 2, 3, 4, 6))
        self.assertEqual(total["policies"]["#184"]["projected_original_bytes"], expected_bytes)
        self.assertEqual(summary["ocr_error_ids"], ["q011"])
        self.assertEqual(summary["realized_original_reader_sends"], 0)
        self.assertIsNone(summary["by_class"]["quantity"]["opportunities"]
                          ["adequate_crop_baseline_keep"]["fraction"])
        self.assertEqual(summary["by_true_qualifier"]["true"]["n"], 6)

    def test_missing_rows_remain_unknown_even_if_other_policy_ran(self):
        self.context.pop(0)
        self.views.pop(4)
        summary, rows = self.score()
        self.assertEqual(summary["status"], "incomplete")
        self.assertEqual(summary["technical_failure_ids"], ["q001", "q005"])
        self.assertIsNone(summary["total"]["policies"])
        self.assertEqual(rows["q001"]["neighbor_action"], "keep")
        self.assertEqual(rows["q001"]["context_terminal_evidence"], "")

    def test_invariants_and_hash_mismatches_invalidate_aggregates(self):
        self.neighbor.append(dict(self.neighbor[0]))
        self.context[1]["firstSha256"] = "0" * 64
        self.context[2]["action"] = "keep"
        self.context[6]["action"] = "fallback"
        self.neighbor[7]["reason"] = "ocr_error"
        self.views[8]["first"]["region"]["left"] = 958
        Path(self.prepared / "images/q007.jpg").write_bytes(b"corruption")
        summary, rows = self.score()
        self.assertEqual(summary["status"], "invalid")
        self.assertIsNone(summary["total"]["policies"])
        self.assertEqual(summary["invalid_ids"], ["q001", "q003", "q005", "q007",
                                                  "q009", "q013", "q015"])
        self.assertTrue(all(rows[qid]["status"] == "invalid" for qid in summary["invalid_ids"]))

    def test_missing_gold_and_duplicate_gold_are_invalid_but_keep_the_roster(self):
        self.gold.pop(0)
        self.gold.append(dict(self.gold[0]))
        summary, _ = self.score()
        self.assertEqual(summary["status"], "invalid")
        self.assertEqual(summary["invalid_ids"], ["q001", "q003"])

    def test_duplicate_value_vector_and_noninteger_units_are_invalid(self):
        self.gold[1]["rows"] = list(reversed(self.gold[0]["rows"]))
        self.gold[1]["units"] = 1
        self.gold[2]["units"] = 22.0
        summary, rows = self.score()
        self.assertEqual(summary["status"], "invalid")
        self.assertEqual(summary["invalid_ids"], ["q001", "q003", "q005"])
        self.assertIn("duplicate six-site vector", rows["q001"]["issues"])

    def test_separate_no_opportunity_breakdown_for_each_endpoint(self):
        summary, _ = self.score()
        opportunities = summary["total"]["opportunities"]
        self.assertEqual(opportunities["adequate_crop_baseline_keep"]["no_opportunity"],
                         {"first_original": 18, "inadequate_crop": 3, "baseline_request": 2})
        self.assertEqual(opportunities["inadequate_crop_baseline_keep"]["no_opportunity"],
                         {"first_original": 18, "adequate_crop": 3, "baseline_request": 1})
        self.assertEqual(summary["total"]["policies"]["#182"]["projected_coverage"]["denominator"], 24)


if __name__ == "__main__":
    unittest.main()
