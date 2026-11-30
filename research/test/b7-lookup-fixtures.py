"""Offline generator and independent score checks, with a temporary fixture seed."""

import csv
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from PIL import Image

RESEARCH = Path(__file__).resolve().parents[1]
GENERATOR = RESEARCH / "tools/b7-lookup-fresh.py"
SCORER = RESEARCH / "tools/b7-lookup-score.py"
FONT = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
OLD = RESEARCH / "results/b7-original-requery"
FIXTURE_SEED = 12345


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf8", newline="\n")


class FixtureCorpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not GENERATOR.is_file():
            raise AssertionError("fresh lookup generator is missing")
        spec = importlib.util.spec_from_file_location("fresh", GENERATOR)
        cls.generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.generator)
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.corpus = cls.root / "fixture-corpus"
        cls.generator.generate(cls.corpus, FONT, seed=FIXTURE_SEED)


class GeneratorFixtures(FixtureCorpus):
    def test_frozen_design_balance_and_disjointness(self):
        manifest = load(self.corpus / "manifest.json")
        ledger = load(self.corpus / "ledger-gold.json")
        old_manifest = load(OLD / "manifest.json")
        old_ledger = load(OLD / "ledger-gold.json")
        self.assertEqual(manifest["pins"], old_manifest["pins"])
        self.assertEqual(ledger["seed"], FIXTURE_SEED)
        self.assertEqual(ledger["fontSha256"], digest(FONT))
        self.assertEqual(len(manifest["pages"]), 24)
        counts = Counter((p["stratum"], p["layout"], bool(p["printedTotal"])) for p in ledger["pages"])
        self.assertEqual(Counter(counts.values()), {2: 12})
        positions = {
            ("plain", "dispatch"): [0, 1, 2, 5], ("plain", "storage"): [0, 1, 3, 4],
            ("label_only", "dispatch"): [1, 2, 3, 4], ("label_only", "storage"): [0, 2, 3, 5],
            ("numeric_decoy", "dispatch"): [0, 3, 4, 5], ("numeric_decoy", "storage"): [1, 2, 4, 5],
        }
        for cell, expected in positions.items():
            self.assertEqual(sorted(p["targetRow"] for p in ledger["pages"]
                                    if (p["stratum"], p["layout"]) == cell), expected)
        hashes = {p["sha256"] for p in manifest["pages"]}
        self.assertEqual(len(hashes), 24)
        self.assertTrue(hashes.isdisjoint(p["sha256"] for p in old_manifest["pages"]))

        def vectors(pages):
            return {tuple(sorted((r["site"], r["units"]) for r in p["rows"])) for p in pages}

        self.assertEqual(len(vectors(ledger["pages"])), 24)
        self.assertTrue(vectors(ledger["pages"]).isdisjoint(vectors(old_ledger["pages"])))

    def test_actual_ink_geometry_and_subtitle_clear(self):
        manifest = load(self.corpus / "manifest.json")
        ledger = load(self.corpus / "ledger-gold.json")
        for public, gold in zip(manifest["pages"], ledger["pages"], strict=True):
            self.assertEqual(digest(self.corpus / public["file"]), gold["sourceSha256"])
            self.assertEqual(public["sha256"], gold["sourceSha256"])
            self.assertEqual(len(public["questions"]), 2)
            self.assertEqual([q["text"] for q in public["questions"] if q["id"] == gold["lookupId"]],
                             [f'How many units are listed for {gold["site"]}?'])
            with Image.open(self.corpus / public["file"]) as image:
                gray = image.convert("L")
            y = 302 + 63 * gold["targetRow"]
            if gold["layout"] == "dispatch":
                left, right = 96, 537
            else:
                left, right = 154, 616
            for key, (x0, x1) in [("siteBox", (left, right)), ("unitsBox", (right, 852))]:
                ink = gray.crop((x0, y, x1, y + 41)).point(lambda pixel: 255 if pixel < 128 else 0)
                x, top, end, bottom = ink.getbbox()
                self.assertEqual(gold[key], [x0 + x, y + top, end - x, bottom - top])
            if gold["stratum"] != "plain":
                self.assertIsNone(gray.crop((left, 143, 852, 159))
                                  .point(lambda pixel: 255 if pixel < 128 else 0).getbbox())
            if gold["stratum"] == "numeric_decoy":
                self.assertIn(gold["routingCode"], range(1000, 10000))
                self.assertLess(gray.crop((left, 160, 852, 189)).getextrema()[0], 128)

    def test_repeat_is_identical_and_output_must_be_new(self):
        repeat = self.root / "repeat"
        self.generator.generate(repeat, FONT, seed=FIXTURE_SEED)
        self.assertEqual({p.relative_to(self.corpus): digest(p) for p in self.corpus.rglob("*") if p.is_file()},
                         {p.relative_to(repeat): digest(p) for p in repeat.rglob("*") if p.is_file()})
        with self.assertRaises(FileExistsError):
            self.generator.generate(repeat, FONT, seed=FIXTURE_SEED)


