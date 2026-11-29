"""Verify the two complete local replays and classify returned source-space coverage."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from PIL import Image


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def classify(box, window):
    x, y, width, height = box
    left, top, right, bottom = window
    if x >= left and y >= top and x + width <= right and y + height <= bottom:
        return "full"
    if x + width <= left or y + height <= top or right <= x or bottom <= y:
        return "none"
    return "partial"


def read_replay(folder, rows, plan_hash, bundle_hash):
    receipt = read_json(folder / "receipt.json")
    require(
        receipt["freezeSha256"] == plan_hash and receipt["bundleSha256"] == bundle_hash,
        "Receipt does not bind the frozen inputs",
    )
    records = [
        json.loads(line) for line in (folder / "views.jsonl").read_bytes().splitlines()
    ]
    require([r["id"] for r in rows] == [r["id"] for r in records], "Replay IDs differ")
    statuses = Counter()
    for row, record in zip(rows, records):
        views = record["views"]
        require(set(views) == {"original", "overview", "region"}, "Incomplete views")
        full = {
            "left": 0,
            "top": 0,
            "width": row["sourceWidth"],
            "height": row["sourceHeight"],
        }
        for name, view in views.items():
            label = f"{row['id']}/{name}"
            status = view["status"]
            require(status in {"ok", "error"}, f"{label}: invalid status")
            statuses[status] += 1
            if status == "error":
                continue
            requested = (row["region"] or full) if name == "region" else full
            require(view["region"] == requested, f"{label}: echoed window differs")
            file = (folder / view["file"]).resolve()
            require(folder.resolve() in file.parents, f"{label}: unsafe output path")
            require(
                digest(file.read_bytes()) == view["sha256"],
                f"{label}: view digest differs",
            )
            require(
                view["sourceSha256"] == row["sourceSha256"],
                f"{label}: source digest differs",
            )
            with Image.open(file) as im:
                im.load()
                require(
                    list(im.size) == [view["width"], view["height"]],
                    f"{label}: decoded size differs",
                )
                if name == "overview" or requested != full:
                    require(
                        im.format == "JPEG" and view["kind"] == "jpeg",
                        f"{label}: expected JPEG",
                    )
                else:
                    require(
                        view["kind"] == "original"
                        and view["sha256"] == row["sourceSha256"],
                        f"{label}: expected original reference",
                    )
            if name == "overview":
                require(
                    max(view["width"], view["height"]) <= 512, "Overview exceeds limit"
                )
            else:
                require(
                    (view["width"], view["height"])
                    == (requested["width"], requested["height"]),
                    f"{label}: region dimensions differ",
                )
    require(
        receipt["rows"] == len(rows)
        and receipt["okViews"] == statuses["ok"]
        and receipt["errorViews"] == statuses["error"],
        "Receipt count mismatch",
    )
    return records, receipt


def score(row, record):
    view = record["views"]["region"]
    full = {
        "left": 0,
        "top": 0,
        "width": row["sourceWidth"],
        "height": row["sourceHeight"],
    }
    r = row["region"] or full
    window = (r["left"], r["top"], r["left"] + r["width"], r["top"] + r["height"])

    def coverage(box):
        return classify(box, window) if view["status"] == "ok" else None

    gold = coverage(row["evidence"])
    if gold is not None:
        require(
            (gold == "full") == row["historicalCovered"],
            f"{row['id']}: historical coverage differs",
        )
    return {
        "id": row["id"],
        "goldRegion": gold,
        "regionStatus": view["status"],
        "componentRegion": {c["role"]: coverage(c["rect"]) for c in row["components"]},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "first", "second", "out"):
        ap.add_argument(key, type=Path)
    args = ap.parse_args()
    plan = read_json(args.plan)
    rows = plan["rows"]
    require(
        len(rows) == len({r["id"] for r in rows}) == 36,
        "Expected 36 distinct observations",
    )
    pin = digest(args.plan.read_bytes())
    a, ra = read_replay(args.first, rows, pin, plan["bundleSha256"])
    b, rb = read_replay(args.second, rows, pin, plan["bundleSha256"])
    require(a == b and ra == rb, "Independent product runs differ")
    values = [score(r, record) for r, record in zip(rows, a)]
    with args.out.open("x", encoding="utf8", newline="\n") as f:
        json.dump(values, f, indent=2)
        f.write("\n")
    for group in ("F", "C"):
        subset = [s for s in values if s["id"].startswith(group)]
        print(
            group,
            "gold",
            dict(Counter(s["goldRegion"] for s in subset)),
            "all components contained",
            sum(
                all(v == "full" for v in s["componentRegion"].values()) for s in subset
            ),
        )


if __name__ == "__main__":
    main()
