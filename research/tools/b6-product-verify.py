#!/usr/bin/env python3
"""Independent verifier for the B6 product-evidence plan and its region scores.

Usage:
    b6-product-verify.py input_dir plan.json scored.json
        [--families PATH] [--slots PATH] [--manifest PATH]

The input directory contains families-exp2-heldout.json, slots-exp2-heldout.json
and each provider's graded.jsonl. Source and selection fields follow the archived
experiment-2 schema. Coordinates are assigned-source pixels.
Only consistency and geometry are checked. Nothing here supports claims about
causality or readability.
"""

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

MODELS = ("gpt4o", "haiku")
EXPECTED_FAILURES = {"gpt4o": 14, "haiku": 11}
KEY_FIELDS = ("family", "question", "condition")
TOLERANCE = 1e-8


class VerificationError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, f"duplicate JSON object key: {name!r}")
        result[name] = value
    return result


def reject_constant(value):
    raise VerificationError(f"non-finite JSON number: {value}")


def parse_json(text, label):
    try:
        return json.loads(
            text, object_pairs_hook=unique_object, parse_constant=reject_constant
        )
    except json.JSONDecodeError as exc:
        raise VerificationError(f"{label}: invalid JSON: {exc}") from exc


def load_json(path):
    return parse_json(path.read_text(encoding="utf-8-sig"), str(path))


def make_key(record, label):
    require(isinstance(record, dict), f"{label}: expected an object")
    for field in KEY_FIELDS:
        value = record.get(field)
        require(
            isinstance(value, str) and value,
            f"{label}: {field} must be a non-empty string",
        )
    return tuple(record[field] for field in KEY_FIELDS)


def load_graded(path):
    pairs = defaultdict(dict)
    with path.open(encoding="utf-8-sig") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            label = f"{path}:{number}"
            record = parse_json(line, label)
            require(isinstance(record, dict), f"{label}: expected an object")
            arm = record.get("arm")
            require(isinstance(arm, str) and arm, f"{label}: missing arm")
            if arm not in ("A", "D"):
                continue
            key = make_key(record, label)
            require(arm not in pairs[key], f"{label}: duplicate arm {arm} for {key}")
            require(
                type(record.get("contentCorrect")) is bool,
                f"{label}: contentCorrect must be boolean",
            )
            if arm == "D":
                require(
                    type(record.get("requeried")) is bool,
                    f"{label}: D.requeried must be boolean",
                )
            pairs[key][arm] = record
    return dict(pairs)


def check_grid(model, pairs):
    require(len(pairs) == 144, f"{model}: expected 144 pairs, found {len(pairs)}")
    for key, arms in pairs.items():
        require(set(arms) == {"A", "D"}, f"{model}: missing A or D arm for {key}")
    families = {key[0] for key in pairs}
    require(
        len(families) == 36, f"{model}: expected 36 families, found {len(families)}"
    )
    conditions = {key[2] for key in pairs}
    require(len(conditions) == 4, f"{model}: expected 4 input conditions")
    grouped = defaultdict(set)
    for family, question, condition in pairs:
        grouped[(family, question)].add(condition)
    for item, found in grouped.items():
        require(found == conditions, f"{model}: incomplete inputs for {item}")


def load_families(path):
    document = load_json(path)
    require(
        isinstance(document, dict) and isinstance(document.get("families"), list),
        f"{path}: expected a families array",
    )
    result = {}
    for family in document["families"]:
        require(isinstance(family, dict), f"{path}: family must be an object")
        for field in ("id", "domain", "layout"):
            require(
                isinstance(family.get(field), str) and family[field],
                f"{path}: family {field} must be a non-empty string",
            )
        require(family["id"] not in result, f"{path}: duplicate family {family['id']}")
        result[family["id"]] = family
    return result