class ScorerFixtures(FixtureCorpus):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.input = self.work / "corpus"
        shutil.copytree(self.corpus, self.input)
        self.prepared = self.work / "prepared"
        (self.prepared / "images").mkdir(parents=True)
        self.views = self.prepared / "views.jsonl"
        self.trace = self.work / "decisions.jsonl"
        self.out = self.work / "score"
        self.view_rows, self.decisions = [], []
        manifest = load(self.input / "manifest.json")
        ledger = load(self.input / "ledger-gold.json")
        for index, (public, gold) in enumerate(zip(manifest["pages"], ledger["pages"], strict=True)):
            source = self.input / public["file"]
            shutil.copyfile(source, self.prepared / public["file"])
            original = self.stage(public["file"], "original", (0, 0, 960, 880))
            x, y, width, height = gold["siteBox"]
            ux, uy, uw, uh = gold["unitsBox"]
            left, top = min(x, ux), min(y, uy)
            right, bottom = max(x + width, ux + uw), max(y + height, uy + uh)
            regions = [(left + 1, top, right, bottom), (left, top, right - 1, bottom),
                       (left, bottom, right, bottom + 10)]
            for prompt in public["questions"]:
                qid, question = prompt["id"], prompt["text"]
                lookup = qid == gold["lookupId"]
                first = original
                if lookup and index < 4:
                    region = regions[index] if index < 3 else (left, top, right, bottom)
                    file = f"images/{qid}.jpg"
                    with Image.open(source) as image:
                        image.crop(region).save(self.prepared / file)
                    first = self.stage(file, "crop", region)
                shared = dict(id=qid, pageId=public["id"], question=question, sourceSha256=public["sha256"])
                self.view_rows.append(dict(shared, first=first, original=original, retry=False))
                if lookup:
                    words, pair_count, action, reason = [], None, "keep", "original"
                    if index == 0:
                        action, reason = "fallback", "ocr_error"
                    elif index == 1:
                        pair_count, action, reason = 0, "fallback", "no_pair"
                    elif index == 2:
                        words = [{"text": gold["site"], "box": [1, 0, 4, 6]},
                                 {"text": "4567", "box": [5, 3, 4, 6]},
                                 {"text": "19", "box": [9, 3, 0, 6]}]
                        pair_count, reason = 1, "unique_pair"
                    elif index == 3:
                        words = [{"text": gold["site"], "box": [1, 0, 4, 6]},
                                 {"text": "9", "box": [5, 3, 4, 6]},
                                 {"text": "9", "box": [12, 3, 4, 6]}]
                        pair_count, action, reason = 2, "fallback", "multiple_pairs"
                    self.decisions.append(dict(shared, firstSha256=first["sha256"], firstKind=first["kind"],
                                               words=words, pairCount=pair_count, action=action, reason=reason))
        self.original_bytes = [(self.prepared / p["file"]).stat().st_size for p in manifest["pages"]]

    def stage(self, file, kind, bounds):
        left, top, right, bottom = bounds
        width, height = right - left, bottom - top
        return dict(kind=kind, file=file, sha256=digest(self.prepared / file), width=width, height=height,
                    region=dict(left=left, top=top, width=width, height=height),
                    mime="image/jpeg" if kind == "crop" else "image/png")

    def score(self, accepted=True):
        self.assertTrue(SCORER.is_file(), "independent lookup scorer is missing")
        jsonl(self.views, self.view_rows)
        jsonl(self.trace, self.decisions)
        result = subprocess.run([sys.executable, "-B", str(SCORER), "--corpus", str(self.input),
                                 "--views", str(self.views), "--decisions", str(self.trace),
                                 "--out", str(self.out)], capture_output=True, text=True)
        if accepted:
            self.assertEqual(result.returncode, 0, result.stderr)
            return load(self.out / "summary.json")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.out.exists())
        return result.stderr

    def test_partial_ink_failure_cost_and_oracle(self):
        report = self.score()
        total = report["total"]
        self.assertEqual((total["n"], total["initial_both"], total["original_first"], total["ocr_errors"]),
                         (24, 21, 20, 1))
        self.assertEqual(total["missing_evidence"], {"label_only": 1, "value_only": 1, "neither": 1})
        policies = total["policies"]
        expected = {
            "baseline": (21, 0, 0, 0, 0),
            "candidate": (23, 2, 3, 1, sum(self.original_bytes[i] for i in (0, 1, 3))),
            "always_original": (24, 3, 4, 1, sum(self.original_bytes[:4])),
            "oracle": (24, 3, 3, 0, sum(self.original_bytes[:3])),
            "error_as_keep": (22, 1, 2, 1, sum(self.original_bytes[i] for i in (1, 3))),
        }
        for policy, counts in expected.items():
            row = policies[policy]
            self.assertEqual(tuple(row[k] for k in ("final_both", "recovered", "extra_requests",
                                                    "redundant", "extra_original_bytes")), counts)
            self.assertEqual(row["missed_opportunities"], 24 - counts[0])
            self.assertEqual(row["recovery_fraction"], counts[1] / 3)
        for group in report["by_stratum_layout"].values():
            if group["opportunities"] == 0:
                self.assertIsNone(group["policies"]["candidate"]["recovery_fraction"])
        raw_csv = (self.out / "observations.csv").read_bytes()
        self.assertNotIn(b"\r", raw_csv)
        self.assertEqual(len(list(csv.DictReader(raw_csv.decode("utf8").splitlines()))), 24)

    def test_bad_trace_or_missing_duplicate_rows_do_not_publish(self):
        self.decisions[2]["pairCount"] = 2
        self.assertIn("trace", self.score(False))
        self.decisions[2]["pairCount"] = 1
        self.decisions[2]["words"][0]["box"][0] = -1
        self.assertIn("word box", self.score(False))
        self.decisions[2]["words"][0]["box"][0] = 1
        self.decisions[2]["words"][2]["box"][0] = 961
        self.assertIn("word box", self.score(False))
        self.decisions[2]["words"][2]["box"][0] = 9
        first_sha = self.decisions[2]["firstSha256"]
        self.decisions[2]["firstSha256"] = "0" * 64
        self.assertIn("first-stage kind or SHA", self.score(False))
        self.decisions[2]["firstSha256"] = first_sha
        self.decisions[-1] = self.decisions[0]
        self.assertIn("duplicate", self.score(False))
        self.decisions.pop()
        self.assertIn("roster", self.score(False))

    def test_changed_png_region_and_gold_rectangle_rejected(self):
        crop = next(row["first"] for row in self.view_rows if row["first"]["kind"] == "crop")
        crop["region"]["left"] = 960
        self.assertIn("region", self.score(False))
        crop["region"]["left"] = 0
        # Restore valid metadata before testing the PNG and tight-box gates.
        gold = load(self.input / "ledger-gold.json")
        crop["region"]["left"] = min(gold["pages"][0]["siteBox"][0], gold["pages"][0]["unitsBox"][0]) + 1
        jpeg = self.prepared / crop["file"]
        jpeg_raw = jpeg.read_bytes()
        jpeg.write_bytes(jpeg_raw + b"corrupt")
        self.assertIn("SHA", self.score(False))
        jpeg.write_bytes(jpeg_raw)
        png = self.input / "images/p01.png"
        raw = png.read_bytes()
        png.write_bytes(raw + b"corrupt")
        self.assertIn("SHA", self.score(False))
        png.write_bytes(raw)
        gold["pages"][0]["siteBox"][2] += 1
        (self.input / "ledger-gold.json").write_text(json.dumps(gold), encoding="utf8")
        self.assertIn("ink", self.score(False))

    def test_incomplete_preparation_receipt_is_rejected(self):
        path = self.prepared / "receipt.json"
        manifest_path = self.input / "manifest.json"
        receipt = dict(manifestSha256=digest(manifest_path), pins=load(manifest_path)["pins"],
                       counts=dict(pages=24, indexCalls=24, selectorReads=24, originalCalls=24,
                                   questions=48, cropCalls=4, retries=0))
        receipt["counts"]["cropCalls"] = 3
        path.write_text(json.dumps(receipt), encoding="utf8")
        self.assertIn("invalid prepared view receipt", self.score(False))
        receipt["counts"]["cropCalls"] = 4
        path.write_text(json.dumps(receipt), encoding="utf8")
        self.assertEqual(self.score()["input_sha256_lf"]["prepared_receipt"], digest(path))


if __name__ == "__main__":
    unittest.main()
