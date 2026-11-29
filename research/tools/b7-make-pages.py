"""Make the frozen B7 public inputs and separate scoring ledger; never runs OCR."""

import argparse
import hashlib
import itertools
import json
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, __version__ as pil_version

RESEARCH = Path(__file__).resolve().parents[1]
PRODUCT = "976c403d30650b1aee1e16aa9db297d2ccfdc9ea"
LANG_SHA = "5dc5d8d640a212c9d6184921ba103b186f50e0fed9ee716c53e6b312b400d747"
SEED = 2026112907
SITES = ["CEDAR", "MAPLE", "BIRCH", "ASPEN", "ELM", "PINE"]
WIDTH, HEIGHT = 960, 880


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, obj):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def draw_page(path, face, page_id, layout, rows, printed):
    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(image)
    navy, muted = "#152c3c", "#51616a"
    left, right = (96, 537) if layout == "dispatch" else (154, 616)

    def text(x, y, value, size=30, color=navy):
        font = ImageFont.truetype(str(face), size)
        return draw.text((x, y), value, font=font, fill=color, anchor="lt")

    title = (
        "Daily dispatch register" if layout == "dispatch" else "Storage activity sheet"
    )
    text(left, 68, title, 44)
    text(left, 132, f"Field operations     Record {page_id[1:]}", 20, muted)
    draw.line((left, 190, 852, 190), fill="#637482", width=2)
    text(left, 222, "SITE", 25)
    text(right, 222, "UNITS", 25)
    for index, row in enumerate(rows):
        y = 302 + index * 63
        if layout == "storage" and index % 2 == 0:
            draw.rectangle((left - 15, y - 14, 850, y + 41), fill="#edf2f4")
        text(left, y, row["site"])
        text(right, y, str(row["units"]))
    annotation = None
    if printed:
        total = sum(row["units"] for row in rows)
        draw.line((left, 698, 852, 698), fill="#637482", width=2)
        text(left, 731, "TOTAL UNITS")
        text(right, 731, str(total))
        boxes = [
            draw.textbbox(
                (x, 731), label, anchor="lt", font=ImageFont.truetype(str(face), 30)
            )
            for x, label in [(left, "TOTAL UNITS"), (right, str(total))]
        ]
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        annotation = {"value": total, "rect": [x0, y0, x1 - x0, y1 - y0]}
    image.save(path, format="PNG", compress_level=9)
    return annotation


def generate(out, font):
    out.mkdir(parents=True, exist_ok=False)
    (out / "images").mkdir()
    rng = random.Random(SEED)
    cells = list(
        itertools.product(
            ("dispatch", "storage"), (True, False), ("sum", "max"), range(3)
        )
    )
    rng.shuffle(cells)
    pages, ledger = [], []
    for i, (layout, printed, broad_type, _) in enumerate(cells):
        page_id = f"p{i + 1:02}"
        sites = rng.sample(SITES, len(SITES))
        values = rng.sample(range(21, 320), len(SITES))
        max_index = values.index(max(values))
        target_index = i % len(sites)
        values[max_index], values[target_index] = (
            values[target_index],
            values[max_index],
        )
        rows = [dict(site=site, units=n) for site, n in zip(sites, values)]
        file = f"images/{page_id}.png"
        total = draw_page(out / file, font, page_id, layout, rows, printed)
        target = (5 * i + 2) % len(sites)
        qspec = [(broad_type, None), ("lookup", sites[target])]
        rng.shuffle(qspec)
        prompts, answers = [], []
        for j, (kind, name) in enumerate(qspec):
            qid = f"q{2 * i + j + 1:03}"
            if kind == "sum":
                prompt, answer = "What is the total number of units?", str(sum(values))
            elif kind == "max":
                prompt, answer = (
                    "Which site has the maximum units?",
                    sites[target_index],
                )
            else:
                prompt, answer = (
                    f"How many units are listed for {name}?",
                    str(values[target]),
                )
            prompts.append({"id": qid, "text": prompt})
            answers.append({"id": qid, "type": kind, "target": name, "answer": answer})
        pages.append(
            {
                "id": page_id,
                "file": file,
                "sha256": sha((out / file).read_bytes()),
                "width": WIDTH,
                "height": HEIGHT,
                "questions": prompts,
            }
        )
        ledger.append(
            {
                "id": page_id,
                "layout": layout,
                "rows": rows,
                "printedTotal": total,
                "questions": answers,
            }
        )
    bundle = subprocess.check_output(
        ["git", "show", PRODUCT + ":bin/token-context-optimizer.mjs"], cwd=RESEARCH
    )
    pins = {"bundleSha256": sha(bundle), "langSha256": LANG_SHA}
    pins["selectorSha256"] = sha(
        (RESEARCH / "src/selector.mjs").read_bytes().replace(b"\r\n", b"\n")
    )
    save(out / "manifest.json", {"schema": 1, "pins": pins, "pages": pages})
    save(
        out / "ledger-gold.json",
        {
            "seed": SEED,
            "pillow": pil_version,
            "fontSha256": sha(font.read_bytes()),
            "pages": ledger,
        },
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--font",
        type=Path,
        required=True,
        help="Path to the original Arial TrueType font",
    )
    args = ap.parse_args()
    generate(args.out, args.font)
