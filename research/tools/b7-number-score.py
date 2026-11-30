"""Compare the three frozen B7 lookup policies against target-row pixel evidence."""
import argparse
import importlib.util
import re
import string
from collections import Counter
from pathlib import Path

spec = importlib.util.spec_from_file_location("column_score", Path(__file__).with_name("b7-table-score.py"))
column = importlib.util.module_from_spec(spec)
spec.loader.exec_module(column)
lookup = column.lookup
require = lookup.require
MARKERS = {"id", "ref", "no", "number", "code", "reference", "identifier"}
UNITS = {"unit", "units", "pcs", "pieces"}
LOWER_ASCII = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
POLICIES = ("first_only", "neighbor", "headers", "context", "always_original", "oracle", "error_as_keep")
IDENTITY = ("id", "pageId", "sourceSha256", "firstSha256")


def normalize(text):
    return text.strip(column.TOKEN_SPACE).strip(string.punctuation).translate(LOWER_ASCII)


def derive(trace):
    if trace["reason"] != "unique_pair":
        return trace["action"], trace["reason"], []
    target = lookup.LOOKUP.fullmatch(trace["question"])[1]
    words = [(w["text"].strip(column.TOKEN_SPACE), w["box"]) for w in trace["words"]
             if w["box"][2] > 0 and w["box"][3] > 0]
    labels = [box for text, box in words if text == target]
    numbers = [box for text, box in words if lookup.NUMBER.fullmatch(text)]
    pairs = [(site, num) for site in labels for num in numbers if column.right_neighbor(site, num)]
    require(len(pairs) == 1, "expected one verified numeric pair")
    number = pairs[0][1]
    right = number[0] + number[2]
    candidates = [(box[0], idx, normalize(text)) for idx, (text, box) in enumerate(words)
                  if column.right_neighbor(number, box) and box[0] - right <= 8 * number[3]]
    window = [token for _, _, token in sorted(candidates) if token][:3]
    for i, token in enumerate(window):
        if token in MARKERS:
            if UNITS.intersection(window[:i]):
                return "keep", "unit_before_reference", window
            return "fallback", "reference_cue", window
    return "keep", "no_reference_cue", window


def aggregate(rows):
    initial = sum(r["initial_both"] for r in rows)
    n = len(rows)
    yes = {"final_both": 0, "extra_requests": 0, "extra_original_bytes": 0, "recovered": 0,
           "redundant": 0, "false_keeps": 0}
    policies = {p: dict(yes) for p in POLICIES}
    transitions = {a: {b: 0 for b in ("keep", "fallback")} for a in ("keep", "fallback")}
    rescued = redundant = 0
    for row in rows:
        present = row["initial_both"]
        old, new = row["legacy_action"], row["context_action"]
        require(not (old == "fallback" and new == "keep"), "nested policy violation")
        transitions[old][new] += 1
        if old == "keep" and new == "fallback":
            rescued += not present
            redundant += present
        actions = {"first_only": False, "neighbor": old == "fallback", "headers": row["header_action"] == "fallback",
                   "context": new == "fallback", "always_original": row["first_kind"] == "crop", "oracle": not present,
                   "error_as_keep": new == "fallback" and row["context_reason"] != "ocr_error"}
        for policy, ask in actions.items():
            m = policies[policy]
            m["extra_requests"] += ask
            m["extra_original_bytes"] += row["original_bytes"] * ask
            m["final_both"] += ask or present
            m["recovered"] += ask and not present
            m["redundant"] += ask and present
            m["false_keeps"] += not ask and not present
    for m in policies.values():
        m["adequate_keep_fraction"] = (initial - m["redundant"]) / initial if initial else None
        m["rescue_fraction"] = m["recovered"] / (n - initial) if n != initial else None
    return {"n": n, "initial_both": initial, "missing": n - initial, "newly_recovered": rescued,
            "newly_redundant": redundant, "action_transitions": transitions, "policies": policies}


def read_index(path, key, digests, jsonl=False):
    return lookup.keyed(lookup.read_input(path, key, digests, jsonl=jsonl), "id", key)


def check_derived(record, trace, expected, extra_field):
    require(set(record) == {*IDENTITY, "action", "reason", extra_field}, "derived decision schema mismatch")
    require(all(record[key] == trace[key] for key in IDENTITY), "derived decision identity mismatch")
    if extra_field == "headerPairCount":
        require(record[extra_field] is None or type(record[extra_field]) is int, "invalid count")
    require((record["action"], record["reason"], record[extra_field]) == expected, "derived decision mismatch")


