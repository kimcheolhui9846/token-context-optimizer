"""Adjudicate frozen B7 policies against the independent holdout's source ink boxes."""
import argparse
import csv
import hashlib
import io
import json
from collections import defaultdict
from pathlib import Path

from PIL import Image


SIZE = (960, 880)
FULL = (0, 0, *SIZE)
SITES = {"ASPEN", "BIRCH", "CEDAR", "ELM", "MAPLE", "PINE"}
ROSTER = tuple((f"p{i:02}", f"q{2*i-1:03}", f"q{2*i:03}") for i in range(1, 25))
LOOKUPS = {lookup: lookup for _, lookup, _ in ROSTER}
PAGE_OWNERS = {page: lookup for page, lookup, _ in ROSTER}
VIEW_OWNERS = {qid: lookup for _, lookup, broad in ROSTER for qid in (lookup, broad)}
BROAD = {"What is the total number of units?", "Which site has the maximum units?"}
POLICIES = {"neighbor": "#182", "context": "#184"}
METRICS = {
    "terminal_evidence": "projected_terminal_evidence",
    "false_keep": "false_keeps",
    "request": "requests",
    "redundant": "redundant_requests",
    "recovery": "recoveries",
    "original_bytes": "projected_original_bytes",
}
OBSERVATION_FIELDS = (
    "id", "page_id", "site", "units", "class", "layout", "qualified",
    "site_box", "units_box", "source_sha256", "first_sha256", "first_kind", "first_region",
    "original_bytes", "site_in_first", "units_in_first", "initial_both", "eligible_crop",
    "neighbor_action", "neighbor_reason", "context_action", "context_reason",
    "paired_transition", "opportunity_class", "ocr_error", "status", "issues",
    *(f"{policy}_{metric}" for policy in POLICIES for metric in METRICS),
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def contains(outer, inner):
    return (outer[0] <= inner[0] < inner[2] <= outer[2]
            and outer[1] <= inner[1] < inner[3] <= outer[3])


def ink_box(value):
    require(isinstance(value, list) and len(value) == 4
            and all(type(n) is int for n in value) and contains(FULL, value),
            "gold ink box outside source or malformed")


def verify_image(root, file, expected_hash, size, fmt):
    path = root / file
    require(path.resolve().is_relative_to(root.resolve()), "image path leaves input directory")
    data = path.read_bytes()
    require(sha256(data) == expected_hash, "image SHA-256 mismatch")
    with Image.open(io.BytesIO(data)) as image:
        require(image.format == fmt and image.size == size, "image format or size mismatch")
        image.load()
        if fmt == "PNG":
            require(image.mode == "RGB", "source PNG must be RGB")
            return len(data), sha256(image.tobytes())
    return len(data), None


def region(stage):
    fields = stage["region"]
    left, top, width, height = (fields[key] for key in ("left", "top", "width", "height"))
    require(all(type(n) is int for n in (left, top, width, height)), "noninteger stage region")
    require((stage["width"], stage["height"]) == (width, height), "stage size and region mismatch")
    box = (left, top, left + width, top + height)
    require(contains(FULL, box), "stage region outside source")
    return box


def validate_view(root, row, page_id, prompt, source_hash):
    require((row["pageId"], row["question"], row["sourceSha256"]) ==
            (page_id, prompt["text"], source_hash), "view page, question or source hash mismatch")
    original = row["original"]
    name = f"images/{page_id}.png"
    require((original["kind"], original["file"], original["sha256"], original["mime"], region(original))
            == ("original", name, source_hash, "image/png", FULL), "invalid prepared original")
    verify_image(root, name, source_hash, SIZE, "PNG")

    first = row["first"]
    box = region(first)
    if first["kind"] == "original":
        require(first == original, "first-original differs from prepared original")
    else:
        name = f"images/{prompt['id']}.jpg"
        require((first["kind"], first["file"], first["mime"]) == ("crop", name, "image/jpeg"),
                "invalid prepared crop")
        verify_image(root, name, first["sha256"], (box[2] - box[0], box[3] - box[1]), "JPEG")
    return box


def validate_gold(gold, page_id, source_hash):
    require(gold["pageId"] == page_id and gold["sourceSha256"] == source_hash,
            "gold page or source hash mismatch")
    require(gold["class"] in ("business", "quantity") and type(gold["qualified"]) is bool
            and isinstance(gold["layout"], str) and bool(gold["layout"]), "invalid gold strata")
    require(type(gold["units"]) is int and gold["site"] in SITES, "invalid gold site or integer units")
    for key in ("siteBox", "unitsBox"):
        ink_box(gold[key])
    for word in gold.get("noteWords", []):
        ink_box(word["box"])
    rows = gold["rows"]
    require(len(rows) == 6, "gold must have six source rows")
    quantities = {}
    for row in rows:
        site = row["site"].strip().upper()
        require(row["site"].isascii() and site in SITES and site not in quantities
                and type(row["units"]) is int, "invalid or duplicate source row")
        quantities[site] = row["units"]
    require(quantities[gold["site"]] == gold["units"], "gold target differs from source row")
    return tuple(quantities[site] for site in sorted(SITES))


def validate_trace(trace, name, view):
    first = view["first"]
    require((trace["pageId"], trace["sourceSha256"], trace["firstSha256"]) ==
            (view["pageId"], view["sourceSha256"], first["sha256"]),
            "trace page, source or first hash mismatch")
    if name == "neighbor":
        require(trace["question"] == view["question"] and trace["firstKind"] == first["kind"],
                "trace question or first kind mismatch")
    action, reason = trace["action"], trace["reason"]
    require(action in ("keep", "fallback") and isinstance(reason, str) and bool(reason),
            "unknown trace action or missing reason")
    if first["kind"] == "original":
        require(action == "keep" and reason == "original" and not trace.get("words"),
                "first-original must keep and skip OCR")
    else:
        require(reason != "original", "crop trace reports a first-original outcome")
    if reason == "ocr_error":
        require(action == "fallback" and not trace.get("words") and trace.get("pairCount") is None,
                "OCR error must fall back without OCR words or pairs")
    return action == "fallback", reason == "ocr_error"


class Inputs:
    def __init__(self):
        self.invalid = defaultdict(list)
        self.missing = defaultdict(list)
        self.digests = {}

    def read(self, name, path, owners, *, trace=False):
        """Index known IDs and keep every structural failure explicit in the run."""
        def issue(message, owner=None):
            self.invalid[owner].append(f"{name}: {message}")

        try:
            data = path.read_bytes()
            self.digests[name] = sha256(data)
            raw = data.decode("utf-8")
            if trace:
                rows = []
                for i, line in enumerate(raw.splitlines(), 1):
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        issue(f"malformed JSON at line {i}")
            else:
                rows = json.loads(raw)["pages"]
                require(isinstance(rows, list), "pages must be an array")
        except FileNotFoundError:
            rows = []
        except (KeyError, TypeError, OSError, ValueError) as error:
            issue(f"unreadable input ({error})")
            rows = []

        index = {}
        for row in rows:
            key = row.get("id") if isinstance(row, dict) else None
            if not isinstance(key, str) or key not in owners:
                issue(f"unexpected row ID {key!r}")
            elif key in index:
                issue(f"duplicate row {key}", owners[key])
            else:
                index[key] = row
        missing = self.missing if trace else self.invalid
        for key in sorted(owners.keys() - index.keys()):
            missing[owners[key]].append(f"{name}: missing row {key}")
        return index

    def check(self, qid, label, operation, *args):
        try:
            return operation(*args)
        except FileNotFoundError:
            problems = self.invalid if label == "source" else self.missing
            problems[qid].append(f"{label}: missing image file")
        except (KeyError, TypeError, AttributeError, ValueError, OSError) as error:
            self.invalid[qid].append(f"{label}: {error}")
        return None


def validate_manifest(page, page_id, lookup, broad, gold):
    name = f"images/{page_id}.png"
    require(page["file"] == name and (page["width"], page["height"]) == SIZE,
            "manifest source path or size mismatch")
    prompts = page["questions"]
    require(isinstance(prompts, list) and len(prompts) == 2
            and {prompt["id"] for prompt in prompts} == {lookup, broad}, "manifest question roster mismatch")
    by_id = {prompt["id"]: prompt for prompt in prompts}
    site = gold["site"] if gold is not None else None
    if site is not None:
        require(by_id[lookup]["text"] == f"How many units are listed for {site}?",
                "lookup question does not match gold site")
    require(by_id[broad]["text"] in BROAD, "invalid ancillary question")
    return by_id


def policy_metrics(initial, request, size):
    return dict(terminal_evidence=initial or request, false_keep=not initial and not request,
                request=request, redundant=initial and request, recovery=not initial and request,
                original_bytes=size if request else 0)


def opportunity_class(kind, initial, neighbor_requests):
    if kind == "original":
        return "first_original"
    if not initial:
        return "inadequate_crop"
    return "adequate_crop_baseline_request" if neighbor_requests else "adequate_crop_baseline_keep"


def observe(inputs, lookup, page_id, gold, view, box, size, traces):
    row = {"id": lookup, "page_id": page_id, "original_bytes": size}
    if gold is not None:
        row.update({field: gold.get(field) for field in ("site", "units", "class", "layout", "qualified")})
        row.update(site_box=gold.get("siteBox"), units_box=gold.get("unitsBox"),
                   source_sha256=gold.get("sourceSha256"))
    if view is not None and box is not None:
        first = view["first"]
        row.update(first_sha256=first["sha256"], first_kind=first["kind"], first_region=box)
    for policy, trace in traces.items():
        if trace is not None:
            row.update({f"{policy}_action": trace.get("action"), f"{policy}_reason": trace.get("reason")})
    if box is None or gold is None or inputs.invalid.get(lookup):
        return row

    site_present, units_present = (contains(box, gold[key]) for key in ("siteBox", "unitsBox"))
    initial = site_present and units_present
    kind = row["first_kind"]
    decisions = {name: inputs.check(lookup, name, validate_trace, trace, name, view)
                 for name, trace in traces.items() if trace is not None}
    if any(decision[1] for decision in decisions.values() if decision is not None):
        row["ocr_error"] = True
    if all(decisions.get(name) is not None for name in POLICIES):
        neighbor_requests, neighbor_error = decisions["neighbor"]
        context_requests, context_error = decisions["context"]
        row["ocr_error"] = neighbor_error or context_error
        if neighbor_error != context_error:
            inputs.invalid[lookup].append("paired OCR error flags differ")
        if neighbor_requests and not context_requests:
            inputs.invalid[lookup].append("request-to-keep violates policy nesting")
        row["paired_transition"] = "/".join("request" if asks else "keep"
                                             for asks in (neighbor_requests, context_requests))
    if inputs.invalid.get(lookup):
        return row

    row.update(site_in_first=site_present, units_in_first=units_present, initial_both=initial,
               eligible_crop=kind == "crop" and initial)
    if decisions.get("neighbor") is not None:
        row["opportunity_class"] = opportunity_class(kind, initial, decisions["neighbor"][0])
    for policy, decision in decisions.items():
        if decision is not None:
            outcomes = policy_metrics(initial, decision[0], size)
            row.update({f"{policy}_{metric}": result for metric, result in outcomes.items()})
    return row


def ratio(numerator, count):
    return {"numerator": numerator, "denominator": count or None,
            "fraction": numerator / count if count else None}


def aggregate(rows, publish_outcomes):
    ids = [row["id"] for row in rows]
    counts = {status: sum(row["status"] == status for row in rows)
              for status in ("valid", "incomplete", "invalid")}
    summary = dict(n=len(ids), ids=ids, counts=counts,
                   ocr_errors=sum(row.get("ocr_error") is True for row in rows),
                   technical_failures=sum(row["technical_failure"] for row in rows),
                   initial_evidence=None, eligible_crops=None, opportunity_classes=None,
                   opportunities=None, transitions=None, policies=None)
    if not publish_outcomes:
        return summary

    summary["initial_evidence"] = ratio(sum(row["initial_both"] for row in rows), len(rows))
    summary["eligible_crops"] = ratio(sum(row["eligible_crop"] for row in rows), len(rows))
    classes = ("first_original", "inadequate_crop", "adequate_crop_baseline_request",
               "adequate_crop_baseline_keep")
    summary["opportunity_classes"] = {key: sum(row["opportunity_class"] == key for row in rows)
                                      for key in classes}
    opportunities = {}
    for eligible, name, outcome in (
        (True, "adequate_crop_baseline_keep", "newly_redundant"),
        (False, "inadequate_crop_baseline_keep", "newly_recovered"),
    ):
        matching_crops = [row for row in rows if row["first_kind"] == "crop"
                          and row["initial_both"] == eligible]
        candidates = [row for row in matching_crops if not row["neighbor_request"]]
        originals = summary["opportunity_classes"]["first_original"]
        opposite = "inadequate_crop" if eligible else "adequate_crop"
        no_opportunity = {"first_original": originals, opposite: len(rows) - len(matching_crops) - originals,
                          "baseline_request": len(matching_crops) - len(candidates)}
        opportunities[name] = {**ratio(sum(row["context_request"] for row in candidates), len(candidates)),
                               "outcome": outcome, "ids": [row["id"] for row in candidates],
                               "no_opportunity": no_opportunity}
    summary["opportunities"] = opportunities
    summary["transitions"] = {
        transition: {key: sum(row["paired_transition"] == transition and row["initial_both"] == adequate
                              for row in rows)
                     for key, adequate in (("adequate", True), ("inadequate", False))}
        for transition in ("keep/keep", "keep/request", "request/request", "request/keep")
    }
    summary["policies"] = {}
    for policy, number in POLICIES.items():
        outcomes = {key: sum(row[f"{policy}_{metric}"] for row in rows)
                    for metric, key in METRICS.items()}
        outcomes["projected_coverage"] = ratio(outcomes["projected_terminal_evidence"], len(rows))
        summary["policies"][number] = outcomes
    return summary


def score(corpus, prepared, neighbor, context):
    inputs = Inputs()
    public = corpus / "public"
    gold_records = inputs.read("gold", corpus / "gold.json", LOOKUPS)
    pages = inputs.read("manifest", public / "manifest.json", PAGE_OWNERS)
    views = inputs.read("views", prepared / "views.jsonl", VIEW_OWNERS, trace=True)
    traces = {name: inputs.read(name, path, LOOKUPS, trace=True)
              for name, path in (("neighbor", neighbor), ("context", context))}
    sources, regions = {}, {}
    identities = {key: defaultdict(list) for key in ("source PNG", "source RGB", "six-site vector")}
    for page_id, lookup, broad in ROSTER:
        page, gold = pages.get(page_id), gold_records.get(lookup)
        if page is None:
            continue
        prompts = inputs.check(lookup, "manifest", validate_manifest, page, page_id, lookup, broad, gold)
        if prompts is None:
            continue
        digest = page.get("sha256")
        source = inputs.check(lookup, "source", verify_image, public, page["file"], digest, SIZE, "PNG")
        if source is not None:
            sources[lookup] = source[0]
            identities["source PNG"][digest].append(lookup)
            identities["source RGB"][source[1]].append(lookup)
        if gold is not None:
            vector = inputs.check(lookup, "gold", validate_gold, gold, page_id, digest)
            if vector is not None:
                identities["six-site vector"][vector].append(lookup)
        for qid in (lookup, broad):
            if qid in views and source is not None:
                regions[qid] = inputs.check(lookup, qid, validate_view, prepared, views[qid],
                                            page_id, prompts[qid], digest)
    for label, index in identities.items():
        for ids in index.values():
            if len(ids) > 1:
                for qid in ids:
                    inputs.invalid[qid].append(f"duplicate {label} on {', '.join(ids)}")

    rows = []
    for page_id, lookup, _ in ROSTER:
        pair = {name: trace.get(lookup) for name, trace in traces.items()}
        row = observe(inputs, lookup, page_id, gold_records.get(lookup), views.get(lookup),
                      regions.get(lookup), sources.get(lookup), pair)
        invalid, missing = inputs.invalid.get(lookup, []), inputs.missing.get(lookup, [])
        row.update(status="invalid" if invalid else "incomplete" if missing else "valid",
                   issues=invalid + missing, technical_failure=bool(missing))
        rows.append(row)

    invalid_ids = [row["id"] for row in rows if row["status"] == "invalid"]
    technical_ids = [row["id"] for row in rows if row["technical_failure"]]
    global_issues = inputs.invalid.get(None, [])
    status = "invalid" if invalid_ids or global_issues else "incomplete" if technical_ids else "complete"
    publish_outcomes = status == "complete"

    def groups(key, subset):
        strata = defaultdict(list)
        for row in subset:
            value = row.get(key)
            if isinstance(value, str) or type(value) is bool:
                strata[str(value).lower() if type(value) is bool else value].append(row)
        return {value: aggregate(belong, publish_outcomes) for value, belong in sorted(strata.items())}

    return rows, dict(
        status=status, input_sha256=inputs.digests, global_issues=global_issues,
        invalid_ids=invalid_ids, technical_failure_ids=technical_ids,
        ocr_error_ids=[row["id"] for row in rows if row.get("ocr_error") is True],
        realized_original_reader_sends=0,
        total=aggregate(rows, publish_outcomes), by_id=groups("id", rows),
        by_class=groups("class", rows), by_layout=groups("layout", rows),
        by_true_qualifier=groups("qualified", [row for row in rows if row.get("class") == "quantity"]),
        by_class_and_layout={key: groups("layout", [row for row in rows if row.get("class") == key])
                             for key in ("business", "quantity")},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("corpus", "prepared", "neighbor", "context", "out"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir()
    rows, summary = score(args.corpus, args.prepared, args.neighbor, args.context)
    with (args.out / "observations.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=(*OBSERVATION_FIELDS, "technical_failure"))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value) if isinstance(value, (list, tuple)) else value
                             for key, value in row.items()})
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0 if summary["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
