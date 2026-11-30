"""Independently validate and score B7 lookup geometry and fallback projections."""

import argparse
import csv
import hashlib
import io
import json
import math
import re
import tempfile
from collections import Counter
from pathlib import Path

from PIL import Image

SIZE = (960, 880)
FULL = (0, 0, *SIZE)
STRATA = ("plain", "label_only", "numeric_decoy")
COLUMNS = {"dispatch": (96, 537), "storage": (154, 616)}
SITES = frozenset(("CEDAR", "MAPLE", "BIRCH", "ASPEN", "ELM", "PINE"))
LOOKUP = re.compile(r"How many units are listed for (CEDAR|MAPLE|BIRCH|ASPEN|ELM|PINE)\?")
NUMBER = re.compile(r"(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)")
SHA = re.compile(r"[0-9a-f]{64}")
HISTORICAL = Path(__file__).resolve().parents[1] / "results/b7-original-requery"
POLICIES = ("baseline", "candidate", "always_original", "oracle", "error_as_keep")
BROAD = {"What is the total number of units?", "Which site has the maximum units?"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key {key}")
        result[key] = value
    return result


def invalid_number(value):
    raise ValueError(f"non-finite JSON number {value}")


def load_json(data):
    return json.loads(data.decode("utf8"), object_pairs_hook=unique_object, parse_constant=invalid_number)


def keyed(rows, field, name):
    require(isinstance(rows, list), f"invalid {name} roster")
    result = {}
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get(field), str), f"invalid {name} row key")
        key = row[field]
        require(key not in result, f"duplicate {name} row {key}")
        result[key] = row
    return result


def roster(actual, expected, name):
    require(actual.keys() == expected.keys(),
            f"{name} roster mismatch, missing={sorted(expected.keys() - actual.keys())}, "
            f"extra={sorted(actual.keys() - expected.keys())}")


def dimension_pair(width, height):
    require(type(width) is int and type(height) is int, "non-integer image dimensions")
    return width, height


def verify_image(root, file, expected_sha, size, format_name):
    path = (root / file).resolve()
    require(path.is_relative_to(root.resolve()), f"image escapes input root: {file}")
    data = path.read_bytes()
    require(isinstance(expected_sha, str) and SHA.fullmatch(expected_sha) and digest(data) == expected_sha,
            f"image SHA mismatch: {file}")
    with Image.open(io.BytesIO(data)) as image:
        require(image.format == format_name and image.size == size and image.mode == "RGB",
                f"image format, dimensions or mode mismatch: {file}")
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        pixels = image.convert("L")
    return pixels, len(data)


def tight_ink(gray, left, top, right, bottom):
    pixels = gray.load()
    points = [(x, y) for y in range(top, bottom) for x in range(left, right) if pixels[x, y] < 128]
    require(points, f"missing main-table ink in {(left, top, right, bottom)}")
    xs, ys = zip(*points, strict=True)
    x, y = min(xs), min(ys)
    return x, y, max(xs) - x + 1, max(ys) - y + 1


def contains(outer, inner):
    left, top, width, height = outer
    x, y, w, h = inner
    return left <= x and top <= y and x + w <= left + width and y + h <= top + height


def site_vector(rows):
    return tuple(sorted((row["site"], row["units"]) for row in rows))


