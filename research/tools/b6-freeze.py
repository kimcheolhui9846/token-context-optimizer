"""Freeze the B6 diagnostic before replay: --assets original exp2-heldout archive, --out plan."""

import argparse
import hashlib
import json
import re
import runpy
import subprocess
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
RESEARCH = TOOLS.parent
DATA = RESEARCH / "results/exp2-heldout"
PIN = "976c403d30650b1aee1e16aa9db297d2ccfdc9ea"
REPORT_PIN = "8867a806f005ffcde8137fc0b454ef5d8ded251b"
annotate = runpy.run_path(str(TOOLS / "b6-components.py"))["annotate"]
MODELS = ("gpt4o", "haiku")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def key(r):
    return r["family"], r["question"], r["condition"]


def unique(rows, by):
    result = {}
    for row in rows:
        k = by(row)
        require(k not in result, "Duplicate key " + str(k))
        result[k] = row
    return result


def gitblob(pin, path):
    return subprocess.check_output(["git", "show", pin + ":" + path], cwd=RESEARCH)


def freeze(assets):
    manifest = {}

    def source(name, is_lines=False):
        raw = (DATA / name).read_bytes()
        rel = "research/results/exp2-heldout/" + name
        canonical = gitblob(PIN, rel)
        require(canonical == gitblob(REPORT_PIN, rel), "Pinned sources disagree")
        require(
            raw.replace(b"\r\n", b"\n") == canonical.replace(b"\r\n", b"\n"),
            "Source drift",
        )
        manifest[name] = sha(canonical)
        return (
            [json.loads(l) for l in raw.splitlines()] if is_lines else json.loads(raw)
        )

    families = unique(
        source("families-exp2-heldout.json")["families"], lambda r: r["id"]
    )
    for f in families.values():
        require(
            all(isinstance(f.get(v), str) and f[v] for v in ["domain", "layout"]),
            "Missing domain/layout",
        )
    slots = unique(
        source("slots-exp2-heldout.json")["slots"], lambda r: (key(r), r["arm"])
    )
    ks = sorted(k for k, arm in slots if arm == "A")
    require(len(ks) == 144 and len(families) == 36, "Unexpected experimental units")
    for k in ks:
        for arm in ["A", "D"]:
            item = slots[k, arm]
            path = (assets / item["file"]).resolve()
            require(
                assets.resolve() in path.parents
                and sha(path.read_bytes()) == item["sha256"],
                "Assigned bitmap differs",
            )
    scores = {}
    for model in MODELS:
        gr = unique(source(model + "/graded.jsonl", True), lambda r: (key(r), r["arm"]))
        raw = unique(
            source(model + "/responses.jsonl", True), lambda r: (key(r), r["arm"])
        )
        scores[model] = {}
        for k in ks:
            for arm in ["A", "D"]:
                g, r, s = gr[k, arm], raw[k, arm], slots[k, arm]
                require(
                    type(g["contentCorrect"]) is bool
                    and type(g["requeried"]) is bool
                    and r["status"] == "ok",
                    "Bad outcome",
                )
                require(
                    all(r[v] == s[v] for v in ["width", "height", "bytes", "mime"]),
                    "Logged input differs",
                )
            sel = slots[k, "D"]["selection"]
            require(
                raw[k, "D"]["selection"]
                == {v: sel[v] for v in ["matched", "evidenceCovered"]},
                "Selection drift",
            )
            scores[model][k] = {
                "aCorrect": gr[k, "A"]["contentCorrect"],
                "dCorrect": gr[k, "D"]["contentCorrect"],
                "requeried": gr[k, "D"]["requeried"],
            }
    fail = {
        m: {
            k
            for k, r in scores[m].items()
            if r["aCorrect"] and not r["dCorrect"] and not r["requeried"]
        }
        for m in MODELS
    }
    cases = sorted(fail["gpt4o"] | fail["haiku"])
    require(
        [len(fail[m]) for m in MODELS] == [14, 11]
        and len(cases) == 18
        and len({k[0] for k in cases}) == 11,
        "Failure set changed",
    )
    pool = {
        k
        for k in ks
        if all(
            scores[m][k]["aCorrect"]
            and scores[m][k]["dCorrect"]
            and not scores[m][k]["requeried"]
            for m in MODELS
        )
    } - set(cases)
    require(len(pool) >= 18, "Insufficient unique controls")
    template = lambda k: re.sub(r"-[0-9]+(?:-v2)?$", "", k[0])
    template_names = {}
    for family in families:
        require(re.search(r"-[0-9]+(?:-v2)?$", family), "Unexpected template suffix")
        template_names[family] = template((family,))
    pairs = []
    for k in cases:

        def order(t, k=k):
            return (
                k[2] != t[2],
                families[k[0]]["domain"] != families[t[0]]["domain"],
                families[k[0]]["layout"] != families[t[0]]["layout"],
                template(k) != template(t),
                t,
            )

        control = min(pool, key=order)
        pool.remove(control)
        pairs.append((k, control))
    js = 'import {FAMILIES} from "./src/families-exp2-heldout.mjs"; console.log(JSON.stringify(Object.fromEntries(FAMILIES.map(f=>[f.id,f.build(f.seed)]))));'
    drawings = json.loads(
        subprocess.check_output(["node", "--input-type=module", "-e", js], cwd=RESEARCH)
    )
    rows = []
    for i, pair in enumerate(pairs, 1):
        for role, k in zip(["F", "C"], pair):
            f = families[k[0]]
            a = slots[k, "A"]
            d = slots[k, "D"]
            q = f["questions"][0]
            require(
                q == drawings[k[0]]["questions"][0] and q["id"] == k[1],
                "Question/source drawing mismatch",
            )
            scale = a["width"] / f["clean"]["width"]
            require(
                a["width"] * f["clean"]["height"] == a["height"] * f["clean"]["width"],
                "Non-uniform transform",
            )
            comp = annotate(drawings[k[0]]["svg"], q)
            for box in comp:
                box["rect"] = [n * scale for n in box["rect"]]
            region = d["selection"].get("band")
            require(
                (region is not None) == d["selection"]["matched"], "Window mismatch"
            )
            rows.append(
                {
                    "id": f"{role}{i:02}",
                    "pairedWith": f"{'C' if role == 'F' else 'F'}{i:02}",
                    "family": k[0],
                    "question": k[1],
                    "condition": k[2],
                    "domain": f["domain"],
                    "layout": f["layout"],
                    "prompt": q["text"],
                    "answers": q["answers"],
                    "sourceFile": a["file"],
                    "sourceSha256": a["sha256"],
                    "sourceWidth": a["width"],
                    "sourceHeight": a["height"],
                    "region": region,
                    "evidence": [n * scale for n in q["evidence"]],
                    "components": comp,
                    "historicalCovered": d["selection"]["evidenceCovered"],
                    "historicalDHash": d["sha256"],
                    "modelScores": {m: scores[m][k] for m in MODELS},
                }
            )
    return {
        "productCommit": PIN,
        "paperDataCommit": REPORT_PIN,
        "bundleSha256": sha(gitblob(PIN, "bin/token-context-optimizer.mjs")),
        "sourceManifest": manifest,
        "templateByFamily": template_names,
        "rows": rows,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--assets", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    plan = freeze(args.assets)
    with args.out.open("x", encoding="utf8", newline="\n") as out:
        json.dump(plan, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print("Frozen", len(plan["rows"]), "items; SHA256", sha(args.out.read_bytes()))
