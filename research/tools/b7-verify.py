#!/usr/bin/env python3
"""Independent B7 original-requery scorer/verifier (stdlib only, no network).

Validates the frozen synthetic dataset and scores one complete provider pass.
"""

import argparse
import hashlib
import json
import re
import struct
import sys
from collections import Counter
from pathlib import Path

SITES = ("CEDAR", "MAPLE", "BIRCH", "ASPEN", "ELM", "PINE")
W, H, MAX_OUT = 960, 880, 40
FULL = {"left": 0, "top": 0, "width": W, "height": H}
MODELS = {"openai": "gpt-4o-2024-11-20", "anthropic": "claude-haiku-4-5-20251001"}
MAX_IN = {"openai": 1500, "anthropic": 2000}
RESERVE = {"openai": 4150, "anthropic": 2200}  # micro-USD
STAGES = ("first", "retry")
JS_SPACE = "\t\n\v\f\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"


class Invalid(Exception):
    pass


def check(ok, code, where=""):
    if not ok:
        raise Invalid(f"{code} {where}".strip())


def need(obj, key, where, kind=None):
    check(isinstance(obj, dict) and key in obj, "missing_field", f"{where}.{key}")
    value = obj[key]
    check(kind is None or type(value) is kind, "bad_type", f"{where}.{key}")
    return value


def text_field(obj, key, where):
    value = need(obj, key, where, str)
    check(value != "", "empty_string", f"{where}.{key}")
    return value


def sha_field(obj, key, where):
    value = need(obj, key, where, str)
    check(re.fullmatch(r"[0-9a-f]{64}", value), "bad_sha256", f"{where}.{key}")
    return value


def unique_pairs(pairs):
    out = dict(pairs)
    check(len(out) == len(pairs), "duplicate_json_key")
    return out


def reject_constant(name):
    raise Invalid("nonfinite_json_number " + name)


def parse(text, where):
    try:
        return json.loads(
            text, object_pairs_hook=unique_pairs, parse_constant=reject_constant
        )
    except json.JSONDecodeError:
        raise Invalid("bad_json " + where)


