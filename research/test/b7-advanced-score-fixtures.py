"""Offline fixtures for the B7 advanced reader scorer's CLI and public output."""

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


RESEARCH = Path(__file__).resolve().parents[1]
BASE = RESEARCH / "results/b7-original-requery"
SCORER = RESEARCH / "tools/b7-advanced-score.py"
OPUS = "claude-opus-5-5"
FABLE = "claude-fable-5-2"


class AdvancedScoreFixtures(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.counts = self.work / "counts.json"
        self.journal = self.work / "journal.jsonl"
        self.out = self.work / "scored.json"
        self.base = BASE
        gold = json.loads((BASE / "ledger-gold.json").read_bytes())
        answers = {q["id"]: q["answer"] for p in gold["pages"] for q in p["questions"]}
        self.count_data = {"model": OPUS, "counts": []}
        self.events = []
        for line in (BASE / "views.jsonl").read_bytes().splitlines():
            view = json.loads(line)
            stages = ["first", "retry"] if view["retry"] else ["first"]
            for stage in stages:
                image = view["first" if stage == "first" else "original"]
                fields = dict(id=view["id"], stage=stage, imageSha256=image["sha256"])
                self.count_data["counts"].append(dict(**fields, inputTokens=100))
                self.events.extend(
                    [
                        dict(**fields, model=OPUS, event="reserved", inputCount=100,
                             reserveInput=176, maxTokens=256),
                        dict(**fields, model=OPUS, event="response",
                             text=answers[view["id"]], stopReason="end_turn",
                             returnedModel=OPUS,
                             usage=dict(inputTokens=100, outputTokens=4, cacheReadTokens=0,
                                        cacheCreationTokens=0)),
                    ]
                )

    def run_score(self, *, raw_counts=None, model=OPUS, eol=b"\n"):
        counts = json.dumps(self.count_data, indent=2) + "\n" if raw_counts is None else raw_counts
        journal = "".join(json.dumps(event) + "\n" for event in self.events)
        for path, contents in ((self.counts, counts), (self.journal, journal)):
            path.write_bytes(contents.encode("utf-8").replace(b"\n", eol))
        return subprocess.run(
            [sys.executable, "-B", str(SCORER), "--base", str(self.base),
             "--journal", str(self.journal), "--counts", str(self.counts),
             "--model", model, "--out", str(self.out)],
            capture_output=True, text=True, check=False,
        )

    def scored(self, **kwargs):
        result = self.run_score(**kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(self.out.read_bytes())

    def rejected(self, code, **kwargs):
        result = self.run_score(**kwargs)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(code, result.stderr)
        self.assertFalse(self.out.exists())

    def test_complete_keeps_historical_normalization_and_scores_blank_retry(self):
        self.events[1].update(text='Answer:\u00a0`$1,68`', stopReason="max_tokens")
        self.events[3].update(text="UNREADABLE")
        self.events[5].update(text=" \t", stopReason="max_tokens")
        self.events[11].update(text="the answer is *cedar region*.")
        self.events[13].update(text="", stopReason="refusal")
        scored = self.scored()
        self.assertEqual(scored["status"], "complete")
        self.assertEqual(scored["window"]["expected"], {"first": 48, "retry": 24})
        self.assertEqual(scored["window"]["scoredQuestions"], 48)
        self.assertEqual(
            [row["id"] for row in scored["rows"]], [f"q{i:03}" for i in range(1, 49)]
        )
        self.assertTrue(scored["rows"][0]["firstCorrect"])
        self.assertFalse(scored["rows"][1]["finalCorrect"])
        self.assertEqual(scored["rows"][1]["finalText"], " \t")
        self.assertTrue(scored["rows"][3]["finalCorrect"])
        self.assertEqual(scored["totals"]["firstCorrect"], 46)
        self.assertEqual(scored["totals"]["finalCorrect"], 46)
        self.assertEqual(scored["totals"]["firstUnreadable"], 1)
        self.assertEqual(scored["byType"]["lookup"]["n"], 24)
        self.assertEqual(
            scored["stageOutcomes"]["first"],
            dict(responses=48, correct=46, unreadable=1, blank=1,
                 truncated=1, truncatedCorrect=1, refusal=1),
        )
        self.assertEqual(scored["stageOutcomes"]["retry"]["blank"], 1)
        self.assertEqual(scored["stageOutcomes"]["retry"]["truncated"], 1)
        self.assertEqual(scored["stageOutcomes"]["retry"]["truncatedCorrect"], 0)
        self.assertEqual(scored["costs"]["first"]["inputCostNanoUSD"], 19_200_000)
        self.assertEqual(scored["costs"]["retry"]["outputCostNanoUSD"], 1_920_000)
        self.assertEqual(scored["costs"]["total"]["costNanoUSD"], 34_560_000)
        self.assertEqual(scored["costs"]["total"]["reservedNanoUSD"], 419_328_000)
        self.assertEqual(scored["costs"]["total"]["costUpperBoundNanoUSD"], 34_560_000)
        self.assertEqual(
            scored["inputSha256LF"]["journal"], hashlib.sha256(self.journal.read_bytes()).hexdigest()
        )
        original = self.out.read_bytes()
        result = self.run_score()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("output_exists", result.stderr)
        self.assertEqual(self.out.read_bytes(), original)
        self.out = self.work / "repeat.json"
        self.scored()
        self.assertEqual(self.out.read_bytes(), original)

    def test_lf_and_crlf_inputs_produce_identical_results_without_changing_visible_text(self):
        self.base = self.work / "base"
        shutil.copytree(BASE, self.base)
        files = [self.base / name for name in ("manifest.json", "ledger-gold.json", "views.jsonl", "freeze.json")]
        canonical = {path: path.read_bytes().replace(b"\r\n", b"\n") for path in files}
        visible = "Answer:\r\n168\n"
        self.events[1]["text"] = visible
        for path, raw in canonical.items():
            path.write_bytes(raw)
        scored = self.scored()
        self.assertEqual(scored["rows"][0]["firstText"], visible)
        self.assertTrue(scored["rows"][0]["firstCorrect"])
        original = self.out.read_bytes()
        self.out = self.work / "crlf.json"
        for path, raw in canonical.items():
            path.write_bytes(raw.replace(b"\n", b"\r\n"))
        self.scored(eol=b"\r\n")
        self.assertEqual(self.out.read_bytes(), original)

    def test_terminal_partial_excludes_unanswered_retry_and_bounds_cost(self):
        self.events = self.events[:5] + [
            {**self.events[5], "event": "fatal", "httpStatus": 429,
             "billing": "unknown", "upperBoundNanoUSD": 5_824_000}
        ]
        for key in ("text", "stopReason", "usage", "returnedModel"):
            self.events[-1].pop(key)
        scored = self.scored()
        self.assertEqual(scored["status"], "incomplete")
        self.assertEqual(scored["window"]["terminal"], {"id": "q002", "stage": "retry", "event": "fatal"})
        self.assertEqual(scored["window"]["observed"], {"first": 2, "retry": 0})
        self.assertEqual(scored["window"]["scoredQuestions"], 1)
        self.assertEqual([row["id"] for row in scored["rows"]], ["q001"])
        self.assertEqual(scored["stageOutcomes"]["first"]["correct"], 2)
        self.assertEqual(scored["stageOutcomes"]["retry"]["blank"], 0)
        self.assertFalse(scored["window"]["ratesReported"])
        self.assertIsNone(scored["totals"]["extraCallsPerNetRecovery"])
        self.assertEqual(scored["costs"]["retry"]["unresolvedReserveNanoUSD"], 5_824_000)
        self.assertEqual(scored["costs"]["total"]["costNanoUSD"], 960_000)
        self.assertEqual(scored["costs"]["total"]["costUpperBoundNanoUSD"], 6_784_000)

    def test_open_reservation_and_short_settled_prefix_are_incomplete(self):
        original = self.events
        for length, terminal in [(0, None), (2, None), (5, "reserved")]:
            with self.subTest(length=length):
                self.out = self.work / f"out-{length}.json"
                self.events = original[:length]
                scored = self.scored()
                self.assertEqual(scored["status"], "incomplete")
                self.assertFalse(scored["window"]["ratesReported"])
                self.assertEqual((scored["window"]["terminal"] or {}).get("event"), terminal)

    def test_fable_has_its_own_pricing(self):
        self.count_data["model"] = FABLE
        for event in self.events:
            event["model"] = FABLE
            if event["event"] == "response":
                event["returnedModel"] = FABLE
        self.assertEqual(
            self.scored(model=FABLE)["costs"]["total"]["costNanoUSD"], 69_120_000
        )

    def test_invalid_wal_fails_closed(self):
        original = self.events
        for label, code, change in (
            ("duplicate reservation", "journal_order", lambda a: a.insert(1, a[0])),
            ("duplicate response", "journal_order", lambda a: a.insert(2, a[1])),
            ("reorder", "journal_order", lambda a: a.__setitem__(slice(0, 4), a[2:4] + a[:2])),
            ("wrong digest", "image_hash_mismatch", lambda a: a[1].update(imageSha256="0" * 64)),
            ("wrong model", "wrong_model", lambda a: a[0].update(model=FABLE)),
            ("wrong echo", "wrong_model_echo", lambda a: a[1].update(returnedModel=FABLE)),
            ("unknown event", "unknown_event", lambda a: a[1].update(event="future")),
            ("unknown schema", "unsupported_schema", lambda a: a[1].update(schema=99)),
            ("unknown stop", "unsupported_stop_reason", lambda a: a[1].update(stopReason="pause_turn")),
            ("nonzero cache read", "cache_used", lambda a: a[1]["usage"].update(cacheReadTokens=1)),
            ("nonzero cache write", "cache_used", lambda a: a[1]["usage"].update(cacheCreationTokens=1)),
            ("bad usage", "bad_type", lambda a: a[1]["usage"].update(inputTokens=True)),
            ("input over reserve", "usage_out_of_bounds", lambda a: a[1]["usage"].update(inputTokens=177)),
            ("output over reserve", "usage_out_of_bounds", lambda a: a[1]["usage"].update(outputTokens=257)),
            ("bad reserve", "reservation_mismatch", lambda a: a[0].update(reserveInput=177)),
            ("bad receipt reserve", "reservation_mismatch", lambda a: a[0].update(reserveNanoUSD=0)),
            ("bad receipt cost", "cost_mismatch", lambda a: a[1].update(costNanoUSD=5_824_001)),
            ("wrong freeze digest", "freeze_digest_mismatch", lambda a: a[1].update(freezeViewsSha256="0" * 64)),
            ("wrong payload echo", "payload_digest_mismatch", lambda a: (
                a[0].update(payloadSha256="a" * 64), a[1].update(payloadSha256="b" * 64))),
            ("bad fatal bound", "reservation_mismatch", lambda a: a.__setitem__(slice(1, None), [
                {**a[1], "event": "fatal", "upperBoundNanoUSD": 0}])),
            ("event after terminal", "event_after_terminal", lambda a: a[1].update(event="unknown")),
        ):
            with self.subTest(label=label):
                self.events = copy.deepcopy(original)
                change(self.events)
                self.rejected(code)

    def test_invalid_count_roster_fails_closed_even_with_no_wal(self):
        original = self.count_data
        self.events = []
        for label, code, change in (
            ("short", "count_roster_size", lambda c: c["counts"].pop()),
            ("duplicate", "count_order", lambda c: c["counts"].__setitem__(1, c["counts"][0])),
            ("out of order", "count_order", lambda c: c["counts"].reverse()),
            ("wrong digest", "image_hash_mismatch", lambda c: c["counts"][0].update(imageSha256="0" * 64)),
            ("extra schema", "unsupported_schema", lambda c: c.update(schema=2)),
            ("wrong model", "wrong_model", lambda c: c.update(model=FABLE)),
            ("too expensive", "preflight_cap_exceeded", lambda c: c["counts"][0].update(inputTokens=100_000)),
        ):
            with self.subTest(label=label):
                self.count_data = copy.deepcopy(original)
                change(self.count_data)
                self.rejected(code)
        self.count_data = original
        duplicate = json.dumps(original).replace('"model":', '"model": null, "model":', 1)
        self.rejected("duplicate_json_key", raw_counts=duplicate)

    def test_frozen_view_digest_is_verified_before_scoring(self):
        self.base = self.work / "base"
        shutil.copytree(BASE, self.base, ignore=shutil.ignore_patterns("images"))
        views = self.base / "views.jsonl"
        views.write_bytes(views.read_bytes() + b"\n")
        self.rejected("freeze_digest_mismatch")


if __name__ == "__main__":
    unittest.main()
