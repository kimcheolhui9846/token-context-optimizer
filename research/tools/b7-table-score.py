"""Validate paired B7 traces and score coverage after a projected successful original return.

Both target ink boxes must fit the first crop. A fallback adds one request and
the verified source PNG's bytes. The projection assumes that original returns
successfully and measures evidence coverage only.
"""

import argparse
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("b7_lookup_score", Path(__file__).with_name("b7-lookup-score.py"))
lookup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lookup)

IDENTITY = ("id", "pageId", "sourceSha256", "firstSha256")
COLUMN_FIELDS = {*IDENTITY, "action", "reason", "headerPairCount"}
TRACE_FIELDS = {*IDENTITY, "question", "firstKind", "words", "pairCount", "action", "reason"}
POLICIES = ("baseline", "neighbor", "table_column", "always_original", "oracle", "error_as_keep")
ACTIONS = ("keep", "fallback")
# ECMAScript trim includes the BOM and excludes Python-only control separators.
TOKEN_SPACE = "\x09\x0a\x0b\x0c\x0d\x20\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007" \
              "\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"


def right_neighbor(left, right):
    lx, ly, lw, lh = left
    rx, ry, _, rh = right
    overlap = min(ly + lh, ry + rh) - max(ly, ry)
    return rx >= lx + lw and 2 * overlap >= min(lh, rh)


def derive_column(trace):
    """Use only verified crop OCR words after the inherited neighbor gate."""
    if trace["reason"] != "unique_pair":
        return trace["action"], trace["reason"], None

    site = lookup.LOOKUP.fullmatch(trace["question"])[1]
    tokens = [(word["text"].strip(TOKEN_SPACE), word["box"]) for word in trace["words"]
              if word["box"][2] > 0 and word["box"][3] > 0]
    labels = [box for text, box in tokens if text == site]
    numbers = [box for text, box in tokens if lookup.NUMBER.fullmatch(text)]
    pairs = [(label, number) for label in labels for number in numbers if right_neighbor(label, number)]
    lookup.require(len(pairs) == 1, f"{trace['id']} column decision cannot identify the unique legacy pair")
    label, number = pairs[0]
    target_top = min(label[1], number[1])
    site_heads = [box for text, box in tokens if text == "SITE" and box[1] + box[3] <= target_top
                  and 2 * abs(label[0] - box[0]) <= box[2]]
    units_heads = [box for text, box in tokens if text == "UNITS" and box[1] + box[3] <= target_top
                   and 2 * abs(number[0] - box[0]) <= box[2]]
    count = sum(right_neighbor(left, right) for left in site_heads for right in units_heads)
    if count == 1:
        return "keep", "table_column_match", count
    return "fallback", "no_table_header" if count == 0 else "ambiguous_table_header", count


def observe(row, column):
    legacy_action, legacy_reason = row["action"], row["reason"]
    action, reason, count = column
    initial = row["initial_both"]
    neighbor_request = row["candidate_request"]
    column_request = action == "fallback"

    # The header gate can only turn a neighbor keep into a fallback.
    lookup.require(not neighbor_request or column_request, f"{row['id']} violates action nesting")
    lookup.require(not column_request or row["first_kind"] == "crop",
                   f"{row['id']} cannot request another original after an original-first view")
    added = column_request and not neighbor_request
    requests = {
        "baseline": row["baseline_request"],
        "neighbor": neighbor_request,
        "table_column": column_request,
        "always_original": row["always_original_request"],
        "oracle": row["oracle_request"],
        "error_as_keep": column_request and reason != "ocr_error",
    }
    return {
        "id": row["id"], "page_id": row["page_id"], "stratum": row["stratum"], "layout": row["layout"],
        "target_row": row["target_row"], "site": row["site"], "units": row["units"],
        "source_sha256": row["source_sha256"], "first_sha256": row["first_sha256"],
        "first_kind": row["first_kind"], "site_in_first": row["site_in_first"],
        "units_in_first": row["units_in_first"], "initial_both": initial,
        "legacy_action": legacy_action, "legacy_reason": legacy_reason,
        "legacy_pair_count": row["pair_count"], "column_action": action,
        "column_reason": reason, "header_pair_count": count, "original_bytes": row["original_bytes"],
        "newly_recovered": added and not initial, "newly_redundant": added and initial,
        **{f"{policy}_request": request for policy, request in requests.items()},
        **{f"{policy}_final_both": initial or request for policy, request in requests.items()},
    }


