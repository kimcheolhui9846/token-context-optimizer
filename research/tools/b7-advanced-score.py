#!/usr/bin/env python3
"""Verify a public B7 advanced reader journal and score the observed window offline."""

import argparse
import hashlib
import json
import re
import runpy
import sys
from collections import Counter
from pathlib import Path

VERIFY = runpy.run_path(str(Path(__file__).with_name("b7-verify.py")))
Invalid, check, need = (VERIFY[k] for k in ("Invalid", "check", "need"))
parse, jsonl, normalize = (VERIFY[k] for k in ("parse", "jsonl", "normalize"))
STAGES = ("first", "retry")
EXPECTED = {"first": 48, "retry": 24}
# Input and output nanoUSD per token, then the lifetime arm cap in nanoUSD.
PRICES = {
    "claude-opus-5-5": (4_000, 20_000, 600_000_000),
    "claude-fable-5-2": (8_000, 40_000, 1_200_000_000),
}
BASE_PINS = {
    "manifest": ("manifestSha256", "ef268d8118adacd20439a6f5515a26b2b1ededa97b9cc9ba1876540188297582"),
    "gold": ("ledgerSha256", "d9108b52c92ecf438df33909151bca495a12207fb0f01df9ca3e3cb2c3527011"),
    "views": ("viewsSha256", "a72d141463524ead0ba4f729d892233a2d6c5c6ace7782525df3dfddf3e7173e"),
}
BASE_FILES = {
    "manifest": "manifest.json", "gold": "ledger-gold.json",
    "views": "views.jsonl", "freeze": "freeze.json",
}
MAX_TOKENS = 256
TERMINAL_EVENTS = ("fatal", "failed", "unknown")
STOP_REASONS = ("end_turn", "max_tokens", "refusal")
BLANK = re.compile(f"[{VERIFY['JS_SPACE']}]*")


def digest_lf(raw):
    """Hash JSON/JSONL with physical CRLF line endings normalized to LF.

    JSON escape sequences and decoded visible answers retain their original bytes
    and characters, respectively.
    """
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def load_base(base, raw):
    freeze = parse(raw["freeze"].decode("utf-8"), "freeze")
    for name, (field, pinned) in BASE_PINS.items():
        check(need(freeze, field, "freeze", str) == pinned, "freeze_pin_mismatch", field)
        check(
            digest_lf(raw[name]) == pinned,
            "freeze_digest_mismatch",
            name,
        )
    for field, count in (("plannedCalls", 144), ("perModelCalls", 72), ("broadRequeries", 24)):
        check(need(freeze, field, "freeze", int) == count, "freeze_roster_mismatch", field)
    manifest, gold = (
        parse(raw[name].decode("utf-8"), name) for name in ("manifest", "gold")
    )
    questions = VERIFY["load_dataset"](manifest, gold, base)
    views = VERIFY["load_views"](jsonl(raw["views"], "views"), questions)
    check(
        list(views) == [f"q{i:03}" for i in range(1, 49)]
        and all(view["first"]["kind"] == "crop" for view in views.values())
        and sum(view["retry"] for view in views.values()) == EXPECTED["retry"],
        "noncanonical_roster",
    )
    return questions, views


def load_counts(data, model, views):
    check(need(data, "model", "counts", str) == model, "wrong_model", "counts")
    counts = need(data, "counts", "counts", list)
    check(set(data) == {"model", "counts"}, "unsupported_schema", "counts")
    expected = [
        (qid, stage, view["first" if stage == "first" else "original"]["sha256"])
        for qid, view in views.items()
        for stage in (STAGES if view["retry"] else ("first",))
    ]
    check(len(counts) == len(expected), "count_roster_size")
    input_price, output_price, cap = PRICES[model]
    roster = []
    for n, ((qid, stage, image), record) in enumerate(zip(expected, counts), 1):
        where = f"counts:{n}"
        check(
            (need(record, "id", where, str), need(record, "stage", where, str))
            == (qid, stage),
            "count_order",
            where,
        )
        check(need(record, "imageSha256", where, str) == image, "image_hash_mismatch", where)
        count = need(record, "inputTokens", where, int)
        check(set(record) == {"id", "stage", "imageSha256", "inputTokens"}, "unsupported_schema", where)
        check(0 < count <= 100_000, "invalid_count", where)
        reserve_input = (112 * count + 99) // 100 + 64
        roster.append({
            "id": qid, "stage": stage, "imageSha256": image,
            "inputCount": count, "reserveInput": reserve_input, "maxTokens": MAX_TOKENS,
            "reserveNanoUSD": reserve_input * input_price + MAX_TOKENS * output_price,
        })
    check(sum(call["reserveNanoUSD"] for call in roster) <= cap, "preflight_cap_exceeded")
    return roster


