"""Freeze a perfect-reading control for each intended printed line before B7 selection."""
import argparse
import hashlib
import importlib.util
import json
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

spec = importlib.util.spec_from_file_location("number_score", Path(__file__).with_name("b7-number-score.py"))
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)
lookup = score.lookup


def read_run(image, x, y, text, font):
    """Compare every ink pixel to the complete expected text, then split at interword spaces."""
    tokens = list(re.finditer(r"\S+", text))
    width = math.ceil(font.getlength(text)) + 5
    height = font.size + 10
    lookup.require(x + width <= image.width and y + height <= image.height, "printed line clipped")
    actual = image.crop((x - 2, y - 2, x + width, y + height)).convert("L")
    # Reproduce the navy glyphs before grayscale conversion, including antialiasing.
    rgb = Image.new("RGB", actual.size, image.getpixel((x - 2, y - 2)))
    ImageDraw.Draw(rgb).text((2, 2), text, font=font, fill="#152c3c", anchor="lt")
    mask = lambda im: im.convert("L").point(lambda pix: 255 if pix < 128 else 0)
    expected = mask(rgb)
    lookup.require(mask(actual).tobytes() == expected.tobytes(), f"printed ink differs at {x},{y}")
    cuts = [0]
    for prev, nxt in zip(tokens, tokens[1:]):
        gap_center = (font.getlength(text[:prev.end()]) + font.getlength(text[:nxt.start()])) / 2
        cuts.append(round(2 + gap_center))
    cuts.append(actual.width)
    out = []
    for i, tok in enumerate(tokens):
        glyph = expected.crop((cuts[i], 0, cuts[i + 1], actual.height)).getbbox()
        lookup.require(glyph is not None, "empty rendered word")
        l, t, r, b = glyph
        out.append({"text": tok.group(), "box": [x - 2 + cuts[i] + l, y - 2 + t, r - l, b - t]})
    return out


def ideal(corpus, font_file):
    ledger = json.loads((corpus / "ledger-gold.json").read_bytes())
    lookup.require(hashlib.sha256(font_file.read_bytes()).hexdigest() == ledger["fontSha256"], "font mismatch")
    fonts = {size: ImageFont.truetype(str(font_file), size) for size in (15, 20, 30)}
    result = []
    for g in ledger["pages"]:
        src = corpus / "images" / (g["id"] + ".png")
        lookup.require(hashlib.sha256(src.read_bytes()).hexdigest() == g["sourceSha256"], "source hash mismatch")
        with Image.open(src) as image:
            left, right = lookup.COLUMNS[g["layout"]]
            y = 302 + 63 * g["targetRow"]
            label = read_run(image, left, y, g["site"], fonts[30])[0]
            amount = read_run(image, right, y, str(g["units"]), fonts[30])[0]
            lookup.require(label["box"] == g["siteBox"] and amount["box"] == g["unitsBox"], "gold glyph mismatch")
            if g["pageClass"] == "distractor":
                line = f"{g['site']}  {g['businessNumber']}  ({g['phrase']})"
                words = read_run(image, left, 160, line, fonts[20])
            else:
                line = ("units " if g["unitQualifier"] else "") + "(" + g["phrase"] + ")"
                words = [label, amount, *read_run(image, right + 64, y, line, fonts[15])]
        x, top, wid, h = words[1]["box"]
        margins = [{"token": w["text"], "gap": w["box"][0] - x - wid,
                    "margin": 8 * h - (w["box"][0] - x - wid)} for w in words[2:]]
        q = f"How many units are listed for {g['site']}?"
        act, reason, window = score.derive({"question": q, "words": words, "reason": "unique_pair"})
        result.append({"id": g["lookupId"], "pageId": g["id"], "sourceSha256": g["sourceSha256"],
                       "words": words, "rightWordMargins": margins, "action": act, "reason": reason,
                       "windowTokens": window})
    return sorted(result, key=lambda r: r["id"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("corpus", "font", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    result = ideal(args.corpus, args.font)
    with args.out.open("x", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(result, indent=2) + "\n")