def jsonl(raw, where):
    lines = raw.decode("utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [parse(line, f"{where}:{n}") for n, line in enumerate(lines, 1)]


def index(items, where):
    check(isinstance(items, list), "not_a_list", where)
    out = {}
    for item in items:
        key = text_field(item, "id", where)
        check(key not in out, "duplicate_id", f"{where}:{key}")
        out[key] = item
    return out


def check_rect(rect, where):
    check(
        isinstance(rect, list) and len(rect) == 4 and all(type(v) is int for v in rect),
        "bad_rect",
        where,
    )
    x, y, w, h = rect
    check(
        x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= W and y + h <= H,
        "rect_outside_page",
        where,
    )


def check_png(path, digest, where):
    data = path.read_bytes()
    check(hashlib.sha256(data).hexdigest() == digest, "source_hash_mismatch", where)
    check(
        len(data) >= 33 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR",
        "not_png",
        where,
    )
    width, height, depth, color = struct.unpack(">IIBB", data[16:26])
    check((width, height, depth, color) == (W, H, 8, 2), "png_not_rgb_960x880", where)


def load_dataset(manifest, gold, base):
    check(need(manifest, "schema", "manifest", int) == 1, "unknown_manifest_schema")
    need(manifest, "pins", "manifest")
    pages = index(need(manifest, "pages", "manifest"), "manifest.pages")
    answers = index(need(gold, "pages", "gold"), "gold.pages")
    check(len(pages) == 24 and set(pages) == set(answers), "page_set_mismatch")
    questions, hashes, cells = {}, set(), Counter()
    for pid, page in pages.items():
        truth = answers[pid]
        digest = sha_field(page, "sha256", pid)
        check(digest not in hashes, "duplicate_source_hash", pid)
        hashes.add(digest)
        check(
            (need(page, "width", pid, int), need(page, "height", pid, int)) == (W, H),
            "bad_page_size",
            pid,
        )
        source = (base / text_field(page, "file", pid)).resolve()
        check(base.resolve() in source.parents, "source_outside_corpus", pid)
        check_png(source, digest, pid)
        layout = need(truth, "layout", pid, str)
        check(layout in ("dispatch", "storage"), "bad_layout", pid)
        rows = need(truth, "rows", pid, list)
        units = {need(r, "site", pid, str): need(r, "units", pid, int) for r in rows}
        check(len(rows) == 6 and set(units) == set(SITES), "bad_sites", pid)
        check(
            len(set(units.values())) == 6
            and all(10 <= v <= 999 for v in units.values()),
            "bad_units",
            pid,
        )
        total = need(truth, "printedTotal", pid)
        if total is not None:
            check(
                need(total, "value", pid, int) == sum(units.values()),
                "printed_total_wrong",
                pid,
            )
            check_rect(need(total, "rect", pid), pid)
        asked = index(need(page, "questions", pid), pid)
        keyed = index(need(truth, "questions", pid), pid)
        check(
            len(asked) == 2 and set(asked) == set(keyed), "question_join_mismatch", pid
        )
        types = []
        for qid, item in keyed.items():
            check(qid not in questions, "duplicate_question_id", qid)
            kind = need(item, "type", qid, str)
            target = need(item, "target", qid)
            if kind == "lookup":
                check(isinstance(target, str) and target in SITES, "bad_target", qid)
                expected, prompt = (
                    str(units[target]),
                    f"How many units are listed for {target}?",
                )
            else:
                check(
                    kind in ("sum", "max") and target is None, "bad_type_or_target", qid
                )
                if kind == "sum":
                    expected, prompt = (
                        str(sum(units.values())),
                        "What is the total number of units?",
                    )
                else:
                    expected, prompt = (
                        max(units, key=units.get),
                        "Which site has the maximum units?",
                    )
                cells[(layout, total is not None, kind)] += 1
            check(need(item, "answer", qid, str) == expected, "gold_answer_wrong", qid)
            check(need(asked[qid], "text", qid, str) == prompt, "prompt_mismatch", qid)
            types.append(kind)
            questions[qid] = {
                "pageId": pid,
                "text": prompt,
                "type": kind,
                "layout": layout,
                "answer": expected,
                "sha": digest,
                "total": total,
            }
        check(types.count("lookup") == 1, "page_needs_one_broad_one_lookup", pid)
    check(len(questions) == 48, "question_count")
    check(len(cells) == 8 and set(cells.values()) == {3}, "design_cells_unbalanced")
    return questions


def check_image(image, source, where):
    kind = need(image, "kind", where, str)
    check(kind in ("original", "crop"), "bad_view_kind", where)
    digest = sha_field(image, "sha256", where)
    check(
        need(image, "width", where, int) > 0 and need(image, "height", where, int) > 0,
        "bad_view_size",
        where,
    )
    region = need(image, "region", where, dict)
    rect = [need(region, k, where, int) for k in ("left", "top", "width", "height")]
    check_rect(rect, where)
    full = rect == list(FULL.values())
    if kind == "original":
        check(
            full and digest == source and (image["width"], image["height"]) == (W, H),
            "bad_original_view",
            where,
        )
    else:
        check(
            not full
            and digest != source
            and (image["width"], image["height"]) == tuple(rect[2:]),
            "bad_crop_view",
            where,
        )
    return kind


def load_views(records, questions):
    views = index(records, "views")
    check(set(views) == set(questions), "view_set_mismatch")
    for qid, view in views.items():
        q = questions[qid]
        check(
            need(view, "pageId", qid) == q["pageId"]
            and need(view, "question", qid) == q["text"]
            and need(view, "sourceSha256", qid) == q["sha"],
            "view_join_mismatch",
            qid,
        )
        first = check_image(need(view, "first", qid), q["sha"], qid + ".first")
        check(
            check_image(need(view, "original", qid), q["sha"], qid + ".original")
            == "original",
            "original_kind",
            qid,
        )
        expected = first == "crop" and q["type"] != "lookup"
        check(need(view, "retry", qid, bool) == expected, "retry_flag_wrong", qid)
    return views


def load_journal(records, views, provider):
    reserved, responses = set(), {}
    for n, rec in enumerate(records, 1):
        where = f"journal:{n}"
        owner = need(rec, "provider", where, str)
        check(owner in MODELS, "unknown_provider", where)
        if owner != provider:
            continue
        event, qid, stage = (need(rec, k, where, str) for k in ("event", "id", "stage"))
        check(event in ("reserved", "response"), "unknown_event", where)
        check(qid in views and stage in STAGES, "unknown_call", where)
        view = views[qid]
        check(stage == "first" or view["retry"], "unexpected_retry", where)
        check(need(rec, "model", where) == MODELS[provider], "wrong_model", where)
        image = view["first" if stage == "first" else "original"]
        check(
            need(rec, "imageSha256", where) == image["sha256"],
            "image_hash_mismatch",
            where,
        )
        key = (qid, stage)
        if event == "reserved":
            check(key not in reserved, "duplicate_reserved", where)
            check(
                stage == "first" or (qid, "first") in responses,
                "retry_before_first_response",
                where,
            )
            check(
                need(rec, "reserveMicroUSD", where, int) == RESERVE[provider],
                "bad_reservation",
                where,
            )
            reserved.add(key)
            continue
        check(key in reserved, "response_without_reservation", where)
        check(key not in responses, "duplicate_response", where)
        need(rec, "text", where, str)
        usage = need(rec, "usage", where, dict)
        i, o, c = (
            need(usage, k, where, int)
            for k in ("inputTokens", "outputTokens", "cachedInputTokens")
        )
        check(
            0 < i <= MAX_IN[provider] and 0 <= o <= MAX_OUT and 0 <= c <= i,
            "usage_out_of_bounds",
            where,
        )
        if provider == "openai":
            cost = (i - c) * 2500 + c * 1250 + o * 10000
        else:
            check(c == 0, "anthropic_cache_used", where)
            cost = i * 1000 + o * 5000
        check(cost <= RESERVE[provider] * 1000, "reservation_exceeded", where)
        responses[key] = {
            "text": rec["text"],
            "input": i,
            "output": o,
            "cached": c,
            "cost": cost,
        }
    expected = {(q, "first") for q in views} | {
        (q, "retry") for q, v in views.items() if v["retry"]
    }
    check(
        reserved == expected and set(responses) == expected,
        "incomplete_journal",
        f"expected={len(expected)} reserved={len(reserved)} responses={len(responses)}",
    )
    return responses


def normalize(text):
    s = re.sub(f"^(the answer is|answer:)[{JS_SPACE}]*", "", text.lower())
    s = re.sub(f"[{JS_SPACE},$\"'`.*]", "", s)
    return re.sub(r"region\Z", "", s)


def containment(total, region):
    if total is None:
        return "n.a."
    x, y, w, h = total["rect"]
    left, top = region["left"], region["top"]
    right, bottom = left + region["width"], top + region["height"]
    if x >= left and y >= top and x + w <= right and y + h <= bottom:
        return "full"
    overlap = min(x + w, right) > max(x, left) and min(y + h, bottom) > max(y, top)
    return "partial" if overlap else "none"


def score_rows(questions, views, responses):
    rows = []
    for qid, q in questions.items():
        view, first = views[qid], responses[(qid, "first")]
        retry = responses.get((qid, "retry"))
        final, gold = retry or first, normalize(q["answer"])
        a, b = normalize(first["text"]) == gold, normalize(final["text"]) == gold
        rows.append(
            {
                "id": qid,
                "pageId": q["pageId"],
                "layout": q["layout"],
                "type": q["type"],
                "scope": "local" if q["type"] == "lookup" else "broad",
                "firstKind": view["first"]["kind"],
                "gold": q["answer"],
                "firstText": first["text"],
                "retryText": retry and retry["text"],
                "finalText": final["text"],
                "retried": retry is not None,
                "firstCorrect": a,
                "finalCorrect": b,
                "transition": ("stableRight" if b else "regressed")
                if a
                else ("recovered" if b else "stableWrong"),
                "firstUnreadable": normalize(first["text"]) == "unreadable",
                "retryUnreadable": retry is not None
                and normalize(retry["text"]) == "unreadable",
                "printedTotalContainment": containment(
                    q["total"], view["first"]["region"]
                ),
                "firstCostNanoUSD": first["cost"],
                "retryCostNanoUSD": retry["cost"] if retry else 0,
            }
        )
    return rows


def totals(rows):
    out = {"n": len(rows)}
    for key in ("firstCorrect", "finalCorrect", "firstUnreadable", "retryUnreadable"):
        out[key] = sum(r[key] for r in rows)
    out["retries"] = sum(r["retried"] for r in rows)
    for key in ("recovered", "regressed", "stableRight", "stableWrong"):
        out[key] = sum(r["transition"] == key for r in rows)
    out["retriesFirstCorrect"] = sum(r["retried"] and r["firstCorrect"] for r in rows)
    out["retriesConfirmedRight"] = sum(
        r["retried"] and r["firstCorrect"] and r["finalCorrect"] for r in rows
    )
    out["nonImproving"] = out["retries"] - out["recovered"]
    out["netRecovery"] = out["recovered"] - out["regressed"]
    out["extraCallsPerNetRecovery"] = (
        out["retries"] / out["netRecovery"] if out["netRecovery"] > 0 else None
    )
    return out


def grouped(rows, *keys):
    groups = {}
    for row in rows:
        groups.setdefault("/".join(row[k] for k in keys), []).append(row)
    return {name: totals(group) for name, group in sorted(groups.items())}


def costs(responses, provider):
    out = {}
    for stage in STAGES:
        calls = [v for (_, s), v in responses.items() if s == stage]
        out[stage] = {
            "calls": len(calls),
            **{
                k + "Tokens": sum(c[k] for c in calls)
                for k in ("input", "cached", "output")
            },
            "costNanoUSD": sum(c["cost"] for c in calls),
            "reservedNanoUSD": len(calls) * RESERVE[provider] * 1000,
        }
    base, extra = out["first"]["costNanoUSD"], out["retry"]["costNanoUSD"]
    out["totalCostNanoUSD"] = base + extra
    out["incrementalCostNanoUSD"] = extra
    out["incrementalToFirstRatio"] = extra / base if base else None
    out["totalReservedNanoUSD"] = sum(out[s]["reservedNanoUSD"] for s in STAGES)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    names = ("manifest", "gold", "views", "journal")
    for name in names + ("out",):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--provider", required=True, choices=sorted(MODELS))
    args = parser.parse_args()
    try:
        check(not args.out.exists(), "output_exists")
        raw = {name: getattr(args, name).read_bytes() for name in names}
        manifest, gold = (
            parse(raw[n].decode("utf-8"), n) for n in ("manifest", "gold")
        )
        questions = load_dataset(manifest, gold, args.manifest.parent)
        views = load_views(jsonl(raw["views"], "views"), questions)
        responses = load_journal(jsonl(raw["journal"], "journal"), views, args.provider)
        rows = score_rows(questions, views, responses)
        opportunities = sum(
            r["scope"] == "broad" and r["firstKind"] == "crop" for r in rows
        )
        result = {
            "provider": args.provider,
            "model": MODELS[args.provider],
            "status": "complete",
            "evidence": "insufficient" if opportunities < 6 else "evaluable",
            "broadCropOpportunities": opportunities,
            "totals": totals(rows),
            "byFirstKindAndScope": grouped(rows, "firstKind", "scope"),
            "byLayout": grouped(rows, "layout"),
            "byType": grouped(rows, "type"),
            "costs": costs(responses, args.provider),
            "inputSha256": {
                n: hashlib.sha256(data).hexdigest() for n, data in raw.items()
            },
            "rows": rows,
        }
        payload = json.dumps(result, indent=2) + "\n"
        with args.out.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
    except (Invalid, OSError, UnicodeError, TypeError, ValueError) as error:
        print(f"FAIL {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    summary = {
        k: result[k]
        for k in ("provider", "status", "evidence", "broadCropOpportunities", "totals")
    }
    summary["totalCostNanoUSD"] = result["costs"]["totalCostNanoUSD"]
    summary["incrementalCostNanoUSD"] = result["costs"]["incrementalCostNanoUSD"]
    print(json.dumps(summary, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