def validate_corpus(root, manifest, ledger):
    reference = load_json((HISTORICAL / "manifest.json").read_bytes())
    historical_gold = load_json((HISTORICAL / "ledger-gold.json").read_bytes())
    require(type(manifest["schema"]) is int and manifest["schema"] == 1
            and manifest["pins"] == reference["pins"], "invalid manifest schema or historical pins")
    require(type(ledger["seed"]) is int and ledger["fontSha256"] == historical_gold["fontSha256"]
            and isinstance(ledger["pillow"], str) and ledger["pillow"], "invalid ledger provenance")
    known_hashes = {p["sha256"] for p in reference["pages"]}
    known_vectors = {site_vector(p["rows"]) for p in historical_gold["pages"]}
    pages = keyed(manifest["pages"], "id", "manifest pages")
    gold_pages = keyed(ledger["pages"], "id", "ledger pages")
    require(len(pages) == 24, "manifest must contain 24 unique pages")
    roster(gold_pages, pages, "ledger page")
    all_questions, lookups, original_sizes = {}, {}, {}
    cells = Counter()
    for page_id, page in pages.items():
        gold = gold_pages[page_id]
        require(re.fullmatch(r"p[0-9]{2}", page_id) and page["file"] == f"images/{page_id}.png",
                f"invalid page identity or file: {page_id}")
        require(dimension_pair(page["width"], page["height"]) == SIZE, f"invalid page dimensions: {page_id}")
        source_sha = page["sha256"]
        require(source_sha == gold["sourceSha256"] and source_sha not in known_hashes,
                f"ledger source SHA mismatch or repeated source: {page_id}")
        gray, original_sizes[page_id] = verify_image(root, page["file"], source_sha, SIZE, "PNG")
        known_hashes.add(source_sha)
        layout, stratum, target_row = gold["layout"], gold["stratum"], gold["targetRow"]
        require(layout in COLUMNS and stratum in STRATA and type(target_row) is int and target_row in range(6),
                f"invalid layout, stratum or target row: {page_id}")
        cells[stratum, layout] += 1
        table = gold["rows"]
        require(isinstance(table, list) and len(table) == 6 and {row["site"] for row in table} == SITES,
                f"invalid ledger sites: {page_id}")
        values = [row["units"] for row in table]
        require(all(type(n) is int and 21 <= n <= 319 for n in values) and len(set(values)) == 6,
                f"invalid ledger units: {page_id}")
        vector = site_vector(table)
        require(vector not in known_vectors, f"repeated site-value vector: {page_id}")
        known_vectors.add(vector)
        require(gold["site"] == table[target_row]["site"] and type(gold["units"]) is int
                and gold["units"] == values[target_row], f"ledger target row mismatch: {page_id}")
        left, right = COLUMNS[layout]
        top = 302 + 63 * target_row
        for key, x0, x1 in (("siteBox", left, right), ("unitsBox", right, 852)):
            actual = tight_ink(gray, x0, top, x1, top + 41)
            declared = gold[key]
            require(isinstance(declared, list) and all(type(n) is int for n in declared)
                    and tuple(declared) == actual and contains(FULL, actual),
                    f"main-table ink box mismatch: {page_id} {key}")
        questions = keyed(page["questions"], "id", "manifest questions")
        require(len(questions) == 2, f"expected two questions: {page_id}")
        page_lookups = 0
        for qid, prompt in questions.items():
            require(re.fullmatch(r"q[0-9]{3}", qid) and qid not in all_questions, f"invalid or duplicate question {qid}")
            text = prompt["text"]
            all_questions[qid] = (page_id, text, source_sha)
            match = LOOKUP.fullmatch(text)
            if match:
                require(qid == gold["lookupId"] and match[1] == gold["site"], f"ledger lookup mismatch: {qid}")
                lookups[qid] = gold
                page_lookups += 1
            else:
                require(text in BROAD, f"invalid ancillary question: {qid}")
        require(page_lookups == 1, f"expected exactly one lookup: {page_id}")
    require(cells == {(stratum, layout): 4 for stratum in STRATA for layout in COLUMNS},
            "unexpected layout or stratum balance")
    return all_questions, lookups, original_sizes


def stage(view, expected_kind, expected_file, root, originals, name):
    require(view["kind"] == expected_kind and view["file"] == expected_file, f"{name} kind or file mismatch")
    region = view["region"]
    require(isinstance(region, dict) and region.keys() == {"left", "top", "width", "height"},
            f"invalid {name} region fields")
    box = tuple(region[k] for k in ("left", "top", "width", "height"))
    require(all(type(n) is int for n in box) and box[2] > 0 and box[3] > 0 and contains(FULL, box)
            and dimension_pair(view["width"], view["height"]) == box[2:], f"invalid {name} region")
    if expected_kind == "original":
        source_sha, source_length = originals
        require(box == FULL and view["mime"] == "image/png" and view["sha256"] == source_sha,
                f"{name} original region, MIME or SHA mismatch")
        _, length = verify_image(root, expected_file, source_sha, SIZE, "PNG")
        require(length == source_length, f"{name} original byte length mismatch")
    else:
        require(box != FULL and view["mime"] == "image/jpeg", f"{name} crop region or MIME mismatch")
        verify_image(root, expected_file, view["sha256"], box[2:], "JPEG")
    return box