def reconstruct_pairs(graded, families):
    keys = set(graded[MODELS[0]])
    for model in MODELS:
        require(set(graded[model]) == keys, "models do not cover the same keys")

    failures = {}
    for model in MODELS:
        failures[model] = {
            key
            for key, arms in graded[model].items()
            if arms["A"]["contentCorrect"]
            and not arms["D"]["contentCorrect"]
            and not arms["D"]["requeried"]
        }
        require(
            len(failures[model]) == EXPECTED_FAILURES[model],
            f"{model}: expected {EXPECTED_FAILURES[model]} failures, "
            f"found {len(failures[model])}",
        )
    union = failures["gpt4o"] | failures["haiku"]
    overlap = failures["gpt4o"] & failures["haiku"]
    require(len(union) == 18, f"expected failure union 18, found {len(union)}")
    require(len({key[0] for key in union}) == 11, "failure union must span 11 families")
    require(len(overlap) == 7, f"expected overlap 7, found {len(overlap)}")

    pool = {
        key
        for key in keys
        if all(
            graded[model][key]["A"]["contentCorrect"]
            and graded[model][key]["D"]["contentCorrect"]
            and not graded[model][key]["D"]["requeried"]
            for model in MODELS
        )
    } - union
    require({key[0] for key in keys} <= set(families), "graded family lacks metadata")

    def template(family_id):
        return re.sub(r"-[0-9]+(?:-v2)?$", "", family_id)

    def rank(case, candidate):
        left, right = families[case[0]], families[candidate[0]]
        return (
            case[2] != candidate[2],
            left["domain"] != right["domain"],
            left["layout"] != right["layout"],
            template(case[0]) != template(candidate[0]),
            candidate,
        )

    expected = {}
    for number, case in enumerate(sorted(union), 1):
        require(pool, "control pool exhausted")
        control = min(pool, key=lambda candidate: rank(case, candidate))
        pool.remove(control)
        case_id, control_id = f"F{number:02d}", f"C{number:02d}"
        expected[case_id] = (case, control_id)
        expected[control_id] = (control, case_id)
    return expected


def exact(value, label):
    require(
        type(value) in (int, float) and math.isfinite(value),
        f"{label}: expected a finite number",
    )
    return Fraction(str(value))


def rectangle(value, label):
    require(
        isinstance(value, list) and len(value) == 4,
        f"{label}: expected [x,y,w,h]",
    )
    result = tuple(exact(item, label) for item in value)
    require(result[2] > 0 and result[3] > 0, f"{label}: size must be positive")
    return result


def region_rectangle(value, width, label):
    if isinstance(value, dict) and set(value) == {"left", "top", "width", "height"}:
        items = [value[name] for name in ("left", "top", "width", "height")]
    elif (
        width is not None
        and isinstance(value, dict)
        and set(value) == {"top", "height"}
    ):
        items = [0, value["top"], width, value["height"]]
    else:
        raise VerificationError(f"{label}: unsupported region/band shape")
    return rectangle(items, label)


def close(actual, wanted):
    return all(abs(float(a - b)) <= TOLERANCE for a, b in zip(actual, wanted))


def index_arm(document, wanted_arm, label):
    found = {}
    for row in document["slots"]:
        if row["arm"] != wanted_arm:
            continue
        key = make_key(row, label)
        require(key not in found, f"{label}: duplicate {wanted_arm} slot")
        found[key] = row
    require(len(found) == 144, f"{label}: expected 144 slots per arm")
    return found


def one_value(values, label):
    present = [exact(value, label) for value in values if value is not None]
    require(present, f"{label}: value not found")
    require(len(set(present)) == 1, f"{label}: conflicting values")
    return present[0]


def gold_question(family, question_id):
    questions = family.get("questions")
    require(isinstance(questions, list), f"{family['id']}: questions array missing")
    matches = [
        item
        for item in questions
        if isinstance(item, dict)
        and item.get("id", item.get("question")) == question_id
    ]
    require(
        len(matches) == 1, f"{family['id']}/{question_id}: gold question not unique"
    )
    return matches[0]


