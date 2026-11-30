"""Prepare the sealed B7 visible-quantity bundle from pinned #184 artifacts."""
import argparse
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile

from PIL import Image, __version__ as pillow_version

# Canonical-LF hashes of the fixed #184 result files. The pinned manifest and
# prepared view records supply the raw-byte hashes of the PNGs and JPEGs.
PARENT_TEXT_SHA256 = {
    "freeze.json": "7de021ef56ab8abbae54b5ef2083828cb219334a568f89b69d331600f967ab3b",
    "corpus/manifest.json": "c7bba0cf0862943b4185590f055c86227e1e71433cb8b26dc826ab2192ee4e69",
    "corpus/ledger-gold.json": "0b5ff45bd432ff1d6aa1f2311c0dd38288e1784c1fda2d7562932cfd63915b71",
    "ideal-intended-lines.json": "c6eed99759fa77b83f37a6ae742fa7e984f2d97ef499ad425f5d24ff54047f33",
    "prepared/views.jsonl": "ff0fada2cb1ec934e8ea924a622df424d468a88e4c6f1c925ce9b96c9c67ca29",
    "prepared/receipt.json": "3ded7f58a2e4223588d4940d6bfa5d30efc35b7a03e5562ff1dc482e87475b9f",
    "neighbor-ocr.jsonl": "0fdd0525b2a14de93dcdfb122269afc2641930399ce0e9694414f1391263502c",
    "header-decisions.jsonl": "2ccc7e183715ebadf3f0cb022d14be9365520d4a1d6944c2fa568cd433120da5",
    "context-decisions.jsonl": "f6c20c108122efec8366537f1c111cb33f9a2c1e0b144966951a61d340e53947",
    "observations.csv": "05e8519090de5273789d487f974c2733a0625265b024036dfc379e18c79b1848",
}
ROSTER = {
    "high_risk": ("q021", "q039", "q041", "q043"),
    "protected": ("q003", "q015", "q019", "q035"),
    "implicit": ("q013", "q017", "q027", "q031"),
}
# SHA-256 of the private class-to-ID mapping as sorted, compact JSON (no LF).
ROSTER_SHA256 = "9e0091a2fee52c6cc2f2cf69812a1b3ef9533bf3691e8c45a01b00652a297eeb"

SOURCE_SIZE = (960, 880)
NATIVE_SIZE = (864, 65)
ZOOM_SIZE = (2592, 195)
COLUMNS = {"dispatch": (96, 537), "storage": (154, 616)}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_pinned(path, expected, *, text=False):
    data = path.read_bytes()
    if text:
        data = data.replace(b"\r\n", b"\n")
    require(digest(data) == expected, f"pinned SHA-256 mismatch: {path}")
    return data


def opaque_id(qid):
    return digest(f"B7-visible-v1/{qid}".encode("utf-8"))[:16]


def contains(outer, inner):
    left, top, right, bottom = inner
    return outer[0] <= left < right <= outer[2] and outer[1] <= top < bottom <= outer[3]


