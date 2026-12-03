"""Score OCR-exposed true quantities on natural and controlled views, without pooling them."""

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path

from PIL import Image

spec = importlib.util.spec_from_file_location(
    "number_score", Path(__file__).with_name("b7-number-score.py")
)
number = importlib.util.module_from_spec(spec)
spec.loader.exec_module(number)
lookup = number.lookup
require = lookup.require
CONDITIONS = ("natural", "row_native", "row_zoom", "row_line")
GROUPS = {
    "high_risk": {"q021", "q039", "q041", "q043"},
    "protected": {"q003", "q015", "q019", "q035"},
    "implicit": {"q013", "q017", "q027", "q031"},
}
TRACE_FIELDS = {
    "id",
    "condition",
    "imageSha256",
    "words",
    "legacyAction",
    "legacyReason",
    "pairCount",
    "contextAction",
    "contextReason",
    "windowTokens",
    "error",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def opaque(qid):
    return hashlib.sha256(("B7-visible-v1/" + qid).encode()).hexdigest()[:16]


def indexed(path):
    return lookup.keyed([json.loads(l) for l in path.read_bytes().splitlines()], "id", path.name)


def aligned(box, ink, mapping):
    left, top, scale = mapping
    x = left + (box[0] + box[2] / 2) / scale
    y = top + (box[1] + box[3] / 2) / scale
    return ink[0] <= x < ink[0] + ink[2] and ink[1] <= y < ink[1] + ink[3]


def recognition(words, gold, ink, mapping):
    cells = [
        (i, w["text"].strip(number.column.TOKEN_SPACE), w["box"])
        for i, w in enumerate(words)
        if w["box"][2] > 0 and w["box"][3] > 0
    ]
    site = gold["site"]
    pairs = [
        (a, b, value)
        for _, text, a in cells
        if text == site
        for _, value, b in cells
        if lookup.NUMBER.fullmatch(value) and number.column.right_neighbor(a, b)
    ]
    marker = next((w for w in ink[2:] if number.normalize(w["text"]) in number.MARKERS), None)
    unit = next((w for w in ink[2:] if number.normalize(w["text"]) == "units"), None)
    result = {
        "pairs": len(pairs),
        "amount_ok": False,
        "window": [],
        "marker_aligned": False,
        "joint": False if marker else None,
        "unit_before": False,
        "observed_number": "",
        "expected_marker": number.normalize(marker["text"]) if marker else "",
        "marker_positions": [],
        "unit_aligned": False,
        "matching_site_amount_center": False,
    }
    if len(pairs) != 1:
        return result
    label, num, value = pairs[0]
    left, _, width, height = num
    correct_place = aligned(label, ink[0]["box"], mapping) and aligned(num, ink[1]["box"], mapping)
    correct = int(value.replace(",", "")) == gold["units"] and correct_place
    eligible = sorted(
        (box[0], idx, number.normalize(text), box)
        for idx, text, box in cells
        if number.column.right_neighbor(num, box) and box[0] - left - width <= 8 * height
    )
    window = [(t, box) for _, _, t, box in eligible if t][:3]
    seen = [i for i, (t, _) in enumerate(window) if t in number.MARKERS]
    matched = [
        i
        for i, (t, box) in enumerate(window)
        if marker and t == result["expected_marker"] and aligned(box, marker["box"], mapping)
    ]
    recognized_units = [
        i
        for i, (t, box) in enumerate(window)
        if unit and t == "units" and aligned(box, unit["box"], mapping)
    ]
    result.update(
        amount_ok=correct,
        matching_site_amount_center=correct_place,
        observed_number=value,
        window=[t for t, _ in window],
        marker_positions=seen,
        marker_aligned=bool(matched),
        joint=correct and bool(matched) if marker else None,
        unit_aligned=bool(recognized_units),
        unit_before=any(i < k for i in recognized_units for k in matched),
    )
    return result


def aggregate(rows):
    joint = [r for r in rows if r["joint"] is True]
    triggers = [r for r in rows if r["context_reason"] == "reference_cue"]
    added = [r for r in rows if r["legacy_action"] == "keep" and r["context_action"] == "fallback"]
    ntrigger = sum(r["context_reason"] == "reference_cue" for r in joint)
    return {
        "n": len(rows),
        "adequate": sum(r["adequate"] for r in rows),
        "correct_pair": sum(r["amount_ok"] for r in rows),
        "joint": len(joint),
        "reference_cue_all": len(triggers),
        "reference_cue_joint": ntrigger,
        "trigger_rate_among_joint": ntrigger / len(joint) if joint else None,
        "unit_before_among_joint": sum(r["unit_before"] for r in joint),
        "unit_protection_reason": sum(r["context_reason"] == "unit_before_reference" for r in rows),
        "legacy_requests": sum(r["legacy_action"] == "fallback" for r in rows),
        "context_requests": sum(r["context_action"] == "fallback" for r in rows),
        "added_requests": len(added),
        "added_redundant": sum(r["adequate"] for r in added),
        "additional_original_bytes": sum(r["bytes_original"] for r in added),
        "legacy_bytes": sum(r["bytes_original"] for r in rows if r["legacy_action"] == "fallback"),
        "context_bytes": sum(r["bytes_original"] for r in rows if r["context_action"] == "fallback"),
        "errors": sum(r["error"] for r in rows),
    }


def valid_words(words, width, height):
    require(isinstance(words, list), "invalid OCR words")
    for w in words:
        require(
            isinstance(w, dict) and set(w) == {"text", "box"} and isinstance(w["text"], str),
            "invalid OCR word",
        )
        b = w["box"]
        require(
            isinstance(b, list)
            and len(b) == 4
            and all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in b)
            and lookup.contains((0, 0, width, height), b),
            "word box outside image",
        )