def validate_usage(usage, where):
    keys = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheCreationTokens")
    values = {key: need(usage, key, where, int) for key in keys}
    check(
        values["inputTokens"] > 0 and all(0 <= n <= 10_000_000 for n in values.values()),
        "usage_out_of_bounds",
        where,
    )
    return values


def read_response(record, call, model, where):
    text = need(record, "text", where, str)
    stop = need(record, "stopReason", where, str)
    check(stop in STOP_REASONS, "unsupported_stop_reason", where)
    usage = validate_usage(need(record, "usage", where, dict), f"{where}.usage")
    check(usage["cacheReadTokens"] == usage["cacheCreationTokens"] == 0, "cache_used", where)
    input_tokens, output_tokens = usage["inputTokens"], usage["outputTokens"]
    check(
        input_tokens <= call["reserveInput"] and output_tokens <= MAX_TOKENS,
        "usage_out_of_bounds",
        where,
    )
    input_price, output_price, _ = PRICES[model]
    input_cost, output_cost = input_tokens * input_price, output_tokens * output_price
    cost = input_cost + output_cost
    check(cost <= call["reserveNanoUSD"], "reservation_exceeded", where)
    if "costNanoUSD" in record:
        check(need(record, "costNanoUSD", where, int) == cost, "cost_mismatch", where)
    return {
        "text": text, "stopReason": stop, "inputTokens": input_tokens,
        "outputTokens": output_tokens, "inputCostNanoUSD": input_cost,
        "outputCostNanoUSD": output_cost, "cost": cost,
    }


def read_journal(records, roster, model):
    responses, reservations = {}, {}
    active = None
    terminal = None
    for n, record in enumerate(records, 1):
        where = f"journal:{n}"
        check(terminal is None, "event_after_terminal", where)
        if isinstance(record, dict) and "schema" in record:
            check(need(record, "schema", where, int) == 1, "unsupported_schema", where)
        event = need(record, "event", where, str)
        check(event in ("reserved", "response", *TERMINAL_EVENTS), "unknown_event", where)
        check(len(responses) < len(roster), "journal_order", where)
        call = roster[len(responses)]
        key = (call["id"], call["stage"])
        check(
            (need(record, "id", where, str), need(record, "stage", where, str)) == key
            and (event == "reserved") == (active is None),
            "journal_order",
            where,
        )
        check(need(record, "model", where, str) == model, "wrong_model", where)
        if "returnedModel" in record:
            check(need(record, "returnedModel", where, str) == model, "wrong_model_echo", where)
        check(need(record, "imageSha256", where, str) == call["imageSha256"], "image_hash_mismatch", where)
        if "freezeViewsSha256" in record:
            check(
                need(record, "freezeViewsSha256", where, str) == BASE_PINS["views"][1],
                "freeze_digest_mismatch",
                where,
            )
        payload = VERIFY["sha_field"](record, "payloadSha256", where) if "payloadSha256" in record else None
        if event == "reserved":
            for field in ("inputCount", "reserveInput", "maxTokens", "reserveNanoUSD"):
                if field != "reserveNanoUSD" or field in record:
                    check(need(record, field, where, int) == call[field], "reservation_mismatch", where)
            active = dict(call, payloadSha256=payload)
            reservations[key] = active
            continue

        check(active["payloadSha256"] == payload, "payload_digest_mismatch", where)
        if event == "response":
            responses[key] = read_response(record, call, model, where)
            active = None
            continue

        if "upperBoundNanoUSD" in record:
            check(
                need(record, "upperBoundNanoUSD", where, int) == call["reserveNanoUSD"],
                "reservation_mismatch",
                where,
            )
        if "billing" in record:
            check(need(record, "billing", where, str) == "unknown", "unsupported_billing", where)
        terminal = {"id": key[0], "stage": key[1], "event": event}
        if "reportedUsage" in record:
            # Runner retains observed usage on errors, with billing still unknown.
            terminal["reportedUsage"] = validate_usage(record["reportedUsage"], f"{where}.reportedUsage")
    if active is not None and terminal is None:
        terminal = {"id": active["id"], "stage": active["stage"], "event": "reserved"}
    return responses, reservations, terminal