def aggregate(rows):
    initial = sum(row["initial_both"] for row in rows)
    opportunities = len(rows) - initial
    policies = {}
    for policy in POLICIES:
        requested = [row for row in rows if row[f"{policy}_request"]]
        redundant = sum(row["initial_both"] for row in requested)
        recovered = len(requested) - redundant
        policies[policy] = {
            "final_both": initial + recovered,
            "recovered": recovered,
            # Every incomplete final view is a false keep under this projection.
            "missed_opportunities": opportunities - recovered,
            "extra_requests": len(requested),
            "redundant": redundant,
            "extra_original_bytes": sum(row["original_bytes"] for row in requested),
        }

    transitions = {legacy: {column: 0 for column in ACTIONS} for legacy in ACTIONS}
    discordances = []
    for row in rows:
        transitions[row["legacy_action"]][row["column_action"]] += 1
        if row["table_column_final_both"] != row["neighbor_final_both"]:
            lookup.require(row["table_column_final_both"], f"{row['id']} violates coverage nesting")
            discordances.append({"id": row["id"], "direction": "incomplete_to_complete"})
    return {
        "n": len(rows),
        "initial_both": initial,
        "opportunities": opportunities,
        "ocr_errors": sum(row["column_reason"] == "ocr_error" for row in rows),
        "limited_evidence": opportunities < 3,
        "newly_recovered": sum(row["newly_recovered"] for row in rows),
        "newly_redundant": sum(row["newly_redundant"] for row in rows),
        "action_transitions": transitions,
        "coverage_discordances": discordances,
        "policies": policies,
    }


def score(corpus, views_file, trace_file, column_file):
    digests = {}
    views = lookup.keyed(lookup.read_input(views_file, "views", digests, jsonl=True), "id", "prepared views")
    traces = lookup.keyed(lookup.read_input(trace_file, "decisions", digests, jsonl=True), "id", "decision trace")
    columns = lookup.keyed(lookup.read_input(column_file, "column", digests, jsonl=True), "id", "column")
    lookup.roster(columns, traces, "column")
    lookup.require(views.keys() == {f"q{i:03}" for i in range(1, 49)}, "invalid prepared question roster")
    expected_order = [qid for qid, view in views.items() if lookup.LOOKUP.fullmatch(view["question"])]
    lookup.require(list(traces) == expected_order == sorted(traces), "decision trace order mismatch")
    lookup.require(list(columns) == list(traces), "column order mismatch")

    lookup.require({trace.get("pageId") for trace in traces.values()} == {f"p{i:02}" for i in range(1, 25)},
                   "invalid decision trace page roster")

    # Validate identity and field shape before scoring any input images.
    for qid, trace in traces.items():
        column = columns[qid]
        lookup.require(trace.keys() == TRACE_FIELDS, f"{qid} invalid decision trace fields")
        lookup.require(column.keys() == COLUMN_FIELDS, f"{qid} invalid column fields")
        lookup.require(all(column[key] == trace[key] for key in IDENTITY), f"{qid} column identity mismatch")
        count = column["headerPairCount"]
        lookup.require(count is None or type(count) is int, f"{qid} invalid column decision header pair count")

    # #182 independently checks the corpus, images, geometry, original byte
    # lengths, word boxes, OCR errors and legacy actions. Match its input
    # digests to the snapshots above so they cannot be swapped between reads.
    rows, provenance = lookup.score(corpus, views_file, trace_file)
    for key in ("views", "decisions"):
        lookup.require(provenance["input_sha256_lf"][key] == digests[key], f"{key} changed during scoring")

    observations = []
    for row in rows:
        qid = row["id"]
        expected = derive_column(traces[qid])
        column = columns[qid]
        reported = (column["action"], column["reason"], column["headerPairCount"])
        lookup.require(reported == expected, f"{qid} column decision contradicts independently derived evidence")
        observations.append(observe(row, expected))

    summary = {
        "total": aggregate(observations),
        "by_stratum": {stratum: aggregate([r for r in observations if r["stratum"] == stratum])
                       for stratum in lookup.STRATA},
        "by_layout": {layout: aggregate([r for r in observations if r["layout"] == layout])
                      for layout in lookup.COLUMNS},
        "by_stratum_layout": {
            f"{stratum}/{layout}": aggregate(
                [r for r in observations if (r["stratum"], r["layout"]) == (stratum, layout)])
            for stratum in lookup.STRATA for layout in lookup.COLUMNS
        },
    }
    return observations, summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("corpus", "views", "trace", "column", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    lookup.publish(args.out, *score(args.corpus, args.views, args.trace, args.column))