def check_source(row, key, family, slot, manifest_d, label):
    require(isinstance(slot, dict), f"{label}: A slot missing")
    width = exact(row.get("sourceWidth"), f"{label}.sourceWidth")
    height = exact(row.get("sourceHeight"), f"{label}.sourceHeight")
    require(width > 0 and height > 0, f"{label}: source size must be positive")
    slot_width = one_value(
        [slot.get("width"), slot.get("sourceWidth")], f"{label} A slot width"
    )
    slot_height = one_value(
        [slot.get("height"), slot.get("sourceHeight")], f"{label} A slot height"
    )
    require(
        (width, height) == (slot_width, slot_height), f"{label}: A slot size mismatch"
    )

    question = gold_question(family, key[1])
    clean = family["clean"]
    clean_width = exact(clean["width"], f"{label} clean width")
    clean_height = exact(clean["height"], f"{label} clean height")
    require(clean_width > 0 and clean_height > 0, f"{label}: invalid clean size")
    require(width * clean_height == height * clean_width, f"{label}: nonuniform scale")
    scale = width / clean_width
    gold = rectangle(question.get("evidence"), f"{label} gold evidence")
    evidence = rectangle(row.get("evidence"), f"{label}.evidence")
    require(
        close(evidence, [value * scale for value in gold]),
        f"{label}: evidence differs from scaled gold",
    )

    require(
        isinstance(manifest_d, dict)
        and isinstance(manifest_d.get("selection"), dict)
        and type(manifest_d["selection"].get("matched")) is bool,
        f"{label}: manifest D.selection.band missing",
    )
    band = manifest_d["selection"].get("band")
    require(
        manifest_d["selection"]["matched"] == (band is not None),
        f"{label}: match/band conflict",
    )
    require("region" in row, f"{label}: region missing")
    if band is None:
        require(row["region"] is None, f"{label}: region must be null")
        return evidence, (Fraction(0), Fraction(0), width, height)
    # Plan regions must use the full four-field shape.
    region = region_rectangle(row["region"], None, f"{label}.region")
    original = region_rectangle(band, width, f"{label} manifest band")
    require(close(region, original), f"{label}: region differs from manifest band")
    return evidence, region


def classify(box, region):
    x, y, w, h = box
    left, top, width, height = region
    if x >= left and y >= top and x + w <= left + width and y + h <= top + height:
        return "full"
    if min(x + w, left + width) > max(x, left) and min(y + h, top + height) > max(
        y, top
    ):
        return "partial"
    return "none"


def verify_plan(plan, expected, families, slots, manifest, graded):
    require(
        isinstance(plan, dict) and isinstance(plan.get("rows"), list),
        "plan: expected a rows array",
    )
    require(
        len(plan["rows"]) == 36, f"plan: expected 36 rows, found {len(plan['rows'])}"
    )
    classes = {}
    for row in plan["rows"]:
        require(isinstance(row, dict), "plan: row must be an object")
        row_id = row.get("id")
        require(
            isinstance(row_id, str) and row_id in expected,
            f"plan: unexpected id {row_id!r}",
        )
        require(row_id not in classes, f"plan: duplicate id {row_id}")
        key, partner = expected[row_id]
        require(
            make_key(row, row_id) == key,
            f"{row_id}: selection mismatch, expected {key}",
        )
        require(
            row.get("pairedWith") == partner, f"{row_id}: pairedWith must be {partner}"
        )
        require(
            key in slots and key in manifest,
            f"{row_id}: missing slot or manifest entry",
        )
        for model in MODELS:
            observed = graded[model][key]
            expected_score = {
                "aCorrect": observed["A"]["contentCorrect"],
                "dCorrect": observed["D"]["contentCorrect"],
                "requeried": observed["D"]["requeried"],
            }
            require(
                row["modelScores"][model] == expected_score,
                f"{row_id}: {model} scores differ",
            )
        evidence, region = check_source(
            row, key, families[key[0]], slots[key], manifest[key], row_id
        )
        components = row.get("components")
        require(
            isinstance(components, list) and components,
            f"{row_id}: components must be an array",
        )
        roles = {}
        for component in components:
            require(
                isinstance(component, dict), f"{row_id}: component must be an object"
            )
            role = component.get("role")
            require(isinstance(role, str) and role, f"{row_id}: invalid component role")
            require(role not in roles, f"{row_id}: duplicate component role {role}")
            box = rectangle(component.get("rect"), f"{row_id}/{role}")
            roles[role] = classify(box, region)
        classes[row_id] = (classify(evidence, region), roles)
    require(set(classes) == set(expected), "plan: missing rows")
    return classes


