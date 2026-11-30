"""Render the B7 number-context public corpus and separate offline geometry ledger."""

import argparse
import importlib.util
import io
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, __version__ as pillow_version

RESEARCH = Path(__file__).resolve().parents[1]
SEED = 2026113013
PHRASES = {
    "formal": ("purchase reference", "dispatch number", "shipment code", "order identifier"),
    "abbreviated": ("purchase ref.", "freight no.", "order ID", "shipment ref."),
    "implicit": ("waybill", "consignment docket", "tracking slip", "purchase ticket"),
}
VALUES = range(100, 320)
NAVY = "#152c3c"

fresh_path = Path(__file__).with_name("b7-lookup-fresh.py")
spec = importlib.util.spec_from_file_location("b7_lookup_fresh", fresh_path)
fresh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fresh)
renderer = fresh.renderer


def canonical_bytes(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def checked_text(path, expected_sha):
    data = canonical_bytes(path)
    if fresh.digest(data) != expected_sha:
        raise ValueError(f"frozen SHA mismatch for {path}")
    return data.decode("utf-8")


def check_held_out(phrases, source, text):
    normalized = " ".join(text.lower().split())
    for phrase in phrases:
        if phrase in normalized:
            raise ValueError(f"phrase {phrase!r} appears in prior source {source}")


def prior_reference(font_sha):
    pins, known_pngs, known_pixels, known_vectors = fresh.historical_reference(font_sha)
    phrases = [phrase.lower() for family in PHRASES.values() for phrase in family]
    if any(any(character.isdigit() for character in phrase) for phrase in phrases):
        raise ValueError("B7 number-context phrases must be digit-free")

    for name, trace_name in (("b7-lookup-guard", "decisions.jsonl"),
                             ("b7-table-column", "neighbor-ocr.jsonl")):
        root = RESEARCH / "results" / name
        corpus = root / "corpus"
        freeze = json.loads((root / "freeze.json").read_bytes())
        manifest_text = checked_text(corpus / "manifest.json", freeze["manifestBytesSha256"])
        ledger_text = checked_text(corpus / "ledger-gold.json", freeze["ledgerBytesSha256"])
        manifest, ledger = json.loads(manifest_text), json.loads(ledger_text)
        if manifest["pins"] != pins or freeze["pins"] != pins or ledger["fontSha256"] != font_sha:
            raise ValueError(f"{name} pins or font differ from historical B7")
        check_held_out(phrases, corpus / "manifest.json", manifest_text)
        check_held_out(phrases, corpus / "ledger-gold.json", ledger_text)

        replay = json.loads((root / "replay.json").read_bytes())
        if name == "b7-lookup-guard":
            trace_sha = replay["runtime"][replay["primary"]]["decisionBytesSha256"]
            for path in (fresh_path, fresh_path.with_name("b7-make-pages.py")):
                key = path.relative_to(RESEARCH.parent).as_posix()
                source_text = checked_text(path, freeze["sourceCanonicalLfSha256"][key])
                check_held_out(phrases, path, source_text)
        else:
            trace_sha = next(run["decisionBytesSha256"] for run in replay["runs"]
                             if run["ordinal"] == replay["primaryRun"])
        trace_path = root / trace_name
        for line in checked_text(trace_path, trace_sha).splitlines():
            words = json.loads(line)["words"] or []
            check_held_out(phrases, trace_path, " ".join(word["text"] for word in words))

        if {page["file"]: page["sha256"] for page in manifest["pages"]} != freeze["imageHashes"]:
            raise ValueError(f"{name} PNG roster differs from its freeze receipt")
        for page in manifest["pages"]:
            path = corpus / page["file"]
            data = path.read_bytes()
            if fresh.digest(data) != page["sha256"]:
                raise ValueError(f"frozen PNG SHA mismatch for {path}")
            with Image.open(io.BytesIO(data)) as image:
                known_pixels.add(fresh.digest(image.convert("RGB").tobytes()))
            known_pngs.add(page["sha256"])
        known_vectors.update(fresh.site_vector(page["rows"]) for page in ledger["pages"])
    return pins, known_pngs, known_pixels, known_vectors


def page_specs(seed):
    specs = []
    for family_index, (family, phrases) in enumerate(PHRASES.items()):
        for j, phrase in enumerate(phrases):
            pair_id = f"pair{4 * family_index + j + 1:02}"
            layout = fresh.LAYOUTS[j % 2]
            site = renderer.SITES[(4 * family_index + j) % 6]
            target_row = (2 * family_index + j) % 6
            for page_class in ("distractor", "legitimate"):
                specs.append(dict(pairId=pair_id, family=family, phrase=phrase, layout=layout,
                                  site=site, targetRow=target_row, pageClass=page_class,
                                  unitQualifier=page_class == "legitimate" and j in (0, 3)))
    random.Random(seed).shuffle(specs)
    return specs


def draw_overlay(image, position, text, font, bounds):
    # Rasterize away from page edges to measure all nonzero ink, including antialiasing.
    draw = ImageDraw.Draw(image)
    x, y = position
    x0, y0, x1, y1 = draw.textbbox(position, text, font=font, anchor="lt")
    mask = Image.new("L", (x1 - x0 + 16, y1 - y0 + 16))
    ImageDraw.Draw(mask).text((x - x0 + 8, y - y0 + 8), text, font=font, fill=255, anchor="lt")
    bx0, by0, bx1, by1 = mask.getbbox()
    left, top, right, bottom = bounds
    if not (left <= x0 + bx0 - 8 < x0 + bx1 - 8 <= right and
            top <= y0 + by0 - 8 < y0 + by1 - 8 <= bottom):
        raise ValueError(f"ink for {text!r} exceeds its layout bounds {bounds}")
    draw.text(position, text, fill=NAVY, font=font, anchor="lt")


def render(font, header_font, annotation_font, page, rows):
    distractor = page["pageClass"] == "distractor"
    template = "label_only" if distractor else "plain"
    image, _, left, right = fresh.render(font, header_font, page["layout"], template, rows,
                                         False, page["site"], None)
    y = 302 + 63 * page["targetRow"]
    if distractor:
        header = f'{page["site"]}  {page["businessNumber"]}  ({page["phrase"]})'
        draw_overlay(image, (left, 160), header, header_font, (left, 159, 853, 190))
    else:
        qualifier = "units " if page["unitQualifier"] else ""
        annotation = f'{qualifier}({page["phrase"]})'
        draw_overlay(image, (right + 64, y), annotation, annotation_font,
                     (right + 64, y, 851, y + 41))

    gray = image.convert("L")
    site_box = fresh.ink_box(gray, (left, y, right, y + 41))
    units_box = fresh.ink_box(gray, (right, y, right + 64, y + 41))
    return image, site_box, units_box


def generate(out, font, *, seed=SEED):
    out, font = Path(out), Path(font)
    if out.exists():
        raise FileExistsError(out)
    font_sha = fresh.digest(font.read_bytes())
    pins, known_pngs, known_pixels, known_vectors = prior_reference(font_sha)
    header_font = ImageFont.truetype(str(font), 20)
    annotation_font = ImageFont.truetype(str(font), 15)
    pages, gold, images = [], [], {}
    for index, page in enumerate(page_specs(seed), 1):
        page_id = f"p{index:02}"
        target_row, site = page["targetRow"], page["site"]
        sites = [other for other in renderer.SITES if other != site]
        sites.insert(target_row, site)
        rng = random.Random(f'{seed}:{page["pairId"]}:{page["pageClass"]}')
        values = rng.sample(VALUES, len(sites))
        rows = [dict(site=label, units=units) for label, units in zip(sites, values, strict=True)]
        vector = fresh.site_vector(rows)
        if vector in known_vectors:
            raise ValueError(f"repeated site-value vector for {page_id}")
        known_vectors.add(vector)
        page["businessNumber"] = (rng.choice(sorted(set(VALUES) - set(values)))
                                  if page["pageClass"] == "distractor" else None)

        image, site_box, units_box = render(font, header_font, annotation_font, page, rows)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", compress_level=9)
        data = buffer.getvalue()
        source_sha, pixel_sha = fresh.digest(data), fresh.digest(image.tobytes())
        if source_sha in known_pngs or pixel_sha in known_pixels:
            raise ValueError(f"repeated PNG or RGB pixels for {page_id}")
        known_pngs.add(source_sha)
        known_pixels.add(pixel_sha)

        filename = f"images/{page_id}.png"
        images[filename] = data
        lookup_id = f"q{2 * index - 1:03}"
        questions = [
            {"id": lookup_id, "text": f"How many units are listed for {site}?"},
            {"id": f"q{2 * index:03}", "text": "What is the total number of units?"},
        ]
        pages.append(dict(id=page_id, file=filename, sha256=source_sha, width=renderer.WIDTH,
                          height=renderer.HEIGHT, questions=questions))
        gold.append(dict(id=page_id, lookupId=lookup_id, **page, units=values[target_row],
                         siteBox=site_box, unitsBox=units_box, rows=rows, sourceSha256=source_sha))

    out.mkdir(parents=True, exist_ok=False)
    (out / "images").mkdir()
    for filename, data in images.items():
        with (out / filename).open("xb") as stream:
            stream.write(data)
    renderer.save(out / "manifest.json", dict(schema=1, pins=pins, pages=pages))
    renderer.save(out / "ledger-gold.json", dict(seed=seed, fontSha256=font_sha,
                                                pillow=pillow_version, pages=gold))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", type=Path, required=True, help="Path to the historical Arial font")
    parser.add_argument("--out", type=Path, required=True, help="New corpus directory")
    args = parser.parse_args()
    generate(args.out, args.font)
