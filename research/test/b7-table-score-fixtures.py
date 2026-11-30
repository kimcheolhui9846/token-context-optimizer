"""Exercise the independent table scorer using temporary synthetic pages and traces."""

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

SCORER = Path(__file__).resolve().parents[1] / "tools/b7-table-score.py"
SPEC = importlib.util.spec_from_file_location("b7_lookup_fixtures", Path(__file__).with_name("b7-lookup-fixtures.py"))
lookup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lookup)


class TableScoreFixtures(lookup.FixtureCorpus):
    stage = lookup.ScorerFixtures.stage

    def setUp(self):
        lookup.ScorerFixtures.setUp(self)
        self.column = self.work / "column.jsonl"
        self.gold = lookup.load(self.input / "ledger-gold.json")["pages"]

        # Extend #182's first four cases with an ambiguous header, inclusive
        # boundary match, aligned false keep and numeric text above the header.
        for index in range(4, 8):
            decision, gold = self.decisions[index], self.gold[index]
            view = next(row for row in self.view_rows if row["id"] == decision["id"])
            lx, ly, lw, lh = gold["siteBox"]
            nx, ny, nw, nh = gold["unitsBox"]
            left, top = min(lx, nx), min(ly, ny) - 30
            right, bottom = max(lx + lw, nx + nw), max(ly + lh, ny + nh)
            region = (left + (index == 6), top, right, bottom)
            file = f"images/{decision['id']}.jpg"
            with lookup.Image.open(self.input / f"images/{gold['id']}.png") as image:
                image.crop(region).save(self.prepared / file)
            first = view["first"] = self.stage(file, "crop", region)
            target_y = 9 if index == 7 else 15
            # Header horizontal and vertical overlap, left-edge alignment,
            # and separation from the target all hit inclusive boundaries.
            words = [
                {"text": "\ufeff SITE\t", "box": [0, 6, 8, 6]},
                {"text": "\nUNITS ", "box": [8, 9, 8, 6]},
                {"text": f" {gold['site']} ", "box": [4, target_y, 8, 6]},
                {"text": "1,234", "box": [12, target_y + 3, 7, 6]},
                {"text": "site", "box": [0, 6, 8, 6]},
                {"text": "\x1cSITE", "box": [0, 6, 8, 6]},
                {"text": "UNITS:", "box": [8, 9, 8, 6]},
                {"text": "SITE", "box": [0, 6, 0, 6]},
                {"text": "01", "box": [24, target_y + 3, 7, 6]},
            ]
            if index == 4:
                words.append(words[0].copy())  # Same geometry, distinct OCR index.
            decision.update(firstKind="crop", firstSha256=first["sha256"], words=words,
                            pairCount=1, action="keep", reason="unique_pair")

        outcomes = [
            ("fallback", "ocr_error", None), ("fallback", "no_pair", None),
            ("fallback", "no_table_header", 0), ("fallback", "multiple_pairs", None),
            ("fallback", "ambiguous_table_header", 2), ("keep", "table_column_match", 1),
            ("keep", "table_column_match", 1), ("fallback", "no_table_header", 0),
        ]
        self.columns = []
        for decision, (action, reason, count) in zip(
                self.decisions, outcomes + [("keep", "original", None)] * 16, strict=True):
            identity = {key: decision[key] for key in ("id", "pageId", "sourceSha256", "firstSha256")}
            self.columns.append(dict(identity, action=action, reason=reason, headerPairCount=count))

    def run_score(self):
        lookup.jsonl(self.views, self.view_rows)
        lookup.jsonl(self.trace, self.decisions)
        lookup.jsonl(self.column, self.columns)
        return subprocess.run(
            [sys.executable, "-B", str(SCORER), "--corpus", str(self.input),
             "--views", str(self.views), "--trace", str(self.trace), "--column",
             str(self.column), "--out", str(self.out)], capture_output=True, text=True)

    def assert_rejected(self, message):
        result = self.run_score()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.out.exists())

    def test_projected_coverage_costs_and_paired_transitions(self):
        self.assertTrue(SCORER.is_file(), "independent table scorer is missing")
        result = self.run_score()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = lookup.load(self.out / "summary.json")
        self.assertEqual(set(report), {"total", "by_stratum", "by_layout", "by_stratum_layout"})
        total = report["total"]
        self.assertEqual((total["n"], total["initial_both"], total["opportunities"], total["ocr_errors"]),
                         (24, 20, 4, 1))
        self.assertIs(total["limited_evidence"], False)
        self.assertEqual((total["newly_recovered"], total["newly_redundant"]), (1, 2))
        self.assertEqual(total["action_transitions"], {
            "keep": {"keep": 18, "fallback": 3}, "fallback": {"keep": 0, "fallback": 3},
        })
        self.assertEqual(total["coverage_discordances"],
                         [{"id": self.decisions[2]["id"], "direction": "incomplete_to_complete"}])
        expected = {
            "baseline": (20, 0, 4, 0, 0, ()),
            "neighbor": (22, 2, 2, 3, 1, (0, 1, 3)),
            "table_column": (23, 3, 1, 6, 3, (0, 1, 2, 3, 4, 7)),
            "always_original": (24, 4, 0, 8, 4, range(8)),
            "oracle": (24, 4, 0, 4, 0, (0, 1, 2, 6)),
            "error_as_keep": (22, 2, 2, 5, 3, (1, 2, 3, 4, 7)),
        }
        self.assertEqual(set(total["policies"]), set(expected))
        for policy, (both, recovered, missed, requests, redundant, indices) in expected.items():
            self.assertEqual(total["policies"][policy], dict(
                final_both=both, recovered=recovered, missed_opportunities=missed,
                extra_requests=requests, redundant=redundant,
                extra_original_bytes=sum(self.original_bytes[i] for i in indices)))

        for key in ("by_stratum", "by_layout", "by_stratum_layout"):
            groups = report[key].values()
            self.assertEqual(sum(group["n"] for group in groups), 24)
            for group in groups:
                transitions = group["action_transitions"]
                self.assertEqual(sum(sum(row.values()) for row in transitions.values()), group["n"])
                self.assertEqual(transitions["fallback"]["keep"], 0)
                self.assertEqual(transitions["keep"]["fallback"],
                                 group["newly_recovered"] + group["newly_redundant"])
                self.assertEqual(len(group["coverage_discordances"]), group["newly_recovered"])
                if group["opportunities"] == 0:
                    self.assertIs(group["limited_evidence"], True)
                    self.assertEqual(group["policies"]["oracle"]["extra_requests"], 0)

        raw = (self.out / "observations.csv").read_bytes()
        self.assertNotIn(b"\r", raw)
        rows = list(csv.DictReader(raw.decode("utf8").splitlines()))
        self.assertEqual(len(rows), 24)
        for i, (row, gold, decision, column) in enumerate(
                zip(rows, self.gold, self.decisions, self.columns, strict=True)):
            self.assertEqual(row["id"], decision["id"])
            self.assertEqual(row["page_id"], gold["id"])
            self.assertEqual(row["target_row"], str(gold["targetRow"]))
            self.assertEqual(row["site"], gold["site"])
            self.assertEqual(row["units"], str(gold["units"]))
            self.assertEqual(row["source_sha256"], decision["sourceSha256"])
            self.assertEqual(row["first_sha256"], decision["firstSha256"])
            self.assertEqual(row["original_bytes"], str(self.original_bytes[i]))
            self.assertEqual(row["initial_both"], str(i not in (0, 1, 2, 6)))
            self.assertEqual(row["legacy_action"], decision["action"])
            self.assertEqual(row["column_action"], column["action"])
            self.assertEqual(row["column_reason"], column["reason"])
            self.assertEqual(row["header_pair_count"],
                             "" if column["headerPairCount"] is None else str(column["headerPairCount"]))
            self.assertEqual(row["newly_recovered"], str(i == 2))
            self.assertEqual(row["newly_redundant"], str(i in (4, 7)))

        repeat = self.run_score()
        self.assertNotEqual(repeat.returncode, 0)
        self.assertEqual((self.out / "observations.csv").read_bytes(), raw)
        self.assertEqual(lookup.load(self.out / "summary.json"), report)

    def test_rejects_column_identity_order_roster_and_schema_tampering(self):
        first, second = self.columns[:2]
        for key, value in [("pageId", second["pageId"]), ("sourceSha256", "0" * 64),
                           ("firstSha256", "0" * 64), ("surplus", None)]:
            with self.subTest(key=key):
                self.columns[0] = dict(first, **{key: value})
                self.assert_rejected("column")
        self.columns[:2] = second, first
        self.assert_rejected("order")
        self.columns[:2] = first, first
        self.assert_rejected("duplicate")
        self.columns[:2] = first, second
        self.columns.pop()
        self.assert_rejected("roster")

    def test_rejects_inconsistent_order_even_when_both_traces_agree(self):
        self.decisions[:2] = reversed(self.decisions[:2])
        self.columns[:2] = reversed(self.columns[:2])
        self.assert_rejected("order")

    def test_rederives_header_evidence_and_rejects_boolean_count(self):
        row = self.columns[5]
        for update in (dict(headerPairCount=True), dict(headerPairCount=1.0),
                       dict(headerPairCount=2), dict(action="fallback"),
                       dict(reason="unique_pair")):
            with self.subTest(update=update):
                self.columns[5] = dict(row, **update)
                self.assert_rejected("column decision")
        self.columns[5] = row
        # The #182 action survives this edit, so the independent header rule
        # must catch the stale column decision on its own.
        self.decisions[5]["words"][0]["box"][0] += 1
        self.assert_rejected("column decision")

    def test_rejects_legacy_corruption_before_publishing(self):
        self.decisions[2]["pairCount"] = True
        self.assert_rejected("decision trace")
        self.decisions[2]["pairCount"] = 1
        self.decisions[2]["words"][0]["box"][0] = -1
        self.assert_rejected("word box")
        self.decisions[2]["words"][0]["box"][0] = 1
        self.decisions[2]["firstSha256"] = self.columns[2]["firstSha256"] = "0" * 64
        self.assert_rejected("first-stage kind or SHA")


if __name__ == "__main__":
    lookup.unittest.main()