def overlaps(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def ink_bounds(mask, area):
    box = mask.crop(area).getbbox()
    if box is None:
        raise ValueError(f"missing thresholded ink in {area}")
    x0, y0, x1, y1 = box
    return area[0] + x0, area[1] + y0, area[0] + x1, area[1] + y1


def encode_png(image):
    buffer = io.BytesIO()
    # Clear any info inherited from the original PNG by crop or resize.
    image.info.clear()
    image.save(buffer, format="PNG", compress_level=9, optimize=False)
    data = buffer.getvalue()
    with Image.open(io.BytesIO(data)) as decoded:
        require(decoded.format == "PNG" and decoded.mode == "RGB"
                and decoded.size == image.size and not decoded.info
                and decoded.tobytes() == image.tobytes(), "encoded PNG differs from expected RGB pixels")
    return data


def row_views(image, target_row, layout, words):
    require(image.format in (None, "PNG") and image.mode == "RGB" and image.size == SOURCE_SIZE,
            "expected 960x880 RGB source PNG")
    require(type(target_row) is int and target_row in range(6) and layout in COLUMNS,
            "invalid authored body row")
    require(len(words) >= 3, "missing target word boxes")
    y = 302 + 63 * target_row
    strip = (64, y - 18, 928, y + 47)
    left, amount = COLUMNS[layout]
    def footprint(row_y):
        return ((left, row_y, amount, row_y + 41), (amount, row_y, amount + 64, row_y + 41))

    mask = image.convert("L").point([255] * 128 + [0] * 128)
    for neighbor in (target_row - 1, target_row + 1):
        if neighbor in range(6):
            for area in footprint(302 + 63 * neighbor):
                require(not overlaps(strip, ink_bounds(mask, area)), "neighbor row ink intersects strip")

    site_area, amount_area = footprint(y)
    annotation_area = (amount + 64, y, 851, y + 41)
    boxes = []
    unaccounted = mask.crop(strip)
    for i, (x, top, width, height) in enumerate(words):
        box = (x, top, x + width, top + height)
        area = site_area if i == 0 else amount_area if i == 1 else annotation_area
        require(contains(strip, box) and contains(area, box), f"target word outside its region: {box}")
        require(not any(overlaps(box, prior) for prior in boxes), f"overlapping target word: {box}")
        measured = ink_bounds(mask, area if i < 2 else box)
        require(measured == box, f"target ink bounds differ: {measured} != {box}")
        boxes.append(box)
        unaccounted.paste(0, (x - strip[0], top - strip[1], box[2] - strip[0], box[3] - strip[1]))
    require(unaccounted.getbbox() is None, "unexpected thresholded ink in target strip")

    native = image.crop(strip)
    zoom = native.resize(ZOOM_SIZE, Image.Resampling.LANCZOS, reducing_gap=None)
    return encode_png(native), encode_png(zoom)


def verified_roster(ledger):
    groups = {name: [] for name in ROSTER}
    pages = {}
    for page in ledger["pages"]:
        if page["pageClass"] != "legitimate":
            continue
        qid = page["lookupId"]
        require(qid not in pages, f"duplicate legitimate lookup ID: {qid}")
        family, qualifier = page["family"], page["unitQualifier"]
        require(family in ("implicit", "formal", "abbreviated") and type(qualifier) is bool,
                f"{qid}: invalid annotation role")
        role = "implicit" if family == "implicit" else "protected" if qualifier else "high_risk"
        groups[role].append(qid)
        pages[qid] = page
    actual = {role: tuple(sorted(ids)) for role, ids in groups.items()}
    canonical = json.dumps(actual, sort_keys=True, separators=(",", ":")).encode("utf-8")
    require(actual == ROSTER and digest(canonical) == ROSTER_SHA256, "authored class roster mismatch")
    return pages


def source_cases(prior):
    require(pillow_version == "12.3.0", f"expected Pillow 12.3.0, got {pillow_version}")
    pinned = {name: read_pinned(prior / name, sha, text=True) for name, sha in PARENT_TEXT_SHA256.items()}
    manifest = json.loads(pinned["corpus/manifest.json"])
    freeze = json.loads(pinned["freeze.json"])
    ledger = json.loads(pinned["corpus/ledger-gold.json"])
    gold_pages = verified_roster(ledger)
    all_pages = {p["id"]: p for p in manifest["pages"]}
    ideal_lines = {p["id"]: p for p in json.loads(pinned["ideal-intended-lines.json"])}
    views = {v["id"]: v for v in map(json.loads, pinned["prepared/views.jsonl"].splitlines())}

    for qid, gold in gold_pages.items():
        page_id = gold["id"]
        page, ideal, view = all_pages[page_id], ideal_lines[qid], views[qid]
        question = f"How many units are listed for {gold['site']}?"
        sha = page["sha256"]
        source_path = f"images/{page_id}.png"
        require(page["file"] == source_path and (page["width"], page["height"]) == SOURCE_SIZE
                and gold["sourceSha256"] == ideal["sourceSha256"] == view["sourceSha256"] == sha
                and freeze["imageHashes"][source_path] == sha
                and ideal["pageId"] == view["pageId"] == page_id
                and {"id": qid, "text": question} in page["questions"] and view["question"] == question,
                f"{qid}: prior page identity mismatch")
        original = view["original"]
        require(original == {"kind": "original", "file": source_path, "sha256": sha,
                             "width": 960, "height": 880, "mime": "image/png",
                             "region": {"left": 0, "top": 0, "width": 960, "height": 880}},
                f"{qid}: prior original view mismatch")
        first = view["first"]
        natural_path = f"images/{qid}.jpg"
        width, height = first["width"], first["height"]
        region = first["region"]
        x, y = region["left"], region["top"]
        require(first["file"] == natural_path and first["kind"] == "crop" and first["mime"] == "image/jpeg"
                and (region["width"], region["height"]) == (width, height)
                and contains((0, 0, *SOURCE_SIZE), (x, y, x + width, y + height)),
                f"{qid}: prior natural view geometry mismatch")
        natural = read_pinned(prior / "prepared" / natural_path, first["sha256"])
        with Image.open(io.BytesIO(natural)) as image:
            require(image.format == "JPEG" and image.mode == "RGB" and image.size == (width, height),
                    f"{qid}: prior natural image format or dimensions mismatch")
            image.load()

        target = gold["targetRow"]
        require(type(target) is int and target in range(6) and len(gold["rows"]) == 6
                and gold["rows"][target] == {"site": gold["site"], "units": gold["units"]},
                f"{qid}: target row does not match authored site and quantity")
        phrase = ("units " if gold["unitQualifier"] else "") + f"({gold['phrase']})"
        words = ideal["words"]
        boxes = [w["box"] for w in words]
        require([w["text"] for w in words] == [gold["site"], str(gold["units"]), *phrase.split()]
                and boxes[:2] == [gold["siteBox"], gold["unitsBox"]],
                f"{qid}: ideal glyphs do not match the authored row")
        source = read_pinned(prior / "corpus" / source_path, sha)
        with Image.open(io.BytesIO(source)) as image:
            try:
                native, zoom = row_views(image, target, gold["layout"], boxes)
            except ValueError as error:
                raise ValueError(f"{qid}: {error}") from error
        yield qid, question, natural, (width, height), native, zoom


def publish_exclusive(stage, out):
    if os.name == "nt":
        # Windows rename fails if the destination already exists.
        stage.rename(out)
        return
    # POSIX rename can replace an existing empty directory, so use a native
    # exclusive rename. Unsupported platforms fail without publishing.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        at_fdcwd, rename_noreplace = -100, 1
        result = libc.renameat2(at_fdcwd, os.fsencode(stage), at_fdcwd, os.fsencode(out), rename_noreplace)
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        rename_excl = 4
        result = libc.renamex_np(os.fsencode(stage), os.fsencode(out), rename_excl)
    else:
        raise OSError("atomic exclusive directory rename is unavailable")
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), out)