def verify_scored(scored, classes):
    require(isinstance(scored, list), "scored: expected an array")
    require(len(scored) == 36, f"scored: expected 36 entries, found {len(scored)}")
    seen = set()
    statuses = Counter()
    gold_counts = Counter()
    for entry in scored:
        require(isinstance(entry, dict), "scored: entry must be an object")
        row_id = entry.get("id")
        require(
            isinstance(row_id, str) and row_id in classes,
            f"scored: unexpected id {row_id!r}",
        )
        require(row_id not in seen, f"scored: duplicate id {row_id}")
        seen.add(row_id)
        for field in ("goldRegion", "componentRegion", "regionStatus"):
            require(field in entry, f"{row_id}: missing {field}")
        status = entry["regionStatus"]
        require(status in ("ok", "error"), f"{row_id}: invalid regionStatus")
        gold, roles = classes[row_id]
        actual = entry["componentRegion"]
        require(
            isinstance(actual, dict) and set(actual) == set(roles),
            f"{row_id}: componentRegion roles mismatch",
        )
        wanted_gold = gold if status == "ok" else None
        wanted_roles = roles if status == "ok" else dict.fromkeys(roles)
        require(entry["goldRegion"] == wanted_gold, f"{row_id}: goldRegion mismatch")
        require(actual == wanted_roles, f"{row_id}: componentRegion mismatch")
        statuses[status] += 1
        if status == "ok":
            gold_counts[gold] += 1
    require(seen == set(classes), "scored: missing entries")
    return statuses, gold_counts


def main():
    parser = argparse.ArgumentParser(description="Verify B6 plan and region scores.")
    parser.add_argument("input_dir", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("scored", type=Path)
    parser.add_argument("--families", type=Path)
    parser.add_argument("--slots", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument(
        "--views", type=Path, help="Recorded replay JSONL (default: beside scored.json)"
    )
    args = parser.parse_args()

    families_path = args.families or args.input_dir / "families-exp2-heldout.json"
    slots_path = args.slots or args.input_dir / "slots-exp2-heldout.json"
    manifest_path = args.manifest or slots_path
    families = load_families(families_path)
    slots = index_arm(load_json(slots_path), "A", str(slots_path))
    manifest = index_arm(load_json(manifest_path), "D", str(manifest_path))

    graded = {}
    for model in MODELS:
        graded[model] = load_graded(args.input_dir / model / "graded.jsonl")
        check_grid(model, graded[model])

    expected = reconstruct_pairs(graded, families)
    classes = verify_plan(
        load_json(args.plan), expected, families, slots, manifest, graded
    )
    scored = load_json(args.scored)
    statuses, gold_counts = verify_scored(scored, classes)
    view_path = args.views or args.scored.with_name("views.jsonl")
    views = [
        parse_json(line, "views")
        for line in view_path.read_text(encoding="utf8").splitlines()
    ]
    region_status = {r["id"]: r["views"]["region"]["status"] for r in views}
    require(len(views) == len(region_status) == len(scored), "invalid replay records")
    for row in scored:
        require(
            region_status[row["id"]] == row["regionStatus"],
            f"{row['id']}: replay status differs",
        )
    print(
        "PASS pairs/model=144 families=36 failures=14,11 union=18 "
        "failureFamilies=11 overlap=7 rows=36 "
        f"ok={statuses['ok']} error={statuses['error']} "
        f"gold(full/partial/none)={gold_counts['full']}/"
        f"{gold_counts['partial']}/{gold_counts['none']}"
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        VerificationError,
        OSError,
        UnicodeError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:
        print(f"FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
