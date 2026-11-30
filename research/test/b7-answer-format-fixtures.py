#!/usr/bin/env python3
"""Offline fixtures for the frozen B7 answer-format rubric."""
import csv
import json
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


RESEARCH = Path(__file__).resolve().parents[1]
CLI = RESEARCH / "tools" / "b7-answer-format.py"
RESULTS = RESEARCH / "results"


def run_cli(root, out):
    return subprocess.run(
        [sys.executable, "-B", str(CLI), "--results-root", str(root), "--out", str(out)],
        encoding="utf-8", capture_output=True,
    )


class Extraction(unittest.TestCase):
    def test_frozen_cases(self):
        self.assertTrue(CLI.is_file(), "The B7 diagnostic CLI is missing")
        extract = runpy.run_path(str(CLI))["extract"]
        cases = [
            ("\ufeff \u2003 1,042 \n\ufeff", "sum", "atomic", "1,042", "1042", "atom"),
            ("0", "lookup", "atomic", "0", "0", "atom"),
            ("mApLe", "max", "atomic", "mApLe", "MAPLE", "atom"),
            ("BIRCH", "lookup", "atomic", "BIRCH", "BIRCH", "wrong_domain"),
            ("1,042", "max", "atomic", "1,042", "1042", "wrong_domain"),
            ("007", "sum", "atomic", "007", "007", "wrong_domain"),
            ("+7", "sum", "atomic", "+7", "+7", "wrong_domain"),
            ("-5", "sum", "atomic", "-5", "-5", "wrong_domain"),
            ("7.0", "sum", "atomic", "7.0", "7.0", "wrong_domain"),
            ("\uff17", "sum", "atomic", "\uff17", "\uff17", "wrong_domain"),
            ("Answer: **007**.", "sum", "indeterminate", "", "", "unsupported"),
            ("Answer: -5", "sum", "indeterminate", "", "", "unsupported"),
            ("1,04", "sum", "indeterminate", "", "", "unsupported"),
            ("Answer: 2, 3", "sum", "indeterminate", "", "", "unsupported"),
            ("The answer is 5 and 7", "sum", "indeterminate", "", "", "unsupported"),
            ("Answer: **ELM**.", "max", "decorated", "ELM", "ELM", "conclusion"),
            ("The answer is \u006041\u0060.", "lookup", "decorated", "41", "41", "conclusion"),
            ("Answer: Answer: 9", "sum", "indeterminate", "", "", "unsupported"),
            ("Answer: **42.**", "sum", "indeterminate", "", "", "unsupported"),
            ("Answer: 42..", "sum", "indeterminate", "", "", "unsupported"),
            ("**\u006042\u0060**", "sum", "indeterminate", "", "", "unsupported"),
            ("The answer island 7", "sum", "indeterminate", "", "", "unsupported"),
            ("The answer is7", "sum", "indeterminate", "", "", "unsupported"),
            ("Rows visible\r\n\r 12 \r", "sum", "decorated", "12", "12", "conclusion"),
            ("(1,000 + 12) x 2 = 9", "sum", "decorated", "9", "9", "equation"),
            ("2 * 2 = 9", "lookup", "decorated", "9", "9", "equation"),
            ("2*2=9", "max", "decorated", "9", "9", "wrong_domain"),
            ("2 + 2 = 4.", "sum", "indeterminate", "", "", "unsupported"),
            ("2 + 2 = 4 = 4", "sum", "indeterminate", "", "", "unsupported"),
            ("(20) = 20", "sum", "indeterminate", "", "", "unsupported"),
            ("2 \u00d7 3 = 6", "sum", "indeterminate", "", "", "unsupported"),
            ("There were 79", "sum", "indeterminate", "", "", "unsupported"),
            ("79\nTherefore the sheet is complete.", "sum", "indeterminate", "", "", "unsupported"),
            ("1,200\nAnswer: 1200.", "sum", "decorated", "1200", "1200", "conclusion"),
            ("2 + 2 = 4\nAnswer: 5", "sum", "decorated", "5", "5", "conclusion"),
            ("Answer: 2\nAnswer: 3", "sum", "indeterminate", "", "", "conflict"),
            ("**2**\n3", "sum", "indeterminate", "", "", "conflict"),
            ("**ELM**\nBIRCH", "max", "indeterminate", "", "", "conflict"),
            ("\ufeff \n\t", "sum", "indeterminate", "", "", "blank"),
            ("UNREADABLE: crop shows ELM and 7.", "max", "unreadable", "", "", "marker"),
            ("unreadable image. Answer: **ELM**.", "max", "indeterminate", "", "", "conflict"),
            ("UNREADABLE: The answer is ELM, maybe.", "max", "unreadable", "", "", "marker"),
            ("unreadable image.\nAnswer: ELM", "max", "indeterminate", "", "", "conflict"),
            ("unreadable image.\nAnswer: ELM\nTrailing comment", "max", "indeterminate", "", "", "conflict"),
            ("ELM\nUNREADABLE", "max", "indeterminate", "", "", "conflict"),
            ("Rows unclear\nUNREADABLE", "max", "unreadable", "", "", "marker"),
            ("Unreadableish\nELM", "max", "decorated", "ELM", "ELM", "conclusion"),
            ("The unreadable row ends here.\nELM", "max", "decorated", "ELM", "ELM", "conclusion"),
        ]
        for raw, question_type, *expected in cases:
            with self.subTest(raw=raw, question_type=question_type):
                record = extract(raw, question_type)
                self.assertEqual(
                    [record[key] for key in ("format_class", "candidate_raw", "candidate_norm", "reason")],
                    expected,
                )