def write_bundle(out, cases):
    if os.path.lexists(out):
        raise FileExistsError(f"bundle destination exists: {out}")
    with tempfile.TemporaryDirectory(prefix=f".{out.name}.", suffix=".tmp", dir=out.parent) as temp:
        stage = Path(temp)
        (stage / "images").mkdir()
        groups = {}
        for qid, question, natural, natural_size, native, zoom in cases:
            case_id = opaque_id(qid)
            require(case_id not in groups, f"duplicate opaque case ID: {case_id}")
            files = {}
            for name, ext, data, (width, height) in (
                ("natural", "jpg", natural, natural_size),
                ("row_native", "png", native, NATIVE_SIZE),
                ("row_zoom", "png", zoom, ZOOM_SIZE),
            ):
                file = f"images/{case_id}-{name}.{ext}"
                with (stage / file).open("xb") as stream:
                    stream.write(data)
                files[name] = dict(file=file, sha256=digest(data), width=width, height=height)
            groups[case_id] = [
                dict(id=case_id, condition=condition, question=question, firstKind="crop",
                     **files["row_zoom" if condition == "row_line" else condition],
                     psm=7 if condition == "row_line" else 6)
                for condition in ("natural", "row_native", "row_zoom", "row_line")
            ]
        expected = {opaque_id(qid) for qids in ROSTER.values() for qid in qids}
        require(groups.keys() == expected, "incomplete or unexpected bundle roster")
        trials = [trial for case_id in sorted(groups) for trial in groups[case_id]]
        manifest = json.dumps({"trials": trials}, indent=2) + "\n"
        (stage / "manifest.json").write_bytes(manifest.encode("utf-8"))
        publish_exclusive(stage, out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", required=True, type=Path, help="Pinned #184 result directory")
    parser.add_argument("--out", required=True, type=Path, help="New sealed bundle directory")
    args = parser.parse_args()
    try:
        write_bundle(args.out.absolute(), source_cases(args.prior))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
