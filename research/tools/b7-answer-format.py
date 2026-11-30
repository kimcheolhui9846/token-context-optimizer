#!/usr/bin/env python3
"""Reconcile the frozen four-arm B7 study and diagnose answer format offline."""
import argparse
import csv
import hashlib
import json
import re
import runpy
import sys
from collections import Counter
from pathlib import Path, PurePosixPath


RESEARCH = Path(__file__).resolve().parents[1]
PARENT = "c09e10aa3d1f822ca482cc26e13da9e973f98bf4"
PINS_SHA256 = "5fc6016cf86627598e01fa4158e14e8634281d60fcdfb41272d040913944cb4e"
RUBRIC = "plans/2026-11-30-b7-answer-format.md"
# LF SHA-256 of the authoritative rubric at commit 46b61d8.
RUBRIC_SHA256 = "b863bf94cda64af80a725323f404f337419ae9de3055b43be0e66631bd43eb33"
ORIGINAL = "b7-original-requery"
ADVANCED = "b7-advanced-readers"
ORIGINAL_MODELS = {
    "openai": "gpt-4o-2024-11-20",
    "anthropic": "claude-haiku-4-5-20251001",
}
ORIGINAL_PROVIDERS = {model: provider for provider, model in ORIGINAL_MODELS.items()}
PRICES = {
    "gpt-4o-2024-11-20": (2500, 1250, 10000),
    "claude-haiku-4-5-20251001": (1000, 0, 5000),
    "claude-opus-5-5": (4000, 0, 20000),
    "claude-fable-5-2": (8000, 0, 40000),
}
ADVANCED_CAPS = {"claude-opus-5-5": 600_000_000, "claude-fable-5-2": 1_200_000_000}
STAGES = ("first", "retry")
TYPES = ("sum", "max", "lookup")
QUESTIONS = {"lookup": 24, "sum": 12, "max": 12}
CATEGORIES = (
    "correct_value_only", "correct_value_extra", "incorrect_value", "unreadable", "indeterminate",
)
OBSERVATION_FIELDS = (
    "model", "id", "page_id", "question_type", "stage", "raw_text", "gold", "candidate",
    "category", "strict_correct", "value_correct", "cost_nanousd", "is_final",
    "format_class", "candidate_raw", "reason", "input_tokens", "output_tokens", "cached_tokens",
)
MATRIX_FIELDS = ("model", "stage", "n", *CATEGORIES, "strict_correct", "value_correct")
EFFECT_FIELDS = (
    "model", "question_type", "n", "n_retry",
    "strict_first", "strict_final", "strict_recovered", "strict_regressed",
    "value_first", "value_final", "value_recovered", "value_regressed",
    "first_cost_nanousd", "retry_cost_nanousd", "total_cost_nanousd",
)

SITES = {site.casefold(): site for site in ("ASPEN", "BIRCH", "CEDAR", "ELM", "MAPLE", "PINE")}
INTEGER = r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|0|[1-9][0-9]*)"
NUMERIC_LOOKING = re.compile(
    r"[+\-\u2212]?(?:[0-9\uff10-\uff19]+(?:,[0-9\uff10-\uff19]{3})*"
    r"(?:\.[0-9\uff10-\uff19]+)?|\.[0-9\uff10-\uff19]+)"
)
OUTER_SPACE = re.compile(r"\A[\s\ufeff]+|[\s\ufeff]+\Z")
# The colon itself delimits Answer:. The prose prefix needs a word boundary.
PREFIX = re.compile(r"(?ai:Answer:)|(?ai:The answer is)(?=\s|\ufeff|$)")
MARKER = re.compile(r"(?ai:UNREADABLE)(?!\w)")
SAME_LINE_PREFIX = re.compile(r"(?<!\w)(?:(?ai:Answer:)|(?ai:The answer is)(?=\s|\ufeff|$))")
ARITHMETIC = re.compile(rf"(?:{INTEGER}(?![0-9,])|[ +\-*x/()])+")
OPERATOR = re.compile(r"[+\-*x/]")
SHA256 = re.compile(r"[0-9a-f]{64}")