def validate_echo(record, expected, name):
    page_id, question, source_sha = expected
    require((record["pageId"], record["question"], record["sourceSha256"]) == expected,
            f"{name} page, question or source SHA mismatch: {record['id']} ({page_id})")


def validate_view(row, expected, original_size, root):
    qid = row["id"]
    validate_echo(row, expected, "prepared view")
    page_id, question, source_sha = expected
    originals = source_sha, original_size
    old_file = f"images/{page_id}.png"
    original = row["original"]
    stage(original, "original", old_file, root, originals, f"{qid} original")
    first = row["first"]
    if first["kind"] == "original":
        require(first == original, f"{qid} original-first must equal the original stage")
        box = FULL
    else:
        box = stage(first, "crop", f"images/{qid}.jpg", root, originals, f"{qid} first")
    expected_retry = first["kind"] == "crop" and question in BROAD
    require(row["retry"] is expected_retry, f"{qid} baseline retry flag mismatch")
    return box


def trace_pair_count(words, site, width, height, qid):
    labels, numbers = [], []
    for word in words:
        require(isinstance(word, dict) and word.keys() == {"text", "box"} and isinstance(word["text"], str),
                f"{qid} invalid trace word")
        box = word["box"]
        require(isinstance(box, list) and len(box) == 4 and
                all(type(n) in (int, float) and math.isfinite(n) and n >= 0 for n in box)
                and contains((0, 0, width, height), box), f"{qid} invalid trace word box")
        x, y, w, h = box
        if w == 0 or h == 0:
            continue
        text = word["text"].strip()
        if text == site:
            labels.append((x, y, w, h))
        elif NUMBER.fullmatch(text):
            numbers.append((x, y, w, h))
    count = 0
    for lx, ly, lw, lh in labels:
        for nx, ny, _, nh in numbers:
            overlap = min(ly + lh, ny + nh) - max(ly, ny)
            count += nx >= lx + lw and 2 * overlap >= min(lh, nh)
    return count


def validate_trace(decision, expected, first, site):
    qid = decision["id"]
    validate_echo(decision, expected, "decision trace")
    kind = first["kind"]
    require(decision["firstSha256"] == first["sha256"] and decision["firstKind"] == kind,
            f"{qid} decision trace first-stage kind or SHA mismatch")
    words = decision["words"]
    action, reason, pair_count = (decision[k] for k in ("action", "reason", "pairCount"))
    require(isinstance(words, list), f"{qid} invalid trace words")
    if kind == "original":
        expected_result = ("keep", "original", None)
        require(not words, f"{qid} original-first trace has OCR words")
    elif reason == "ocr_error":
        expected_result = ("fallback", "ocr_error", None)
        require(not words, f"{qid} OCR error trace has words")
    else:
        count = trace_pair_count(words, site, first["width"], first["height"], qid)
        if count == 1:
            expected_result = ("keep", "unique_pair", count)
        else:
            expected_result = ("fallback", "no_pair" if count == 0 else "multiple_pairs", count)
    require((pair_count is None or type(pair_count) is int) and (action, reason, pair_count) == expected_result,
            f"{qid} decision trace does not match independently computed action, reason or pair count")


def observe(gold, row, decision, region, original_size):
    kind = row["first"]["kind"]
    site_in = contains(region, gold["siteBox"])
    units_in = contains(region, gold["unitsBox"])
    both = site_in and units_in
    request = decision["action"] == "fallback"
    crop = kind == "crop"
    missing = None
    if not both:
        missing = "value_only" if site_in else "label_only" if units_in else "neither"
    return {
        "id": row["id"], "page_id": row["pageId"], "stratum": gold["stratum"], "layout": gold["layout"],
        "target_row": gold["targetRow"], "site": gold["site"], "units": gold["units"],
        "source_sha256": row["sourceSha256"], "first_sha256": row["first"]["sha256"], "first_kind": kind,
        "site_in_first": site_in, "units_in_first": units_in, "initial_both": both,
        "action": decision["action"], "reason": decision["reason"], "pair_count": decision["pairCount"],
        "candidate_final_both": both or request, "always_final_both": both or crop,
        "missing_evidence": missing, "original_bytes": original_size,
        "baseline_request": False, "candidate_request": request, "always_original_request": crop,
        "oracle_request": not both, "error_as_keep_request": request and decision["reason"] != "ocr_error",
    }


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def aggregate(observations):
    count = len(observations)
    initial = sum(row["initial_both"] for row in observations)
    opportunities = count - initial
    policies = {}
    for policy in POLICIES:
        retries = [row for row in observations if row[f"{policy}_request"]]
        redundant = sum(row["initial_both"] for row in retries)
        recovered = len(retries) - redundant
        policies[policy] = dict(
            initial_both=initial, final_both=initial + recovered, recovered=recovered,
            extra_requests=len(retries), extra_original_bytes=sum(row["original_bytes"] for row in retries),
            redundant=redundant, missed_opportunities=opportunities - recovered,
            residual_misses=opportunities - recovered, recovery_fraction=ratio(recovered, opportunities),
            requests_per_recovery=ratio(len(retries), recovered),
        )
    return dict(n=count, initial_both=initial, original_first=sum(r["first_kind"] == "original" for r in observations),
                opportunities=opportunities, limited_evidence=opportunities < 3,
                ocr_errors=sum(r["reason"] == "ocr_error" for r in observations),
                missing_evidence={name: sum(row["missing_evidence"] == name for row in observations)
                                  for name in ("label_only", "value_only", "neither")},
                policies=policies)


