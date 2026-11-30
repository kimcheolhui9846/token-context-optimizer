"""Freeze two byte-verified offline MCP view sets before the first paid request."""

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

from PIL import Image

RESEARCH = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def need(ok, message):
    if not ok:
        raise ValueError(message)


def json_file(path):
    return json.loads(path.read_bytes())


def make(first, second, corpus, out):
    manifest_path = corpus / "manifest.json"
    manifest = json_file(manifest_path)
    items = {q["id"]: (p, q) for p in manifest["pages"] for q in p["questions"]}
    need(len(items) == 48 and len(manifest["pages"]) == 24, "invalid frozen assignment")
    raws = (first / "views.jsonl").read_bytes()
    receipts = (first / "receipt.json").read_bytes()
    need(raws == (second / "views.jsonl").read_bytes(), "different selection results")
    need(
        receipts == (second / "receipt.json").read_bytes(),
        "different selection receipts",
    )
    receipt = json.loads(receipts)
    need(
        receipt["manifestSha256"] == digest(manifest_path.read_bytes()),
        "receipt manifest differs",
    )
    rows = [json.loads(line) for line in raws.splitlines()]
    need(
        len(rows) == len(items) and {r["id"] for r in rows} == set(items),
        "missing or duplicated items",
    )
    stages = []
    for row in rows:
        p, q = items[row["id"]]
        need(
            (p["id"], p["sha256"], q["text"])
            == (row["pageId"], row["sourceSha256"], row["question"]),
            "source join differs",
        )
        for stage in ("first", "original"):
            view = row[stage]
            for folder in (first, second):
                path = (folder / view["file"]).resolve()
                need(folder.resolve() in path.parents, "view file escaped capture")
                need(
                    digest(path.read_bytes()) == view["sha256"],
                    "returned image digest differs",
                )
                with Image.open(path) as img:
                    img.load()
                    need(
                        img.size == (view["width"], view["height"]),
                        "decoded dimensions differ",
                    )
                    need(
                        img.format == ("JPEG" if view["kind"] == "crop" else "PNG"),
                        "unexpected format",
                    )
            region = view["region"]
            need(
                (view["width"], view["height"]) == (region["width"], region["height"]),
                "crop geometry differs",
            )
            if stage == "original":
                need(
                    view["kind"] == "original" and view["sha256"] == p["sha256"],
                    "original reference changed",
                )
        broad = q["text"] in {
            "What is the total number of units?",
            "Which site has the maximum units?",
        }
        need(
            row["retry"] == (broad and row["first"]["kind"] == "crop"),
            "retry policy differs",
        )
        stages.append(row["first"])
        if row["retry"]:
            stages.append(row["original"])
    num = len(stages)
    need(num <= 72, "request count exceeds approval")
    est_gpt = 0
    est_haiku = 0
    for view in stages:
        w, h = view["width"], view["height"]
        factor = min(1, 768 / min(w, h))
        tiles = math.ceil(math.floor(w * factor) / 512) * math.ceil(
            math.floor(h * factor) / 512
        )
        est_gpt += (85 + 170 * tiles + 256) * 2500 + 40 * 10000
        est_haiku += (math.ceil(w / 28) * math.ceil(h / 28) + 256) * 1000 + 40 * 5000
    pins = {}
    for file in [
        "tools/b7-hosted.mjs",
        "tools/b7-view-prepare.mjs",
        "tools/b7-verify.py",
        "src/selector.mjs",
    ]:
        pins[file] = digest((RESEARCH / file).read_bytes().replace(b"\r\n", b"\n"))
    freeze = {
        "corpusCommit": subprocess.check_output(
            [
                "git",
                "log",
                "-1",
                "--format=%H",
                "--",
                "research/results/b7-original-requery/manifest.json",
            ],
            cwd=RESEARCH.parent,
        )
        .decode()
        .strip(),
        "productCommit": "976c403d30650b1aee1e16aa9db297d2ccfdc9ea",
        "manifestSha256": receipt["manifestSha256"],
        "ledgerSha256": digest(
            (corpus / "ledger-gold.json").read_bytes().replace(b"\r\n", b"\n")
        ),
        "viewsSha256": digest(raws.replace(b"\r\n", b"\n")),
        "hostedSha256": pins["tools/b7-hosted.mjs"],
        "sourceSha256LF": pins,
        "plannedCalls": 2 * num,
        "perModelCalls": num,
        "broadRequeries": num - 48,
        "capMicroUSD": 500000,
        "lifetimeReservationMicroUSD": num * (4150 + 2200),
        "estimateNanoUSD": {"openai": est_gpt, "anthropic": est_haiku},
        "scope": "24 generated English documents; 48 first answers and conditional original requery per model",
    }
    for file, data in [
        ("views.jsonl", raws),
        ("receipt.json", receipts),
        ("freeze.json", (json.dumps(freeze, indent=2) + "\n").encode()),
    ]:
        with (out / file).open("xb") as f:
            f.write(data)
    print(
        "calls/model",
        num,
        "reservation USD",
        freeze["lifetimeReservationMicroUSD"] / 1e6,
        "estimated USD",
        (est_gpt + est_haiku) / 1e9,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("first", "second", "corpus", "out"):
        ap.add_argument(name, type=Path)
    args = ap.parse_args()
    make(args.first, args.second, args.corpus, args.out)