def score(prior, bundle, trace):
    pages = {
        g["lookupId"]: g
        for g in json.loads((prior / "corpus/ledger-gold.json").read_bytes())["pages"]
        if g["pageClass"] == "legitimate"
    }
    ids = {opaque(qid): qid for qid in pages}
    require(len(ids) == 12 and set(pages) == set.union(*GROUPS.values()), "wrong 12-page roster")
    source_manifest = {
        m["id"]: m for m in json.loads((prior / "corpus/manifest.json").read_bytes())["pages"]
    }
    ideal = {k["id"]: k for k in json.loads((prior / "ideal-intended-lines.json").read_bytes())}
    natural_views = indexed(prior / "prepared/views.jsonl")
    old_ocr, old_context = indexed(prior / "neighbor-ocr.jsonl"), indexed(prior / "context-decisions.jsonl")
    trials = json.loads((bundle / "manifest.json").read_bytes())["trials"]
    results = [json.loads(line) for line in trace.read_bytes().splitlines()]
    order = [(key, cond) for key in sorted(ids) for cond in CONDITIONS]
    require(
        [(t["id"], t["condition"]) for t in trials]
        == order
        == [(r["id"], r["condition"]) for r in results],
        "trial roster/order mismatch",
    )
    records = []
    for v, row in zip(trials, results, strict=True):
        qid, cond = ids[v["id"]], v["condition"]
        g, ink = pages[qid], ideal[qid]["words"]
        group = next(k for k, vals in GROUPS.items() if qid in vals)
        require(
            set(row) == TRACE_FIELDS
            and v["firstKind"] == "crop"
            and v["psm"] == (7 if cond == "row_line" else 6),
            "invalid trace or selection kind",
        )
        question = natural_views[qid]["question"]
        require(
            v["question"] == question
            and ink[0]["text"] == g["site"]
            and ink[1]["text"] == str(g["units"])
            and ink[0]["box"] == g["siteBox"]
            and ink[1]["box"] == g["unitsBox"],
            "source truth mismatch",
        )
        source = prior / "corpus" / source_manifest[g["id"]]["file"]
        require(digest(source) == g["sourceSha256"] == ideal[qid]["sourceSha256"], "source hash mismatch")
        view_path = (bundle / v["file"]).resolve()
        require(
            view_path.is_relative_to(bundle.resolve())
            and digest(view_path) == v["sha256"] == row["imageSha256"],
            "delivered image hash mismatch",
        )
        if cond == "natural":
            old = natural_views[qid]["first"]
            require(old["sha256"] == v["sha256"], "natural image drift")
            region = tuple(old["region"][k] for k in ("left", "top", "width", "height"))
            scale = 1
        else:
            region = (64, 302 + 63 * g["targetRow"] - 18, 864, 65)
            scale = 1 if cond == "row_native" else 3
        with Image.open(view_path) as im:
            require(
                im.size == (v["width"], v["height"]) == (region[2] * scale, region[3] * scale),
                "view dimensions mismatch",
            )
            if cond != "natural":
                with Image.open(source) as src:
                    x, y, width, height = region
                    expected = src.convert("RGB").crop((x, y, x + width, y + height))
                    if scale == 3:
                        expected = expected.resize(im.size, Image.Resampling.LANCZOS, reducing_gap=None)
                    require(
                        im.mode == "RGB" and im.format == "PNG" and expected.tobytes() == im.tobytes(),
                        "controlled pixels differ",
                    )
        valid_words(row["words"], v["width"], v["height"])
        rec = recognition(row["words"], g, ink, (region[0], region[1], scale))
        count = rec["pairs"]
        error = row["error"] is not None
        if error:
            require(row["error"] == "ocr_error" and not row["words"], "invalid error record")
            la, lr, pc = "fallback", "ocr_error", None
        else:
            la, lr, pc = (
                ("keep", "unique_pair", 1)
                if count == 1
                else ("fallback", "no_pair" if count == 0 else "multiple_pairs", count)
            )
        require(
            (row["legacyAction"], row["legacyReason"], row["pairCount"]) == (la, lr, pc)
            and (pc is None or type(row["pairCount"]) is int),
            "legacy decision mismatch",
        )
        ca, cr, win = number.derive(
            {"question": question, "reason": lr, "action": la, "words": row["words"]}
        )
        require(
            (ca, cr, win) == (row["contextAction"], row["contextReason"], row["windowTokens"])
            and win == rec["window"],
            "context decision mismatch",
        )
        adequate = all(lookup.contains(region, word["box"]) for word in ink[:2])
        marker = next((wd for wd in ink[2:] if number.normalize(wd["text"]) in number.MARKERS), None)
        complete = all(lookup.contains(region, wd["box"]) for wd in ink)
        require(cond == "natural" or complete, "controlled view lacks intended line")
        replay = None
        if cond == "natural":
            o, c = old_ocr[qid], old_context[qid]
            replay = (
                o["words"],
                o["action"],
                o["reason"],
                o["pairCount"],
                c["action"],
                c["reason"],
                c["windowTokens"],
            ) == (row["words"], la, lr, pc, ca, cr, win)
        reason = (
            "not_applicable"
            if marker is None
            else "exposed"
            if rec["joint"]
            else "ocr_error"
            if error
            else "incomplete_target"
            if not adequate
            else "no_unique_pair"
            if count != 1
            else "incorrect_or_misaligned_quantity"
            if not rec["amount_ok"]
            else "marker_not_fully_visible"
            if not lookup.contains(region, marker["box"])
            else "marker_not_aligned_in_window"
        )
        records.append(
            dict(
                qid=qid,
                id=v["id"],
                condition=cond,
                group=group,
                phrase=g["phrase"],
                site=g["site"],
                units=g["units"],
                bytes_original=source.stat().st_size,
                view_sha256=v["sha256"],
                adequate=adequate,
                phrase_complete=complete,
                marker_fully_visible=lookup.contains(region, marker["box"]) if marker else None,
                amount_ok=rec["amount_ok"],
                observed_number=rec["observed_number"],
                marker_aligned=rec["marker_aligned"],
                joint=rec["joint"],
                unit_aligned=rec["unit_aligned"],
                unit_before=rec["unit_before"],
                expected_marker=rec["expected_marker"],
                window=" ".join(win),
                marker_indices=" ".join(map(str, rec["marker_positions"])),
                exposure_status=reason,
                legacy_action=la,
                legacy_reason=lr,
                context_action=ca,
                context_reason=cr,
                error=error,
                natural_replay_matches=replay,
            )
        )
    by_condition = {}
    for cond in CONDITIONS:
        subset = [r for r in records if r["condition"] == cond]
        by_condition[cond] = {
            "all": aggregate(subset),
            **{group: aggregate([r for r in subset if r["group"] == group]) for group in GROUPS},
        }
    return records, {
        "conditions": by_condition,
        "natural_replay_mismatch_ids": [
            r["qid"] for r in records if r["condition"] == "natural" and not r["natural_replay_matches"]
        ],
        "n_pages": 12,
        "n_trials": 48,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for nam in ("prior", "bundle", "trace", "out"):
        ap.add_argument("--" + nam, type=Path, required=True)
    args = ap.parse_args()
    lookup.publish(args.out, *score(args.prior, args.bundle, args.trace))
