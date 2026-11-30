"""Offline B7 number-context checks using the historical Arial and a fixture seed."""

import argparse
import hashlib
import importlib.util
import json
import os
import random
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

RESEARCH = Path(__file__).resolve().parents[1]
GENERATOR = RESEARCH / "tools/b7-number-pages.py"
FONT = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
FIXTURE_SEED = 38017
PRIORS = (
    RESEARCH / "results/b7-original-requery",
    RESEARCH / "results/b7-lookup-guard/corpus",
    RESEARCH / "results/b7-table-column/corpus",
)
SITES = ("CEDAR", "MAPLE", "BIRCH", "ASPEN", "ELM", "PINE")
PHRASES = (
    ("formal", ("purchase reference", "dispatch number", "shipment code", "order identifier")),
    ("abbreviated", ("purchase ref.", "freight no.", "order ID", "shipment ref.")),
    ("implicit", ("waybill", "consignment docket", "tracking slip", "purchase ticket")),
)


def load(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def rgb_sha(path):
    with Image.open(path) as image:
        return sha(image.convert("RGB").tobytes())


def vectors(pages):
    return {tuple(sorted((row["site"], row["units"]) for row in page["rows"])) for page in pages}


def expected_glyphs(image, region, glyphs, background):
    """Independently rasterize each full glyph run on a padded reference patch."""
    x0, y0, x1, y1 = region
    reference = Image.new("RGB", (x1 - x0 + 80, y1 - y0 + 80), background)
    draw = ImageDraw.Draw(reference)
    for x, y, label, face, color in glyphs:
        draw.text((x - x0 + 40, y - y0 + 40), label, font=face, fill=color, anchor="lt")
    inner = (40, 40, x1 - x0 + 40, y1 - y0 + 40)
    ink = ImageChops.difference(reference, Image.new("RGB", reference.size, background)).getbbox()
    if ink is not None and (ink[0] < inner[0] or ink[1] < inner[1] or
                            ink[2] > inner[2] or ink[3] > inner[3]):
        raise AssertionError(f"reference glyphs overflow region {region}: {glyphs}")
    if ImageChops.difference(image.crop(region), reference.crop(inner)).getbbox() is not None:
        raise AssertionError(f"source pixels differ in {region}: {glyphs}")


def source_box(image, region):
    x0, y0, _, _ = region
    # #182 defines reference ink as source grayscale below 128.
    ink = image.crop(region).convert("L").point([255] * 128 + [0] * 128)
    x, y, right, bottom = ink.getbbox()
    return [x0 + x, y0 + y, right - x, bottom - y]


class NumberPagesFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not GENERATOR.is_file():
            raise AssertionError("B7 number-context generator is missing")
        spec = importlib.util.spec_from_file_location("number_pages", GENERATOR)
        cls.generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.generator)
        temp = tempfile.TemporaryDirectory(dir=RESEARCH.parent)
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.corpus = cls.root / "corpus"
        cls.generator.generate(cls.corpus, FONT, seed=FIXTURE_SEED)
        cls.manifest = load(cls.corpus / "manifest.json")
        cls.ledger = load(cls.corpus / "ledger-gold.json")

    def test_pairs_cross_layout_and_qualifier_with_pinned_random_streams(self):
        schedule = [(f"pair{i:02}", page_class)
                    for i in range(1, 13) for page_class in ("distractor", "legitimate")]
        random.Random(FIXTURE_SEED).shuffle(schedule)
        gold = self.ledger["pages"]
        self.assertEqual([(page["pairId"], page["pageClass"]) for page in gold], schedule)
        sites = Counter()
        rows = Counter()
        cells = Counter()
        self.assertEqual(self.ledger["seed"], FIXTURE_SEED)
        self.assertEqual(self.ledger["fontSha256"], sha(FONT.read_bytes()))
        for page in gold:
            with self.subTest(page=page["id"]):
                self.assertEqual(set(page), {
                    "id", "lookupId", "layout", "targetRow", "site", "units", "siteBox",
                    "unitsBox", "rows", "sourceSha256", "pairId", "family", "phrase",
                    "pageClass", "unitQualifier", "businessNumber",
                })
                family_index, j = divmod(int(page["pairId"][4:]) - 1, 4)
                family, phrases = PHRASES[family_index]
                layout = ("dispatch", "storage")[j % 2]
                site = SITES[(4 * family_index + j) % 6]
                target_row = (2 * family_index + j) % 6
                distractor = page["pageClass"] == "distractor"
                qualifier = not distractor and j in (0, 3)
                self.assertEqual((page["layout"], page["site"], page["targetRow"]), (layout, site, target_row))
                self.assertEqual((page["family"], page["phrase"]), (family, phrases[j]))
                self.assertIs(page["unitQualifier"], qualifier)
                expected_sites = [label for label in SITES if label != site]
                expected_sites.insert(target_row, site)
                rng = random.Random(f'{FIXTURE_SEED}:{page["pairId"]}:{page["pageClass"]}')
                amounts = rng.sample(range(100, 320), 6)
                business_number = rng.choice(sorted(set(range(100, 320)) - set(amounts))) if distractor else None
                self.assertEqual(page["rows"], [
                    {"site": label, "units": units} for label, units in zip(expected_sites, amounts, strict=True)
                ])
                self.assertEqual(page["units"], amounts[target_row])
                self.assertEqual(page["businessNumber"], business_number)
                if not distractor:
                    sites[site] += 1
                    rows[target_row] += 1
                    cells[family, layout, qualifier] += 1
        self.assertEqual(sites, dict.fromkeys(SITES, 2))
        self.assertEqual(rows, dict.fromkeys(range(6), 2))
        self.assertEqual(cells, {(family, layout, qualifier): 1 for family, _ in PHRASES
                                 for layout in ("dispatch", "storage") for qualifier in (False, True)})

    def test_public_contract_and_disjointness_from_all_three_priors(self):
        self.assertEqual(set(self.manifest), {"schema", "pins", "pages"})
        self.assertEqual(self.manifest["schema"], 1)
        pngs, pixels = set(), set()
        for index, (public, gold) in enumerate(zip(self.manifest["pages"], self.ledger["pages"], strict=True)):
            page_id = f"p{index + 1:02}"
            lookup_id = f"q{2 * index + 1:03}"
            self.assertEqual(gold["id"], page_id)
            self.assertEqual(gold["lookupId"], lookup_id)
            self.assertEqual(public, {
                "id": page_id, "file": f"images/{page_id}.png", "sha256": gold["sourceSha256"],
                "width": 960, "height": 880,
                "questions": [
                    {"id": lookup_id, "text": f'How many units are listed for {gold["site"]}?'},
                    {"id": f"q{2 * index + 2:03}", "text": "What is the total number of units?"},
                ],
            })
            path = self.corpus / public["file"]
            self.assertEqual(sha(path.read_bytes()), public["sha256"])
            pngs.add(public["sha256"])
            pixels.add(rgb_sha(path))
        quantities = vectors(self.ledger["pages"])
        self.assertEqual((len(pngs), len(pixels), len(quantities)), (24, 24, 24))
        for prior in PRIORS:
            with self.subTest(prior=prior.parent.name if prior.name == "corpus" else prior.name):
                manifest = load(prior / "manifest.json")
                self.assertEqual(self.manifest["pins"], manifest["pins"])
                self.assertTrue(pngs.isdisjoint(page["sha256"] for page in manifest["pages"]))
                self.assertTrue(pixels.isdisjoint(rgb_sha(prior / page["file"]) for page in manifest["pages"]))
                self.assertTrue(quantities.isdisjoint(vectors(load(prior / "ledger-gold.json")["pages"])))

    def test_ink_boxes_and_exact_annotation_pixels(self):
        fonts = {size: ImageFont.truetype(str(FONT), size) for size in (15, 20, 30)}
        navy = "#152c3c"
        for page in self.ledger["pages"]:
            with self.subTest(page=page["id"]), Image.open(self.corpus / f'images/{page["id"]}.png') as image:
                self.assertEqual((image.mode, image.size), ("RGB", (960, 880)))
                storage = page["layout"] == "storage"
                left, right = (154, 616) if storage else (96, 537)
                if page["pageClass"] == "distractor":
                    subtitle = f'{page["site"]} units listed in table below'
                    header = f'{page["site"]}  {page["businessNumber"]}  ({page["phrase"]})'
                    expected_glyphs(image, (0, 118, 960, 159), [(left, 122, subtitle, fonts[20], navy)], "white")
                    expected_glyphs(image, (0, 159, 960, 190), [(left, 160, header, fonts[20], navy)], "white")
                else:
                    expected_glyphs(image, (0, 118, 960, 190),
                                    [(left, 132, "Field operations     Daily report", fonts[20], "#51616a")], "white")
                for index, row in enumerate(page["rows"]):
                    y = 302 + 63 * index
                    background = "#edf2f4" if storage and index % 2 == 0 else "white"
                    site_region = (left, y, right, y + 41)
                    amount_region = (right, y, right + 64, y + 41)
                    text_region = (right + 64, y, 851, y + 41)
                    expected_glyphs(image, site_region, [(left, y, row["site"], fonts[30], navy)], background)
                    expected_glyphs(image, amount_region, [(right, y, str(row["units"]), fonts[30], navy)], background)
                    annotations = []
                    if index == page["targetRow"]:
                        self.assertEqual(page["siteBox"], source_box(image, site_region))
                        self.assertEqual(page["unitsBox"], source_box(image, amount_region))
                        if page["pageClass"] == "legitimate":
                            pref = "units " if page["unitQualifier"] else ""
                            annotations.append((right + 64, y, f'{pref}({page["phrase"]})', fonts[15], navy))
                    expected_glyphs(image, text_region, annotations, background)
                    expected_glyphs(image, (851, y, 960, y + 41), [], "white")
                expected_glyphs(image, (0, 659, 960, 880), [], "white")

    def test_fixture_bytes_repeat_and_existing_output_is_refused(self):
        repeat = self.root / "repeat"
        self.generator.generate(repeat, FONT, seed=FIXTURE_SEED)

        def files(root):
            return {p.relative_to(root): sha(p.read_bytes()) for p in root.rglob("*") if p.is_file()}

        self.assertEqual(files(self.corpus), files(repeat))
        with self.assertRaises(FileExistsError):
            self.generator.generate(repeat, FONT, seed=FIXTURE_SEED)

    def test_nonhistorical_font_fails_before_output_creation(self):
        font = self.root / "changed.ttf"
        font.write_bytes(FONT.read_bytes() + b"changed")
        out = self.root / "rejected"
        with self.assertRaisesRegex(ValueError, "historical B7 Arial"):
            self.generator.generate(out, font, seed=FIXTURE_SEED)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--font", type=Path, default=FONT)
    args, unittest_args = parser.parse_known_args()
    FONT = args.font
    unittest.main(argv=[__file__, *unittest_args])