class Invalid(Exception):
    """An input differs from the frozen B7 study."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def trim(value):
    return OUTER_SPACE.sub("", value)


def atom(token):
    if re.fullmatch(INTEGER, token):
        return token.replace(",", ""), "number"
    site = SITES.get(token.casefold())
    return (site, "site") if site else None


def conclusion(line, earlier=False):
    prefix = PREFIX.match(line)
    if prefix:
        line = trim(line[prefix.end():])
    if line.endswith(".") and (prefix or not earlier):
        line = trim(line[:-1])
    for wrapper in ("**", chr(96)):
        if line.startswith(wrapper) and line.endswith(wrapper):
            line = trim(line[len(wrapper):-len(wrapper)])
            break
    value = atom(line)
    return (line, *value) if value else None


def equation(line):
    left, equals, right = line.partition("=")
    right = trim(right)
    if (
        equals and re.fullmatch(INTEGER, right) and ARITHMETIC.fullmatch(trim(left))
        and OPERATOR.search(left) and re.search("[0-9]", left)
    ):
        return right, right.replace(",", ""), "number"
    return None


def extract(text, question_type):
    """Return the frozen extraction trace using only visible text and question type."""
    domain = {"lookup": "number", "sum": "number", "max": "site"}[question_type]

    def record(format_class, reason, value=None):
        raw, normalized, actual_domain = value or ("", "", domain)
        return {
            "format_class": format_class,
            "candidate_raw": raw,
            "candidate_norm": normalized,
            "reason": reason if actual_domain == domain else "wrong_domain",
        }

    stripped = trim(text.replace("\r\n", "\n").replace("\r", "\n"))
    if not stripped:
        return record("indeterminate", "blank")
    value = atom(stripped)
    if value:
        return record("atomic", "atom", (stripped, *value))
    if NUMERIC_LOOKING.fullmatch(stripped):
        return record("atomic", "wrong_domain", (stripped, stripped, domain))

    lines = [line for raw in stripped.split("\n") if (line := trim(raw))]
    leading = MARKER.match(lines[0])
    trailing = lines[-1].casefold() == "unreadable"
    explicit = [value for line in lines[:-1] if (value := conclusion(line, earlier=True))]
    final = conclusion(lines[-1])
    reason = "conclusion"
    if final is None:
        final = equation(lines[-1])
        reason = "equation"
    if leading or trailing:
        same_line = leading and any(
            conclusion(lines[0][match.start():])
            for match in SAME_LINE_PREFIX.finditer(lines[0], leading.end())
        )
        if same_line or explicit or final:
            return record("indeterminate", "conflict")
        return record("unreadable", "marker")
    if final is None:
        return record("indeterminate", "unsupported")
    if any(earlier[1] != final[1] for earlier in explicit):
        return record("indeterminate", "conflict")
    return record("decorated", reason, final)


def hash_lf(payload):
    return hashlib.sha256(payload.replace(b"\r\n", b"\n")).hexdigest()


def read_pinned(path, digest):
    data = path.read_bytes()
    require(hash_lf(data) == digest, f"SHA-256 mismatch: {path.name}")
    return data


def load_inputs(root):
    inputs = json.loads(read_pinned(root / "b7-answer-format" / "inputs.json", PINS_SHA256))
    require(inputs["parent"] == PARENT, "wrong pinned parent")
    rubric_pin = inputs["rubricSha256LF"]
    require(rubric_pin == RUBRIC_SHA256, "inputs.json rubricSha256LF differs from the committed rubric")
    read_pinned(RESEARCH / RUBRIC, rubric_pin)
    files = {}
    for name, digest in inputs["filesSha256LF"].items():
        relative = PurePosixPath(name).relative_to("research")
        path = (
            root.joinpath(*relative.parts[1:])
            if relative.parts[0] == "results"
            else RESEARCH.joinpath(*relative.parts)
        )
        files[relative.as_posix()] = read_pinned(path, digest)
    return inputs, files


def question_type(prompt):
    if prompt == "What is the total number of units?":
        return "sum"
    if prompt == "Which site has the maximum units?":
        return "max"
    if re.fullmatch(r"How many units are listed for (ASPEN|BIRCH|CEDAR|ELM|MAPLE|PINE)\?", prompt):
        return "lookup"
    raise Invalid(f"unknown frozen question prompt: {prompt!r}")


def roster(views):
    require(sorted(views) == [f"q{i:03}" for i in range(1, 49)], "incorrect question roster")
    require(
        Counter(question_type(view["question"]) for view in views.values()) == QUESTIONS,
        "incorrect question type counts",
    )
    calls = {}
    for qid, view in sorted(views.items()):
        retry = re.search(r"\b(?:total|maximum)\b", view["question"], re.IGNORECASE) is not None
        require(view["first"]["kind"] == "crop", f"{qid}: expected first crop")
        require(view["original"]["kind"] == "original", f"{qid}: expected whole-page retry view")
        require(view["retry"] is retry, f"{qid}: retry disagrees with the frozen prompt rule")
        calls[qid, "first"] = view["first"]["sha256"]
        if retry:
            calls[qid, "retry"] = view["original"]["sha256"]
    require(len(calls) == 72, "incorrect call roster")
    return calls


def usage_and_reserve(event, reservation, model, where):
    input_price, cache_price, output_price = PRICES[model]
    use = event["usage"]
    input_tokens, output_tokens = use["inputTokens"], use["outputTokens"]
    provider = ORIGINAL_PROVIDERS.get(model)
    if provider:
        require(set(use) == {"inputTokens", "outputTokens", "cachedInputTokens"}, where)
        cached = use["cachedInputTokens"]
        max_input, reserve_micro = (1500, 4150) if provider == "openai" else (2000, 2200)
        max_output = 40
        reserve = reserve_micro * 1000
        require(reservation["reserveMicroUSD"] == reserve_micro, f"{where}: wrong reservation")
        require(provider == "openai" or cached == 0, f"{where}: unsupported Claude cache")
    else:
        require(
            set(use) == {"inputTokens", "outputTokens", "cacheReadTokens", "cacheCreationTokens"}
            and all(type(value) is int for value in use.values())
            and use["cacheReadTokens"] == use["cacheCreationTokens"] == 0,
            f"{where}: unsupported Claude usage",
        )
        cached = 0
        count = reservation["inputCount"]
        require(type(count) is int and 0 < count <= 100_000, f"{where}: invalid input count")
        max_input, max_output = (112 * count + 99) // 100 + 64, 256
        reserve = max_input * input_price + max_output * output_price
        require(
            (reservation["reserveInput"], reservation["maxTokens"], reservation["reserveNanoUSD"])
            == (max_input, max_output, reserve),
            f"{where}: wrong reservation",
        )
        require(event["stopReason"] in ("end_turn", "max_tokens", "refusal"), f"{where}: stop reason")
    require(
        all(type(value) is int for value in (input_tokens, output_tokens, cached))
        and 0 < input_tokens <= max_input and 0 <= output_tokens <= max_output
        and 0 <= cached <= input_tokens,
        f"{where}: token limits",
    )
    input_cost = (input_tokens - cached) * input_price + cached * cache_price
    output_cost = output_tokens * output_price
    cost = input_cost + output_cost
    require(cost <= reserve, f"{where}: reservation exceeded")
    if not provider:
        require(event["costNanoUSD"] == cost, f"{where}: journal cost mismatch")
    return {
        "text": event["text"], "input": input_tokens, "output": output_tokens, "cached": cached,
        "cost": cost, "input_cost": input_cost, "output_cost": output_cost,
        "reserved": reserve, "stop": event.get("stopReason"),
    }


def read_journal(records, models, calls, views_sha, freeze_sha):
    reservations = {model: {} for model in models}
    responses = {model: {} for model in models}
    for number, event in enumerate(records, 1):
        where = f"journal event {number}"
        model = event["model"]
        key = (event["id"], event["stage"])
        require(model in models and key in calls, f"{where}: unexpected call")
        where = f"{model}/{key[0]}/{key[1]} event {number}"
        booked, answered = reservations[model], responses[model]
        require(event["imageSha256"] == calls[key], f"{where}: image hash")
        require(SHA256.fullmatch(event["payloadSha256"]), f"{where}: invalid payload hash")
        provider = ORIGINAL_PROVIDERS.get(model)
        if provider:
            require(
                event["provider"] == provider and event["freezeSha256"] == freeze_sha,
                f"{where}: original provider/freeze mismatch",
            )
        else:
            require(event["freezeViewsSha256"] == views_sha, f"{where}: advanced views mismatch")
        kind = event["event"]
        if kind == "reserved":
            require(key not in booked, f"{where}: duplicate reservation")
            require(key[1] == "first" or (key[0], "first") in answered, f"{where}: early retry")
            booked[key] = event
        else:
            require(kind == "response", f"{where}: unexpected journal event {kind!r}")
            require(key in booked and key not in answered, f"{where}: missing reserve/duplicate response")
            require(event["payloadSha256"] == booked[key]["payloadSha256"], f"{where}: payload hash")
            require(type(event["text"]) is str, f"{where}: expected visible text (blank is valid)")
            if not provider:
                require(event["returnedModel"] == model, f"{where}: advanced returned model mismatch")
            answered[key] = usage_and_reserve(event, booked[key], model, where)
    for model in models:
        require(
            set(reservations[model]) == set(responses[model]) == set(calls),
            f"{model}: incomplete reservation/response roster",
        )
    return responses, reservations


def trace_calls(views, responses):
    trace = []
    for model, records in sorted(responses.items()):
        for (qid, stage), response in sorted(records.items()):
            raw_text = response["text"]
            kind = question_type(views[qid]["question"])
            trace.append({
                "model": model, "id": qid, "stage": stage, "raw_text": raw_text,
                "question_type": kind, **extract(raw_text, kind),
            })
    encoded = "".join(
        json.dumps(row, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"
        for row in trace
    )
    return trace, hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def cost_totals(records, advanced):
    totals = {
        "calls": len(records), "inputTokens": sum(row["input"] for row in records),
        "outputTokens": sum(row["output"] for row in records),
        "costNanoUSD": sum(row["cost"] for row in records),
        "reservedNanoUSD": sum(row["reserved"] for row in records),
    }
    if advanced:
        totals.update(
            attemptedCalls=len(records), plannedReserveNanoUSD=totals["reservedNanoUSD"],
            unresolvedReserveNanoUSD=0, costUpperBoundNanoUSD=totals["costNanoUSD"],
            inputCostNanoUSD=sum(row["input_cost"] for row in records),
            outputCostNanoUSD=sum(row["output_cost"] for row in records),
        )
    else:
        totals["cachedTokens"] = sum(row["cached"] for row in records)
    return totals


def full_score_check(verify, published, questions, views, responses, model):
    # Rebuild the published row schema, including exact response strings and absent retry values.
    normalize = verify["normalize"]
    advanced = model in ADVANCED_CAPS
    rows = []
    for qid, question in questions.items():
        first = responses[qid, "first"]
        retry = responses.get((qid, "retry"))
        final = first if retry is None else retry
        first_norm, final_norm = normalize(first["text"]), normalize(final["text"])
        gold = normalize(question["answer"])
        a, b = first_norm == gold, final_norm == gold
        row = {
            "id": qid, "pageId": question["pageId"], "type": question["type"],
            "layout": question["layout"], "scope": "broad" if views[qid]["retry"] else "local",
            "firstKind": "crop", "gold": question["answer"], "firstText": first["text"],
            "retryText": retry["text"] if retry is not None else None, "finalText": final["text"],
            "retried": retry is not None, "firstCorrect": a, "finalCorrect": b,
            "transition": {
                (True, True): "stableRight", (False, False): "stableWrong",
                (True, False): "regressed", (False, True): "recovered",
            }[a, b],
            "firstUnreadable": first_norm == "unreadable",
            "retryUnreadable": retry is not None and final_norm == "unreadable",
            "printedTotalContainment": verify["containment"](
                question["total"], views[qid]["first"]["region"]
            ),
            "firstCostNanoUSD": first["cost"], "retryCostNanoUSD": retry["cost"] if retry else 0,
        }
        if advanced:
            row.update(firstStopReason=first["stop"], retryStopReason=retry["stop"] if retry else None)
        rows.append(row)
    published_rows = verify["index"](published["rows"], f"{model} scored rows")
    require(set(published_rows) == set(questions), f"{model}: scored roster")
    for row in rows:
        require(published_rows[row["id"]] == row, f"{model}/{row['id']}: published row mismatch")
    require(published["totals"] == verify["totals"](rows), f"{model}: published totals mismatch")
    for section, keys in {
        "byType": ("type",), "byLayout": ("layout",), "byFirstKindAndScope": ("firstKind", "scope"),
    }.items():
        require(
            published[section] == verify["grouped"](rows, *keys),
            f"{model}: published {section} mismatch",
        )
    costs = published["costs"]
    stages = {stage: [r for (_, s), r in responses.items() if s == stage] for stage in STAGES}
    for stage, records in stages.items():
        require(costs[stage] == cost_totals(records, advanced), f"{model}/{stage}: published cost")
    if advanced:
        total = cost_totals(list(responses.values()), True)
        require(costs["total"] == total, f"{model}: published total cost")
        cap = ADVANCED_CAPS[model]
        require(
            total["reservedNanoUSD"] <= cap and costs["capNanoUSD"] == cap
            and costs["inputNanoUSDPerToken"] == PRICES[model][0]
            and costs["outputNanoUSDPerToken"] == PRICES[model][2],
            f"{model}: published advanced prices/cap",
        )
        require(
            published["schema"] == 1
            and published["window"] == {
                "expected": {"first": 48, "retry": 24}, "observed": {"first": 48, "retry": 24},
                "scoredQuestions": 48, "ratesReported": True, "terminal": None,
            },
            f"{model}: published advanced observation window",
        )
        verify_blank = re.compile(f"[{verify['JS_SPACE']}]*")
        for stage in STAGES:
            counts = Counter(
                responses=0, correct=0, unreadable=0, blank=0, truncated=0,
                truncatedCorrect=0, refusal=0,
            )
            for (qid, actual_stage), response in responses.items():
                if actual_stage != stage:
                    continue
                norm = normalize(response["text"])
                right = norm == normalize(questions[qid]["answer"])
                truncated = response["stop"] == "max_tokens"
                counts.update({
                    "responses": 1, "correct": right, "unreadable": norm == "unreadable",
                    "blank": verify_blank.fullmatch(response["text"]) is not None,
                    "truncated": truncated, "truncatedCorrect": truncated and right,
                    "refusal": response["stop"] == "refusal",
                })
            require(published["stageOutcomes"][stage] == counts, f"{model}/{stage}: published stages")
    else:
        first, retry = (costs[stage]["costNanoUSD"] for stage in STAGES)
        require(
            costs["totalCostNanoUSD"] == first + retry
            and costs["incrementalCostNanoUSD"] == retry
            and costs["incrementalToFirstRatio"] == retry / first
            and costs["totalReservedNanoUSD"] == sum(r["reserved"] for r in responses.values())
            and published["provider"] == ORIGINAL_PROVIDERS[model]
            and published["evidence"] == "evaluable" and published["broadCropOpportunities"] == 24,
            f"{model}: published original totals",
        )


def reconcile_inputs(root):
    pins, files = load_inputs(root)
    verify = runpy.run_path(str(RESEARCH / "tools" / "b7-verify.py"))
    try:
        return reconcile_verified(root, pins, files, verify)
    except verify["Invalid"] as error:
        raise Invalid(str(error)) from error


def reconcile_verified(root, pins, files, verify):
    def json_file(name):
        return verify["parse"](files[name].decode("utf-8"), name)

    def jsonl_file(name):
        return verify["jsonl"](files[name].replace(b"\r\n", b"\n"), name)

    base = root / ORIGINAL
    base_names = {"manifest": "manifest.json", "gold": "ledger-gold.json", "views": "views.jsonl"}
    base_hashes = {key: hash_lf(files[f"results/{ORIGINAL}/{name}"]) for key, name in base_names.items()}
    # The freeze and count files have transitive pins in the four directly pinned score files.
    freeze_sha = "c24ce18119201e07427e85016dd028f569fea425a5965f9366c418e5eeb49eb9"
    freeze = verify["parse"](read_pinned(base / "freeze.json", freeze_sha).decode("utf-8"), "freeze")
    require(
        freeze["manifestSha256"] == base_hashes["manifest"]
        and freeze["ledgerSha256"] == base_hashes["gold"]
        and freeze["viewsSha256"] == base_hashes["views"]
        and (freeze["plannedCalls"], freeze["perModelCalls"], freeze["broadRequeries"]) == (144, 72, 24),
        "original freeze metadata mismatch",
    )
    views_file = f"results/{ORIGINAL}/views.jsonl"
    view_records = jsonl_file(views_file)
    views = verify["index"](view_records, "views")
    calls = roster(views)
    original_journal = f"results/{ORIGINAL}/journal.jsonl"
    responses, reservations = read_journal(
        jsonl_file(original_journal), ORIGINAL_PROVIDERS, calls, base_hashes["views"], freeze_sha
    )
    journal_paths = {model: original_journal for model in ORIGINAL_PROVIDERS}
    for model in ADVANCED_CAPS:
        journal = f"results/{ADVANCED}/{model}-journal.jsonl"
        journal_paths[model] = journal
        extra_responses, extra_reservations = read_journal(
            jsonl_file(journal), (model,), calls, base_hashes["views"], freeze_sha
        )
        responses.update(extra_responses)
        reservations.update(extra_reservations)

    trace, trace_sha = trace_calls(views, responses)
    # Access answer keys and official outcomes only after the gold-blind trace is hashed.
    questions = verify["load_dataset"](
        json_file(f"results/{ORIGINAL}/manifest.json"), json_file(f"results/{ORIGINAL}/ledger-gold.json"),
        base,
    )
    views = verify["load_views"](view_records, questions)
    verified_crops = 0
    for qid, view in views.items():
        # The public parent retains source PNGs and frozen crop digests. Check crop bytes if supplied.
        crop = (base / view["first"]["file"]).resolve()
        require(base.resolve() in crop.parents, f"{qid}: crop path outside the corpus")
        if crop.exists():
            require(
                hashlib.sha256(crop.read_bytes()).hexdigest() == view["first"]["sha256"],
                f"{qid}: prepared crop bytes differ",
            )
            verified_crops += 1

    for model in PRICES:
        provider = ORIGINAL_PROVIDERS.get(model)
        directory, filename = (ORIGINAL, provider) if provider else (ADVANCED, model)
        published = json_file(f"results/{directory}/{filename}-scored.json")
        require(
            published["model"] == model and published["status"] == "complete", f"{model}: score identity"
        )
        expected = dict(base_hashes, journal=hash_lf(files[journal_paths[model]]))
        if provider:
            require(published["inputSha256"] == expected, f"{model}: score source digests")
        else:
            pinned = published["inputSha256LF"]
            counts = verify["parse"](
                read_pinned(root / ADVANCED / f"{model}-counts.json", pinned["counts"]).decode("utf-8"),
                f"{model} counts",
            )
            require(pinned == dict(expected, freeze=freeze_sha, counts=pinned["counts"]), f"{model}: digests")
            require(counts["model"] == model, f"{model}: counts identity")
            count_keys = [(item["id"], item["stage"]) for item in counts["counts"]]
            require(count_keys == list(calls), f"{model}: duplicate, missing or reordered preflight calls")
            for key, item in zip(count_keys, counts["counts"]):
                require(
                    item["imageSha256"] == calls[key]
                    and item["inputTokens"] == reservations[model][key]["inputCount"],
                    f"{model}/{key}: preflight/WAL mismatch",
                )
        full_score_check(verify, published, questions, views, responses[model], model)

    rows = []
    for item in trace:
        model, qid, stage = (item[field] for field in ("model", "id", "stage"))
        question = questions[qid]
        require(question["type"] == item["question_type"], f"{qid}: gold question type mismatch")
        gold = question["answer"]
        norm = item["candidate_norm"]
        format_class = item["format_class"]
        correct = bool(norm) and item["reason"] != "wrong_domain" and norm == gold
        if correct:
            category = "correct_value_only" if format_class == "atomic" else "correct_value_extra"
        else:
            category = "incorrect_value" if norm else format_class
        response = responses[model][qid, stage]
        rows.append({
            **{k: v for k, v in item.items() if k != "candidate_norm"},
            "page_id": question["pageId"], "gold": gold, "candidate": norm,
            "category": category, "strict_correct": verify["normalize"](item["raw_text"])
            == verify["normalize"](gold), "value_correct": correct,
            "cost_nanousd": response["cost"], "is_final": (stage == "retry" or not views[qid]["retry"]),
            "input_tokens": response["input"], "output_tokens": response["output"],
            "cached_tokens": response["cached"],
        })
    return pins, rows, trace_sha, verified_crops, verify["normalize"]


def summarize(pins, rows, trace_sha, verified_crops, normalize):
    stage_matrices, model_type_effects = [], []
    reconciled_models = {}
    for model in PRICES:
        calls = [row for row in rows if row["model"] == model]
        first = [r for r in calls if r["stage"] == "first"]
        retry = [r for r in calls if r["stage"] == "retry"]
        final = [r for r in calls if r["is_final"]]
        require((len(first), len(retry), len(final)) == (48, 24, 48), f"{model}: stage counts")
        for stage, records in (("first", first), ("retry", retry), ("final", final)):
            matrix = Counter(row["category"] for row in records)
            stage_matrices.append({
                "model": model, "stage": stage, "n": len(records),
                **{category: matrix[category] for category in CATEGORIES},
                "strict_correct": sum(r["strict_correct"] for r in records),
                "value_correct": sum(r["value_correct"] for r in records),
            })
        finals = {r["id"]: r for r in final}
        effects = []
        for kind in TYPES:
            first_rows = [r for r in first if r["question_type"] == kind]
            retry_rows = [r for r in retry if r["question_type"] == kind]
            pairs = [(row, finals[row["id"]]) for row in first_rows]
            n, n_retry = len(first_rows), len(retry_rows)
            require(n == QUESTIONS[kind] and n_retry == (0 if kind == "lookup" else n), f"{model}/{kind}")
            effect = {"model": model, "question_type": kind, "n": n, "n_retry": n_retry}
            for name in ("strict", "value"):
                outcomes = [(before[f"{name}_correct"], after[f"{name}_correct"]) for before, after in pairs]
                effect.update({
                    f"{name}_first": sum(a for a, _ in outcomes),
                    f"{name}_final": sum(b for _, b in outcomes),
                    f"{name}_recovered": sum(not a and b for a, b in outcomes),
                    f"{name}_regressed": sum(a and not b for a, b in outcomes),
                })
            first_cost = sum(row["cost_nanousd"] for row in first_rows)
            retry_cost = sum(row["cost_nanousd"] for row in retry_rows)
            effect.update(first_cost_nanousd=first_cost, retry_cost_nanousd=retry_cost,
                          total_cost_nanousd=first_cost + retry_cost)
            effects.append(effect)
        model_type_effects.extend(effects)
        require(
            sum(effect["total_cost_nanousd"] for effect in effects) == sum(r["cost_nanousd"] for r in calls),
            f"{model}: typed cost does not reconcile",
        )
        reconciled_models[model] = {
            "calls": len(calls), "reservations": len(calls), "published_rows": len(first), "final_rows": len(final),
            "first_cost_nanousd": sum(r["cost_nanousd"] for r in first),
            "retry_cost_nanousd": sum(r["cost_nanousd"] for r in retry),
            "total_cost_nanousd": sum(r["cost_nanousd"] for r in calls),
            "input_tokens": sum(r["input_tokens"] for r in calls),
            "output_tokens": sum(r["output_tokens"] for r in calls),
            "cached_tokens": sum(r["cached_tokens"] for r in calls),
            "blank_responses": sum(r["reason"] == "blank" for r in calls),
        }

    discordances = [r for r in rows if r["strict_correct"] and not r["value_correct"]]
    indeterminate = [r for r in rows if r["category"] == "indeterminate"]
    changed = [
        r for r in rows
        if r["strict_correct"] != r["value_correct"]
        or (r["category"] == "unreadable") != (normalize(r["raw_text"]) == "unreadable")
    ]
    return {
        "schema": 1, "input_pins": pins, "trace_sha256": trace_sha,
        "rubric": {
            "commit": "46b61d8", "sha256_lf": RUBRIC_SHA256,
            "manifest_sha256_lf": pins["rubricSha256LF"],
            "manifest_matches_committed_rubric": pins["rubricSha256LF"] == RUBRIC_SHA256,
        },
        "trace_encoding": "JSONL, ASCII escapes, sorted object keys, model/id/stage order, LF, compact separators",
        "trace_fields": ["model", "id", "stage", "raw_text", "question_type", "format_class",
                         "candidate_raw", "candidate_norm", "reason"],
        "stage_matrices": stage_matrices, "model_type_effects": model_type_effects,
        "reconciliation": {
            "models": reconciled_models, "actual_calls": len(rows), "reservations": len(rows),
            "final_rows": sum(r["is_final"] for r in rows), "published_rows": 192,
            "questions_per_model": 48,
            "source_pngs_verified": len({row["page_id"] for row in rows}),
            "crop_digests_reconciled": len({row["id"] for row in rows if row["stage"] == "first"}),
            "crop_files_verified": verified_crops,
            "total_cost_nanousd": sum(r["cost_nanousd"] for r in rows),
            "current_inference_cost_nanousd": 0,
        },
        "strict_correct_diagnostic_incorrect": {"n": len(discordances), "records": discordances},
        "changed_classifications": {"n": len(changed), "records": changed},
        "indeterminate": {
            "n": len(indeterminate),
            "ids": [{key: row[key] for key in ("model", "id", "stage")} for row in indeterminate],
            "records": indeterminate,
        },
    }


def write_csv(path, fields, rows, quote=csv.QUOTE_MINIMAL):
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n", quoting=quote)
        writer.writeheader()
        writer.writerows(
            {key: str(value).lower() if type(value) is bool else value for key, value in row.items()}
            for row in rows
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="fresh output directory")
    args = parser.parse_args()
    try:
        require(not args.out.exists() and not args.out.is_symlink(), "--out must be a fresh directory")
        pins, rows, trace_sha, verified_crops, normalize = reconcile_inputs(args.results_root)
        summary = summarize(pins, rows, trace_sha, verified_crops, normalize)
        args.out.mkdir()
        write_csv(args.out / "observations.csv", OBSERVATION_FIELDS, rows, csv.QUOTE_ALL)
        write_csv(args.out / "model-stage-errors.csv", MATRIX_FIELDS, summary["stage_matrices"])
        write_csv(args.out / "model-type-effect-cost.csv", EFFECT_FIELDS, summary["model_type_effects"])
        with (args.out / "summary.json").open("x", encoding="utf-8", newline="\n") as output:
            json.dump(summary, output, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            output.write("\n")
    except (Invalid, OSError, ValueError, KeyError, TypeError) as error:
        print(f"FAIL {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {len(rows)} observations and {len(summary['stage_matrices'])} stage rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