class FrozenSources(unittest.TestCase):
    def test_reproducible_cli_and_artifact_contract(self):
        with tempfile.TemporaryDirectory() as scratch:
            first = Path(scratch) / "first"
            second = Path(scratch) / "second"
            for out in (first, second):
                result = run_cli(RESULTS, out)
                self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("observations.csv", "summary.json", "model-stage-errors.csv", "model-type-effect-cost.csv"):
                original = (first / name).read_bytes()
                self.assertEqual(original, (second / name).read_bytes())
                self.assertNotIn(b"\r\n", original)
            with (first / "observations.csv").open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 288)
            self.assertEqual(len({(r["model"], r["id"], r["stage"]) for r in rows}), 288)
            self.assertEqual(sum(r["is_final"] == "true" for r in rows), 192)
            self.assertTrue(all(
                r[field] in ("true", "false")
                for r in rows for field in ("strict_correct", "value_correct", "is_final")
            ))
            summary = json.loads((first / "summary.json").read_bytes())
            for filename, summary_key, header, order_field, expected_order in (
                (
                    "model-stage-errors.csv", "stage_matrices",
                    "model,stage,n,correct_value_only,correct_value_extra,incorrect_value,"
                    "unreadable,indeterminate,strict_correct,value_correct",
                    "stage", ["first", "retry", "final"],
                ),
                (
                    "model-type-effect-cost.csv", "model_type_effects",
                    "model,question_type,n,n_retry,strict_first,strict_final,strict_recovered,"
                    "strict_regressed,value_first,value_final,value_recovered,value_regressed,"
                    "first_cost_nanousd,retry_cost_nanousd,total_cost_nanousd",
                    "question_type", ["sum", "max", "lookup"],
                ),
            ):
                with (first / filename).open(encoding="utf-8", newline="") as handle:
                    table = csv.DictReader(handle)
                    self.assertEqual(table.fieldnames, header.split(","))
                    actual = list(table)
                self.assertEqual(len(actual), 12)
                self.assertEqual([row[order_field] for row in actual], expected_order * 4)
                self.assertEqual(actual, [
                    {key: str(value) for key, value in row.items()}
                    for row in summary[summary_key]
                ])
            self.assertEqual(len(summary["stage_matrices"]), 12)
            self.assertEqual(len(summary["model_type_effects"]), 12)
            self.assertEqual(len(summary["trace_sha256"]), 64)
            self.assertTrue(summary["rubric"]["manifest_matches_committed_rubric"])
            self.assertEqual(summary["reconciliation"]["actual_calls"], 288)
            self.assertEqual(summary["reconciliation"]["final_rows"], 192)
            self.assertEqual(sum(int(r["cost_nanousd"]) for r in rows), 700344500)
            self.assertEqual(run_cli(RESULTS, first).returncode, 1)

    def test_wal_requires_matching_reservation_and_preserves_blank_response(self):
        code = runpy.run_path(str(CLI))
        base = RESULTS / "b7-original-requery"
        def load(name):
            return [json.loads(line) for line in (base / name).read_bytes().splitlines()]

        calls = code["roster"]({row["id"]: row for row in load("views.jsonl")})
        records = load("journal.jsonl")
        models = code["ORIGINAL_PROVIDERS"]
        freeze_sha = "c24ce18119201e07427e85016dd028f569fea425a5965f9366c418e5eeb49eb9"
        initial, response, *later = records
        for altered, message in (
            ([initial, initial, response, *later], "duplicate reservation"),
            ([initial, response, response, *later], "duplicate response"),
            ([response, *later], "missing reserve"),
            ([initial, dict(response, payloadSha256="1" * 64), *later], "payload hash"),
            ([initial, dict(response, imageSha256="1" * 64), *later], "image hash"),
            (records[:-1], "incomplete reservation/response roster"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(code["Invalid"], message):
                    code["read_journal"](altered, models, calls, "", freeze_sha)
        blank = [initial, dict(response, text=""), *later]
        settled, _ = code["read_journal"](blank, models, calls, "", freeze_sha)
        actual = settled[response["model"]][response["id"], response["stage"]]["text"]
        self.assertEqual(actual, "")

    def test_tampered_rubric_pin_rejected_even_with_matching_manifest_fingerprint(self):
        code = runpy.run_path(str(CLI))
        load_inputs = code["load_inputs"]
        relative = Path("b7-answer-format") / "inputs.json"
        approved = (RESULTS / relative).read_bytes()
        stale = "17108dd18969fc86f04a4e0ad941fd1caef8c6ffea1c365aae3e010ee9c06f88"
        rubric_pin = json.loads(approved)["rubricSha256LF"]
        tampered = approved.replace(rubric_pin.encode("ascii"), stale.encode("ascii"))
        self.assertNotEqual(tampered, approved)
        with tempfile.TemporaryDirectory() as scratch:
            scratch = Path(scratch)
            root = scratch / "results"
            for name in ("b7-answer-format", "b7-original-requery", "b7-advanced-readers"):
                shutil.copytree(RESULTS / name, root / name, ignore=shutil.ignore_patterns("images"))
            (root / relative).write_bytes(tampered)

            # Simulate a separately updated manifest fingerprint to exercise the inner rubric check.
            with patch.dict(load_inputs.__globals__, {"PINS_SHA256": code["hash_lf"](tampered)}):
                with self.assertRaisesRegex(code["Invalid"], "rubricSha256LF"):
                    load_inputs(root)

            out = scratch / "out"
            result = run_cli(root, out)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("inputs.json", result.stderr)
            self.assertFalse(out.exists())

    def test_missing_altered_and_duplicate_sources_do_not_create_output(self):
        journal = Path("b7-original-requery") / "journal.jsonl"
        manifest = Path("b7-answer-format") / "inputs.json"
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / "results"
            for name in ("b7-answer-format", "b7-original-requery", "b7-advanced-readers"):
                shutil.copytree(RESULTS / name, root / name, ignore=shutil.ignore_patterns("images"))
            journal_bytes = (root / journal).read_bytes()
            for name, relative, content in (
                ("missing", journal, None),
                ("altered", journal, journal_bytes.replace(b'"text":"168"', b'"text":"169"', 1)),
                ("duplicate", journal, journal_bytes + journal_bytes.splitlines()[0] + b"\n"),
                ("rewritten pins", manifest, (root / manifest).read_bytes() + b"\n"),
            ):
                with self.subTest(name=name):
                    path = root / relative
                    original = path.read_bytes()
                    try:
                        if content is None:
                            path.unlink()
                        else:
                            self.assertNotEqual(content, original)
                            path.write_bytes(content)
                        out = Path(scratch) / "out"
                        result = run_cli(root, out)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn(relative.name, result.stderr)
                        self.assertFalse(out.exists())
                    finally:
                        path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
