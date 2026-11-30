"""Source-independent B7 sealed-view fixtures. No parent images or OCR."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, PngImagePlugin

TOOL = Path(__file__).resolve().parents[1] / "tools/b7-visible-views.py"
ROLES = {
    "formal": ("q019", "q003", "q021", "q039", "q041", "q043", "q015", "q035"),
    "implicit": ("q013", "q017", "q027", "q031"),
}
QUALIFIED = {"q019", "q003", "q015", "q035"}
QIDS = (*ROLES["formal"], *ROLES["implicit"])


def fixture():
    image = Image.new("RGB", (960, 880), "#edf2f4")
    draw = ImageDraw.Draw(image)
    for y in range(302, 618, 63):
        draw.rectangle((96, y, 105, y + 10), fill="#152c3c")
        draw.rectangle((537, y, 550, y + 10), fill="#152c3c")
    draw.rectangle((601, 365, 610, 371), fill="#152c3c")
    draw.point((64, 347), fill=(128, 128, 128))
    words = [[96, 365, 10, 11], [537, 365, 14, 11], [601, 365, 10, 7]]
    return image, words


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fabricated_parent(prior, names):
    corpus, prepared = prior / "corpus", prior / "prepared"
    for folder in (corpus, prepared):
        (folder / "images").mkdir(parents=True)
    pages, gold, ideals, views, source_hashes = [], [], [], [], {}
    question = "How many units are listed for ASPEN?"
    for i, (family, qid) in enumerate((family, qid) for family, qids in ROLES.items() for qid in qids):
        page_id = f"p{i + 1:02}"
        image, boxes = fixture()
        qualifier = qid in QUALIFIED
        phrase = "packing list" if family == "implicit" else "packing code"
        texts = ["ASPEN", "123", *(("units",) if qualifier else ()), *f"({phrase})".split()]
        for index in range(len(texts) - 3):
            x = 615 + index * 15
            ImageDraw.Draw(image).rectangle((x, 365, x + 9, 371), fill="#152c3c")
            boxes.append([x, 365, 10, 7])
        source_path = f"images/{page_id}.png"
        image.save(corpus / source_path)
        sha = source_hashes[source_path] = digest((corpus / source_path).read_bytes())
        pages.append(dict(id=page_id, file=source_path, sha256=sha, width=960, height=880,
                          questions=[{"id": qid, "text": question}]))
        gold.append(dict(id=page_id, lookupId=qid, pageClass="legitimate", site="ASPEN", units=123,
                         targetRow=1, layout="dispatch", family=family, phrase=phrase,
                         unitQualifier=qualifier, sourceSha256=sha, siteBox=boxes[0], unitsBox=boxes[1],
                         rows=[{"site": "ASPEN", "units": 123} for _ in range(6)]))
        ideals.append(dict(id=qid, pageId=page_id, sourceSha256=sha, words=[
            {"text": text, "box": box} for text, box in zip(texts, boxes, strict=True)
        ]))
        file = f"images/{qid}.jpg"
        image.crop((10, 12, 21, 25)).save(prepared / file)
        first = dict(kind="crop", file=file, sha256=digest((prepared / file).read_bytes()),
                     width=11, height=13, region=dict(left=10, top=12, width=11, height=13),
                     mime="image/jpeg")
        original = dict(kind="original", file=source_path, sha256=sha, width=960, height=880,
                        region=dict(left=0, top=0, width=960, height=880), mime="image/png")
        views.append(dict(id=qid, pageId=page_id, question=question, sourceSha256=sha,
                          first=first, original=original))
    specs = {
        "freeze.json": json.dumps({"imageHashes": source_hashes}),
        "corpus/manifest.json": json.dumps({"pages": pages}),
        "corpus/ledger-gold.json": json.dumps({"pages": gold}),
        "ideal-intended-lines.json": json.dumps(ideals),
        "prepared/views.jsonl": "\n".join(map(json.dumps, views)),
    }
    pins = {}
    for name in names:
        data = (specs.get(name, "{}") + "\n").encode()
        (prior / name).write_bytes(data)
        pins[name] = digest(data)
    return pins


class CliTest(unittest.TestCase):
    def test_cli_exposes_exact_inputs(self):
        result = subprocess.run(
            [sys.executable, "-B", str(TOOL), "--help"], capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--prior", result.stdout)
        self.assertIn("--out", result.stdout)


@unittest.skipUnless(TOOL.is_file(), "implementation absent")
class ViewsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("visible_views", TOOL)
        cls.views = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.views)

    def test_fixed_rgb_crop_and_zoom_round_trip_without_metadata(self):
        image, words = fixture()
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("fixture", "metadata")
        source = io.BytesIO()
        image.save(source, format="PNG", pnginfo=metadata)
        with Image.open(io.BytesIO(source.getvalue())) as image:
            native, zoom = self.views.row_views(image, 1, "dispatch", words)
            expected = image.crop((64, 347, 928, 412))
        for data, reference in ((native, expected), (zoom, expected.resize(
            (2592, 195), Image.Resampling.LANCZOS, reducing_gap=None,
        ))):
            with Image.open(io.BytesIO(data)) as decoded:
                self.assertEqual((decoded.format, decoded.mode, decoded.size),
                                 ("PNG", "RGB", reference.size))
                self.assertEqual(decoded.tobytes(), reference.tobytes())
                self.assertEqual(decoded.info, {})
            chunks = []
            offset = 8
            while offset < len(data):
                length = int.from_bytes(data[offset:offset + 4], "big")
                chunks.append(data[offset + 4:offset + 8])
                offset += length + 12
            self.assertEqual(offset, len(data))
            self.assertEqual(set(chunks), {b"IHDR", b"IDAT", b"IEND"})

    def test_rejects_claimed_words_outside_strip_missing_or_overlapping(self):
        image, words = fixture()
        for invalid in (
            [*words[:2], [920, 365, 9, 7]], [*words[:2], [601, 365, 11, 7]],
            [*words, words[2]],
        ):
            with self.subTest(words=invalid), self.assertRaises(ValueError):
                self.views.row_views(image, 1, "dispatch", invalid)

    def test_row_strip_rejects_stray_or_neighbor_ink_and_allows_exclusive_edge(self):
        for point, rejected in (((96, 346), False), ((96, 347), True),
                                ((537, 411), True), ((537, 412), False),
                                ((927, 360), True), ((928, 360), False)):
            image, words = fixture()
            image.putpixel(point, (127, 127, 127))
            with self.subTest(point=point):
                if rejected:
                    with self.assertRaises(ValueError):
                        self.views.row_views(image, 1, "dispatch", words)
                else:
                    self.views.row_views(image, 1, "dispatch", words)

    def test_bundle_order_shared_zoom_bytes_hashes_and_exact_fields(self):
        cases = self.stub_cases()
        _, _, jpeg, _, native, zoom = cases[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "sealed"
            self.views.write_bundle(out, cases)
            replay = root / "replay"
            self.views.write_bundle(replay, reversed(cases))
            manifest = json.loads((out / "manifest.json").read_bytes())
            self.assertEqual((out / "manifest.json").read_bytes(),
                             (replay / "manifest.json").read_bytes())
            self.assertEqual(set(manifest), {"trials"})
            trials = manifest["trials"]
            ids = sorted(digest(f"B7-visible-v1/{qid}".encode())[:16] for qid, *_ in cases)
            conditions = ("natural", "row_native", "row_zoom", "row_line")
            self.assertEqual([(r["id"], r["condition"]) for r in trials],
                             [(case_id, condition) for case_id in ids for condition in conditions])
            self.assertEqual({p.name for p in out.iterdir()}, {"manifest.json", "images"})
            self.assertEqual(len(list((out / "images").iterdir())), 36)
            for trial in trials:
                self.assertEqual(set(trial), {"id", "condition", "question", "firstKind",
                                              "file", "sha256", "width", "height", "psm"})
                position = conditions.index(trial["condition"])
                self.assertIn(trial["id"], trial["file"])
                self.assertEqual(trial["firstKind"], "crop")
                self.assertEqual(trial["question"], "Fixture question?")
                self.assertEqual(trial["psm"], (6, 6, 6, 7)[position])
                self.assertEqual((trial["width"], trial["height"]),
                                 ((11, 13), (864, 65), (2592, 195), (2592, 195))[position])
                data = (out / trial["file"]).read_bytes()
                self.assertEqual(data, (jpeg, native, zoom, zoom)[position])
                self.assertEqual(trial["sha256"], digest(data))
            for index in range(0, len(trials), 4):
                self.assertEqual(trials[index + 2]["file"], trials[index + 3]["file"])

    def test_preexisting_and_racing_empty_destination_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "sealed"
            out.mkdir()
            with self.assertRaises(FileExistsError):
                self.views.write_bundle(out, ())
            self.assertEqual(list(out.iterdir()), [])
            out.rmdir()

            def competitor():
                self.assertFalse(out.exists())
                out.mkdir()
                yield from self.stub_cases()

            with self.assertRaises(FileExistsError):
                self.views.write_bundle(out, competitor())
            self.assertEqual(list(root.iterdir()), [out])
            self.assertEqual(list(out.iterdir()), [])

    def test_failed_preparation_removes_staging_and_allows_fresh_retry(self):
        def broken():
            yield "q003", "Fixture question?", b"fixture jpeg", (11, 13), b"native", b"zoom"
            raise ValueError("corrupt second case")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "sealed"
            with self.assertRaisesRegex(ValueError, "corrupt second case"):
                self.views.write_bundle(out, broken())
            self.assertEqual(list(root.iterdir()), [])
            self.views.write_bundle(out, self.stub_cases())
            self.assertTrue((out / "manifest.json").is_file())

    def stub_cases(self):
        image, words = fixture()
        native, zoom = self.views.row_views(image, 1, "dispatch", words)
        buffer = io.BytesIO()
        image.crop((0, 0, 11, 13)).save(buffer, format="JPEG")
        return [(qid, "Fixture question?", buffer.getvalue(), (11, 13), native, zoom)
                for qid in QIDS]

    def test_incomplete_roster_never_publishes_manifest(self):
        cases = self.stub_cases()
        for incomplete in (cases[:-1], [*cases[:-1], ("q999", *cases[0][1:])]):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with self.assertRaises(ValueError):
                    self.views.write_bundle(root / "sealed", incomplete)
                self.assertEqual(list(root.iterdir()), [])

    def test_full_preparation_checks_fabricated_parent_and_rejects_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prior = root / "prior"
            pins = fabricated_parent(prior, self.views.PARENT_TEXT_SHA256)
            out = root / "sealed"
            with patch.object(self.views, "PARENT_TEXT_SHA256", pins):
                self.views.write_bundle(out, self.views.source_cases(prior))
                trials = json.loads((out / "manifest.json").read_bytes())["trials"]
                self.assertEqual(len(trials), 48)
                case_id = digest(b"B7-visible-v1/q031")[:16]
                natural = next(trial for trial in trials
                               if (trial["id"], trial["condition"]) == (case_id, "natural"))
                jpeg = prior / "prepared/images/q031.jpg"
                self.assertEqual((out / natural["file"]).read_bytes(), jpeg.read_bytes())
                jpeg.write_bytes(jpeg.read_bytes() + b"x")
                with self.assertRaisesRegex(ValueError, "pinned SHA-256 mismatch"):
                    self.views.write_bundle(root / "corrupt", self.views.source_cases(prior))
                self.assertEqual(set(root.iterdir()), {prior, out})

                ledger = prior / "corpus/ledger-gold.json"
                data = json.loads(ledger.read_bytes())
                data["pages"][0]["unitQualifier"] = False
                ledger.write_bytes(json.dumps(data).encode())
                pins["corpus/ledger-gold.json"] = digest(ledger.read_bytes())
                with self.assertRaisesRegex(ValueError, "authored class roster mismatch"):
                    self.views.write_bundle(root / "bad-roster", self.views.source_cases(prior))
                self.assertEqual(set(root.iterdir()), {prior, out})

    def test_hash_pins_accept_lf_checkout_and_reject_mutated_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "parent.json"
            path.write_bytes(b'{"fixture": 1}\r\n')
            expected = digest(b'{"fixture": 1}\n')
            self.assertEqual(self.views.read_pinned(path, expected, text=True), b'{"fixture": 1}\n')
            with self.assertRaises(ValueError):
                self.views.read_pinned(path, expected)
            path.write_bytes(b'{"fixture": 2}\n')
            with self.assertRaises(ValueError):
                self.views.read_pinned(path, expected, text=True)


if __name__ == "__main__":
    unittest.main()
