"""Exercise scoring without provider calls or measured responses."""

import copy
import json
import runpy
import unittest
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1]
DATA = RESEARCH / "results/b7-original-requery"
VERIFY = runpy.run_path(str(RESEARCH / "tools/b7-verify.py"))


class PairedDiagnostics(unittest.TestCase):
    def setUp(self):
        m = json.loads((DATA / "manifest.json").read_bytes())
        g = json.loads((DATA / "ledger-gold.json").read_bytes())
        self.questions = VERIFY["load_dataset"](m, g, DATA)
        self.records = []
        self.events = []
        broad = 0
        for qid, q in self.questions.items():
            original = dict(
                kind="original",
                sha256=q["sha"],
                width=960,
                height=880,
                region=dict(left=0, top=0, width=960, height=880),
            )
            crop = dict(
                kind="crop",
                sha256="0" * 64,
                width=400,
                height=160,
                region=dict(left=0, top=32, width=400, height=160),
            )
            retried = q["type"] != "lookup"
            first = crop if retried else original
            self.records.append(
                dict(
                    id=qid,
                    pageId=q["pageId"],
                    question=q["text"],
                    sourceSha256=q["sha"],
                    first=first,
                    original=original,
                    retry=retried,
                )
            )
            for stage in ["first", "retry"] if retried else ["first"]:
                image = first if stage == "first" else original
                event = dict(
                    id=qid,
                    stage=stage,
                    provider="openai",
                    model=VERIFY["MODELS"]["openai"],
                    imageSha256=image["sha256"],
                )
                self.events.append(
                    dict(**event, event="reserved", reserveMicroUSD=4150)
                )
                correct = not retried or (
                    (broad % 4 in (1, 2)) if stage == "first" else (broad % 4 in (0, 2))
                )
                self.events.append(
                    dict(
                        **event,
                        event="response",
                        text=q["answer"] if correct else "UNREADABLE",
                        usage=dict(
                            inputTokens=500, outputTokens=3, cachedInputTokens=0
                        ),
                    )
                )
            broad += int(retried)

    def test_all_four_transitions_and_no_net_gain(self):
        views = VERIFY["load_views"](self.records, self.questions)
        responses = VERIFY["load_journal"](self.events, views, "openai")
        rows = VERIFY["score_rows"](self.questions, views, responses)
        total = VERIFY["totals"](rows)
        self.assertEqual(
            [
                total[k]
                for k in ("recovered", "regressed", "stableRight", "stableWrong")
            ],
            [6, 6, 30, 6],
        )
        self.assertEqual(total["nonImproving"], 18)
        self.assertIsNone(total["extraCallsPerNetRecovery"])

    def test_wrong_crop_size_or_wrong_retry_is_rejected(self):
        first_crop = next(i for i, r in enumerate(self.records) if r["retry"])
        for key in ("geometry", "retry"):
            altered = copy.deepcopy(self.records)
            if key == "geometry":
                altered[first_crop]["first"]["width"] += 1
            else:
                altered[first_crop]["retry"] = False
            with self.assertRaises(VERIFY["Invalid"]):
                VERIFY["load_views"](altered, self.questions)

    def test_incomplete_attempt_and_wrong_hash_are_rejected(self):
        views = VERIFY["load_views"](self.records, self.questions)
        with self.assertRaises(VERIFY["Invalid"]):
            VERIFY["load_journal"](self.events[:-1], views, "openai")
        self.events[1]["imageSha256"] = "1" * 64
        with self.assertRaises(VERIFY["Invalid"]):
            VERIFY["load_journal"](self.events, views, "openai")


if __name__ == "__main__":
    unittest.main()