def summarize_costs(roster, reservations, responses, model):
    by_stage = {}
    for stage in STAGES:
        calls = [call for call in roster if call["stage"] == stage]
        booked = [r for (_, s), r in reservations.items() if s == stage]
        settled = [r for (_, s), r in responses.items() if s == stage]
        unknown = sum(r["reserveNanoUSD"] for k, r in reservations.items()
                      if k[1] == stage and k not in responses)
        actual = sum(r["cost"] for r in settled)
        by_stage[stage] = {
            "calls": len(settled),
            "attemptedCalls": len(booked),
            "inputTokens": sum(r["inputTokens"] for r in settled),
            "outputTokens": sum(r["outputTokens"] for r in settled),
            "inputCostNanoUSD": sum(r["inputCostNanoUSD"] for r in settled),
            "outputCostNanoUSD": sum(r["outputCostNanoUSD"] for r in settled),
            "costNanoUSD": actual,
            "plannedReserveNanoUSD": sum(r["reserveNanoUSD"] for r in calls),
            "reservedNanoUSD": sum(r["reserveNanoUSD"] for r in booked),
            "unresolvedReserveNanoUSD": unknown,
            "costUpperBoundNanoUSD": actual + unknown,
        }
    by_stage["total"] = {key: sum(by_stage[s][key] for s in STAGES) for key in by_stage["first"]}
    input_price, output_price, cap = PRICES[model]
    return dict(by_stage, inputNanoUSDPerToken=input_price,
                outputNanoUSDPerToken=output_price, capNanoUSD=cap)


def stage_outcomes(questions, responses):
    outcomes = {}
    for stage in STAGES:
        counts = Counter(responses=0, correct=0, unreadable=0, blank=0, truncated=0,
                         truncatedCorrect=0, refusal=0)
        for (qid, actual_stage), response in responses.items():
            if actual_stage != stage:
                continue
            text = response["text"]
            answer = normalize(text)
            right = answer == normalize(questions[qid]["answer"])
            truncated = response["stopReason"] == "max_tokens"
            counts.update({
                "responses": 1, "correct": right, "unreadable": answer == "unreadable",
                "blank": BLANK.fullmatch(text) is not None, "truncated": truncated,
                "truncatedCorrect": truncated and right, "refusal": response["stopReason"] == "refusal",
            })
        outcomes[stage] = dict(counts)
    return outcomes


def score(base, journal, counts, model):
    raw = {name: (base / file).read_bytes() for name, file in BASE_FILES.items()}
    raw.update(journal=journal.read_bytes(), counts=counts.read_bytes())
    questions, views = load_base(base, raw)
    roster = load_counts(parse(raw["counts"].decode("utf-8"), "counts"), model, views)
    responses, reservations, terminal = read_journal(jsonl(raw["journal"], "journal"), roster, model)
    # Each row has the full B7 final outcome. Stage diagnostics still include a
    # completed first call when its required retry has no validated response.
    paired = {
        qid: questions[qid] for qid, view in views.items()
        if (qid, "first") in responses and (not view["retry"] or (qid, "retry") in responses)
    }
    rows = VERIFY["score_rows"](paired, views, responses)
    for row in rows:
        row["firstStopReason"] = responses[(row["id"], "first")]["stopReason"]
        retry = responses.get((row["id"], "retry"))
        row["retryStopReason"] = retry["stopReason"] if retry else None
    complete = len(responses) == len(roster) and len(rows) == EXPECTED["first"]
    total = VERIFY["totals"](rows)
    groups = {
        "byFirstKindAndScope": VERIFY["grouped"](rows, "firstKind", "scope"),
        "byLayout": VERIFY["grouped"](rows, "layout"),
        "byType": VERIFY["grouped"](rows, "type"),
    }
    if not complete:
        for summary in (total, *(group for groups_by_key in groups.values() for group in groups_by_key.values())):
            summary["extraCallsPerNetRecovery"] = None
    outcomes = stage_outcomes(questions, responses)
    return {
        "schema": 1,
        "model": model,
        "status": "complete" if complete else "incomplete",
        "window": {
            "expected": EXPECTED,
            "observed": {stage: outcomes[stage]["responses"] for stage in STAGES},
            "scoredQuestions": len(rows),
            "ratesReported": complete,
            "terminal": terminal,
        },
        "totals": total,
        **groups,
        "stageOutcomes": outcomes,
        "costs": summarize_costs(roster, reservations, responses, model),
        "inputSha256LF": {name: digest_lf(data) for name, data in raw.items()},
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "journal", "counts", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--model", required=True, choices=sorted(PRICES))
    args = parser.parse_args()
    try:
        check(not args.out.exists(), "output_exists")
        result = score(args.base, args.journal, args.counts, args.model)
        payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
        with args.out.open("x", encoding="utf-8", newline="\n") as output:
            output.write(payload)
    except (Invalid, OSError, UnicodeError, ValueError) as error:
        print(f"FAIL {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(json.dumps({key: result[key] for key in ("model", "status", "window")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