def read_input(path, name, digests, *, jsonl=False):
    data = path.read_bytes().replace(b"\r\n", b"\n")
    digests[name] = digest(data)
    if jsonl:
        return [load_json(line) for line in data.splitlines()]
    return load_json(data)


def score(corpus, views_file, decisions_file):
    digests = {}
    manifest = read_input(corpus / "manifest.json", "manifest", digests)
    ledger = read_input(corpus / "ledger-gold.json", "ledger", digests)
    all_questions, lookups, original_sizes = validate_corpus(corpus, manifest, ledger)
    views = keyed(read_input(views_file, "views", digests, jsonl=True), "id", "prepared views")
    decisions = keyed(read_input(decisions_file, "decisions", digests, jsonl=True), "id", "decision trace")
    roster(views, all_questions, "prepared view")
    roster(decisions, lookups, "decision trace")
    prepared = views_file.parent
    observations = []
    for qid, expected in sorted(all_questions.items()):
        row = views[qid]
        original_size = original_sizes[expected[0]]
        region = validate_view(row, expected, original_size, prepared)
        if qid in lookups:
            gold, decision = lookups[qid], decisions[qid]
            validate_trace(decision, expected, row["first"], gold["site"])
            observations.append(observe(gold, row, decision, region, original_size))
    summary = {
        "schema": 1, "input_sha256_lf": digests,
        "reader_accuracy": "not measured",
        "ocr_attempts": sum(row["first_kind"] == "crop" for row in observations),
        "total": aggregate(observations),
        "by_stratum": {s: aggregate([row for row in observations if row["stratum"] == s]) for s in STRATA},
        "by_layout": {layout: aggregate([row for row in observations if row["layout"] == layout])
                      for layout in COLUMNS},
        "by_stratum_layout": {
            f"{s}/{layout}": aggregate([row for row in observations if (row["stratum"], row["layout"]) == (s, layout)])
            for s in STRATA for layout in COLUMNS
        },
    }
    receipt_file = prepared / "receipt.json"
    if receipt_file.is_file():
        receipt = read_input(receipt_file, "prepared_receipt", digests)
        counts = receipt["counts"]
        require("failure" not in receipt
                and receipt["manifestSha256"] == digest((corpus / "manifest.json").read_bytes())
                and receipt["pins"] == manifest["pins"]
                and all(counts[key] == 24 for key in ("pages", "indexCalls", "selectorReads", "originalCalls"))
                and counts["questions"] == len(views)
                and counts["cropCalls"] == sum(row["first"]["kind"] == "crop" for row in views.values())
                and counts["retries"] == sum(row["retry"] for row in views.values()), "invalid prepared view receipt")
    return observations, summary


def publish(out, observations, summary):
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temporary:
        staging = Path(temporary) / "score"
        staging.mkdir()
        with (staging / "observations.csv").open("x", encoding="utf8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(observations[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(observations)
        with (staging / "summary.json").open("x", encoding="utf8", newline="\n") as stream:
            json.dump(summary, stream, indent=2)
            stream.write("\n")
        if out.exists():
            raise FileExistsError(out)
        staging.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("corpus", "views", "decisions", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    publish(args.out, *score(args.corpus, args.views, args.decisions))
