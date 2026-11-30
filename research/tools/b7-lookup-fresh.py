"""Render the frozen B7 lookup corpus and a separate offline geometry ledger."""

import argparse
import hashlib
import importlib.util
import io
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, __version__ as pillow_version

RESEARCH = Path(__file__).resolve().parents[1]
HISTORICAL = RESEARCH / "results/b7-original-requery"
SEED = 2026113011
STRATA = ("plain", "label_only", "numeric_decoy")
LAYOUTS = ("dispatch", "storage")
TARGET_ROWS = (0, 1, 2, 3, 5, 4, 1, 0)

renderer_spec = importlib.util.spec_from_file_location("b7_renderer", Path(__file__).with_name("b7-make-pages.py"))
renderer = importlib.util.module_from_spec(renderer_spec)
renderer_spec.loader.exec_module(renderer)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def site_vector(rows):
    return tuple(sorted((row["site"], row["units"]) for row in rows))


def historical_reference(font_sha):
    freeze = json.loads((HISTORICAL / "freeze.json").read_bytes())
    documents = {}
    for name, receipt in (("manifest.json", "manifestSha256"), ("ledger-gold.json", "ledgerSha256")):
        data = (HISTORICAL / name).read_bytes().replace(b"\r\n", b"\n")
        if digest(data) != freeze[receipt]:
            raise ValueError(f"historical {name} SHA differs from the frozen B7 receipt")
        documents[name] = json.loads(data)
    manifest, ledger = documents["manifest.json"], documents["ledger-gold.json"]
    if font_sha != ledger["fontSha256"]:
        raise ValueError("font SHA differs from historical B7 Arial")
    page_hashes, pixel_hashes = set(), set()
    for page in manifest["pages"]:
        data = (HISTORICAL / page["file"]).read_bytes()
        if digest(data) != page["sha256"]:
            raise ValueError(f"historical source SHA mismatch for {page['id']}")
        with Image.open(io.BytesIO(data)) as image:
            pixel_hashes.add(digest(image.convert("RGB").tobytes()))
        page_hashes.add(page["sha256"])
    return manifest["pins"], page_hashes, pixel_hashes, {site_vector(page["rows"]) for page in ledger["pages"]}


def render(font, subtitle_font, layout, stratum, rows, printed, target, routing_code):
    buffer = io.BytesIO()
    total = renderer.draw_page(buffer, font, layout, rows, printed)
    buffer.seek(0)
    with Image.open(buffer) as source:
        image = source.copy()
    left, right = (96, 537) if layout == "dispatch" else (154, 616)
    if stratum != "plain":
        draw = ImageDraw.Draw(image)
        draw.rectangle((left - 2, 118, 852, 189), fill="white")
        draw.text((left, 122), f"{target} units listed in table below",
                  fill="#152c3c", font=subtitle_font, anchor="lt")
        if routing_code is not None:
            draw.text((left, 160), f"{target}  {routing_code}   (routing code)",
                      fill="#152c3c", font=subtitle_font, anchor="lt")
    return image, total, left, right


def ink_box(gray, bounds):
    ink = gray.crop(bounds).point(lambda tone: 255 if tone < 128 else 0)
    box = ink.getbbox()
    if box is None:
        raise ValueError(f"missing main-table ink in {bounds}")
    x0, y0, x1, y1 = box
    return [bounds[0] + x0, bounds[1] + y0, x1 - x0, y1 - y0]


def generate(out, font, *, seed=SEED):
    if out.exists():
        raise FileExistsError(out)
    font_sha = digest(font.read_bytes())
    pins, known_pages, known_pixels, known_vectors = historical_reference(font_sha)
    subtitle_font = ImageFont.truetype(str(font), 20)
    rng = random.Random(seed)
    cells = [(stratum, LAYOUTS[j % 2], (position + 2 * index) % 6, bool((j // 2) % 2))
             for index, stratum in enumerate(STRATA) for j, position in enumerate(TARGET_ROWS)]
    rng.shuffle(cells)
    pages, gold, images = [], [], {}
    for index, (stratum, layout, target_row, printed) in enumerate(cells):
        page_id = f"p{index + 1:02}"
        sites = rng.sample(renderer.SITES, len(renderer.SITES))
        values = rng.sample(range(21, 320), len(sites))
        rows = [{"site": site, "units": units} for site, units in zip(sites, values, strict=True)]
        vector = site_vector(rows)
        if vector in known_vectors:
            raise ValueError(f"repeated site-value vector for {page_id}")
        known_vectors.add(vector)
        target, units = sites[target_row], values[target_row]
        routing_code = rng.randrange(1000, 10000) if stratum == "numeric_decoy" else None
        image, total, left, right = render(font, subtitle_font, layout, stratum, rows, printed, target, routing_code)
        encoded = io.BytesIO()
        image.save(encoded, format="PNG", compress_level=9)
        data = encoded.getvalue()
        source_sha, pixel_sha = digest(data), digest(image.tobytes())
        if source_sha in known_pages or pixel_sha in known_pixels:
            raise ValueError(f"repeated page for {page_id}")
        known_pages.add(source_sha)
        known_pixels.add(pixel_sha)
        filename = f"images/{page_id}.png"
        images[filename] = data

        lookup = f"How many units are listed for {target}?"
        prompts = [lookup, "What is the total number of units?"]
        rng.shuffle(prompts)
        questions = [{"id": f"q{2 * index + offset + 1:03}", "text": prompt}
                     for offset, prompt in enumerate(prompts)]
        lookup_id = next(question["id"] for question in questions if question["text"] == lookup)
        pages.append(dict(id=page_id, file=filename, sha256=source_sha, width=renderer.WIDTH,
                          height=renderer.HEIGHT, questions=questions))
        gray = image.convert("L")
        y = 302 + target_row * 63
        gold.append(dict(id=page_id, lookupId=lookup_id, layout=layout, stratum=stratum, site=target, units=units,
                         siteBox=ink_box(gray, (left, y, right, y + 41)),
                         unitsBox=ink_box(gray, (right, y, 852, y + 41)), sourceSha256=source_sha,
                         targetRow=target_row, rows=rows, printedTotal=total, routingCode=routing_code))

    out.mkdir(parents=True, exist_ok=False)
    (out / "images").mkdir()
    for filename, data in images.items():
        with (out / filename).open("xb") as stream:
            stream.write(data)
    renderer.save(out / "manifest.json", dict(schema=1, pins=pins, pages=pages))
    renderer.save(out / "ledger-gold.json", dict(seed=seed, fontSha256=font_sha, pillow=pillow_version, pages=gold))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    generate(args.out, args.font)