def score(corpus, views_file, trace_file, column_file, context_file, ideal_file):
    digests = {}
    manifest = lookup.read_input(corpus / "manifest.json", "manifest", digests)
    ledger = lookup.read_input(corpus / "ledger-gold.json", "ledger", digests)
    gold = lookup.keyed(ledger["pages"], "id", "ledger")
    pages = lookup.keyed(manifest["pages"], "id", "manifest")
    require(set(pages) == set(gold) == {f"p{i:02}" for i in range(1, 25)}, "page roster mismatch")
    views = read_index(views_file, "views", digests, True)
    traces = read_index(trace_file, "trace", digests, True)
    columns = read_index(column_file, "column", digests, True)
    contexts = read_index(context_file, "context", digests, True)
    ideals = read_index(ideal_file, "ideal", digests)
    require(len(views) == 48 and len(traces) == 24 and list(traces) == list(columns) == list(contexts),
            "decision roster or order mismatch")
    expected_ids, expected_lookups, rows = [], [], []
    for pid, m in sorted(pages.items()):
        g = gold[pid]
        require(m["file"] == f"images/{pid}.png" and m["sha256"] == g["sourceSha256"] and
                (m["width"], m["height"]) == lookup.SIZE and len(m["questions"]) == 2, "manifest mismatch")
        gray, byte_length = lookup.verify_image(corpus, m["file"], m["sha256"], lookup.SIZE, "PNG")
        left, right = lookup.COLUMNS[g["layout"]]
        idx = g["targetRow"]
        require(type(idx) is int and idx in range(6) and g["rows"][idx] == {"site": g["site"], "units": g["units"]},
                "target row mismatch")
        y = 302 + 63 * idx
        for field, x, width in (("siteBox", left, 140), ("unitsBox", right, 60)):
            box = lookup.tight_ink(gray, x, y, x + width, y + 42)
            require(tuple(g[field]) == box and lookup.contains(lookup.FULL, box), "source reference box mismatch")
        for prompt in m["questions"]:
            qid, question = prompt["id"], prompt["text"]
            expected_ids.append(qid)
            query = pid, question, m["sha256"]
            v = views[qid]
            region = lookup.validate_view(v, query, byte_length, views_file.parent)
            if qid != g["lookupId"]:
                require(question in lookup.BROAD, "unexpected ancillary question")
                continue
            expected_lookups.append(qid)
            require(question == f"How many units are listed for {g['site']}?", "lookup identity mismatch")
            tr, c, h, ideal = traces[qid], contexts[qid], columns[qid], ideals[qid]
            lookup.validate_trace(tr, query, v["first"], g["site"])
            check_derived(c, tr, derive(tr), "windowTokens")
            check_derived(h, tr, column.derive_column(tr), "headerPairCount")
            require(ideal["pageId"] == pid and ideal["sourceSha256"] == m["sha256"], "ideal identity mismatch")
            ia = derive({"question": question, "reason": "unique_pair", "words": ideal["words"]})
            require(ia == (ideal["action"], ideal["reason"], ideal["windowTokens"]), "ideal trace mismatch")
            a, b = (lookup.contains(region, g[k]) for k in ("siteBox", "unitsBox"))
            rows.append(dict(id=qid, page_id=pid, page_class=g["pageClass"], pair_id=g["pairId"], family=g["family"],
                             phrase=g["phrase"], layout=g["layout"], unit_qualifier=g["unitQualifier"], site=g["site"],
                             units=g["units"], business_number=g["businessNumber"], original_bytes=byte_length,
                             source_sha=m["sha256"], first_sha=tr["firstSha256"], first_kind=tr["firstKind"],
                             site_in_first=a, units_in_first=b, initial_both=a and b, legacy_action=tr["action"],
                             legacy_reason=tr["reason"], header_action=h["action"], context_action=c["action"],
                             context_reason=c["reason"], window=" ".join(c["windowTokens"]), ideal_action=ideal["action"],
                             ideal_reason=ideal["reason"], ideal_window=" ".join(ideal["windowTokens"]),
                             action_changed_from_ideal=c["action"] != ideal["action"],
                             reason_changed_from_ideal=c["reason"] != ideal["reason"],
                             window_changed_from_ideal=c["windowTokens"] != ideal["windowTokens"],
                             mixed_digit_letter_token=any(re.search(r"[0-9][(]?[A-Za-z]|[A-Za-z][)]?[0-9]", t["text"])
                                                          for t in tr["words"])))
    require(set(expected_ids) == set(views) and len(set(expected_ids)) == 48, "view roster mismatch")
    require(expected_lookups == list(traces) and set(ideals) == set(traces), "lookup roster mismatch")
    def groups(key, subset):
        return {k: aggregate([r for r in subset if r[key] == k]) for k in sorted({r[key] for r in subset})}
    by_class = groups("page_class", rows)
    require(set(by_class) == {"distractor", "legitimate"} and all(x["n"] == 12 for x in by_class.values()), "class balance")
    true = [r for r in rows if r["page_class"] == "legitimate"]
    total = aggregate(rows)
    original_kept = sum(r["initial_both"] and r["legacy_action"] == "keep" for r in true)
    gate = {"rescued_distractor": by_class["distractor"]["newly_recovered"] > 0,
            "observed_eligible_true_quantity": original_kept > 0,
            "zero_added_redundancy_on_adequate_true": by_class["legitimate"]["newly_redundant"] == 0,
            "fewer_requests_than_headers": total["policies"]["context"]["extra_requests"] < total["policies"]["headers"]["extra_requests"]}
    return rows, {"total": total, "by_class": by_class, "by_layout": groups("layout", rows),
                  "by_family": groups("family", rows), "by_pair": groups("pair_id", rows),
                  "by_true_qualifier": {str(k).lower(): v for k,v in groups("unit_qualifier", true).items()},
                  "adequate_neighbor_kept_true": original_kept, "threshold_predicates": gate,
                  "meets_policy_threshold": all(gate.values()), "ocr_errors": sum(r["legacy_reason"] == "ocr_error" for r in rows),
                  "ideal_action_mismatch_ids": [r["id"] for r in rows if r["action_changed_from_ideal"]],
                  "ideal_reason_mismatch_ids": [r["id"] for r in rows if r["reason_changed_from_ideal"]],
                  "ideal_window_mismatch_ids": [r["id"] for r in rows if r["window_changed_from_ideal"]],
                  "input_sha256_canonical_lf": digests}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for field in ("corpus", "views", "trace", "column", "context", "ideal", "out"):
        ap.add_argument("--" + field, type=Path, required=True)
    args = ap.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    lookup.publish(args.out, *score(args.corpus, args.views, args.trace, args.column, args.context, args.ideal))
