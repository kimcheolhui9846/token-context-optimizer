"""Seal and replay the prospective B7 holdout using the pinned historical CLIs."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
from collections import Counter

import PIL
from PIL import Image, ImageChops


BASELINE = "2892472d9aed328216117e1b459ba9525d55a4e1"
PRODUCT = "976c403d30650b1aee1e16aa9db297d2ccfdc9ea"
BUNDLE = "bin/token-context-optimizer.mjs"
LANGUAGE = "eng.traineddata"
PINS = {
    "bundleSha256": "0623ed89223f7abe671e3fc0395ffb4bd9faccc5d9715e84ed094c8aa8a64c8e",
    "langSha256": "5dc5d8d640a212c9d6184921ba103b186f50e0fed9ee716c53e6b312b400d747",
    "selectorSha256": "a489824ffdffe2df115c8211698d8bf5996bddde250f4e188550f82b87b77db9",
}
FONT_SHA = "edfbd22a3d088fc2f5d7c79b8c9c732df6dc878a60f0a80be0f92a3c7a634404"
SELECTOR = "research/src/selector.mjs"
NET_GUARD = "research/tools/d03/guard/node-netguard.cjs"
PREPARE = "research/tools/b7-view-prepare.mjs"
NEIGHBOR = "research/tools/b7-lookup-guard.mjs"
CONTEXT = "research/tools/b7-number-context.mjs"
SCRIPTS = (SELECTOR, NET_GUARD, PREPARE, NEIGHBOR, CONTEXT,
           "research/src/mcp-view-comparison-client.mjs", "research/src/env.mjs",
           "research/package.json", "research/package-lock.json")
HISTORICAL = {
    "178": "b7-original-requery",
    "182": "b7-lookup-guard/corpus",
    "183": "b7-table-column/corpus",
    "184": "b7-number-context/corpus",
}
VERSIONS = {"node": "v24.18.0", "sharp": "0.35.4", "vips": "8.18.6", "tesseract": "5.1.1"}
PAGE_IDS = tuple(f"p{i:02}" for i in range(1, 25))
SITES = ("ASPEN", "BIRCH", "CEDAR", "ELM", "MAPLE", "PINE")
SIZE = (960, 880)
BROAD = {"What is the total number of units?", "Which site has the maximum units?"}
WINDOWS = os.name == "nt"

# The historical MCP launcher deliberately drops inherited options. Extend only
# the environment of its pinned Node child so that the same offline guard runs.
CHILD_GUARD = """
const childProcess = require("node:child_process");
const { syncBuiltinESMExports } = require("node:module");
const spawn = childProcess.spawn;
childProcess.spawn = function (command, args, options) {
  if (command !== process.execPath || !options?.env?.TCO_ALLOWED_ROOTS) {
    throw new Error("unexpected child process during B7 offline replay");
  }
  return spawn.call(this, command, args, {
    ...options,
    env: {
      ...options.env,
      NODE_OPTIONS: process.env.B7_PRODUCT_GUARD,
      D03_NET_LOG: process.env.D03_NET_LOG,
      D03_STEP: "product",
    },
  });
};
syncBuiltinESMExports();
"""


class ReplayError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ReplayError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def regular(path):
    require(path.is_file() and not path.is_symlink(), f"expected regular file: {path}")
    return path.read_bytes()


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON keys")
    return result


def parse(data):
    return json.loads(data, object_pairs_hook=unique_object)


def encode(data):
    return (json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def run(args, *, cwd, env, timeout=60, data=None):
    options = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
               if WINDOWS else {"start_new_session": True})
    child = subprocess.Popen(
        [str(value) for value in args], cwd=cwd, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
        **options,
    )
    try:
        stdout, stderr = child.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        if WINDOWS:
            try:
                subprocess.run(
                    ["taskkill.exe", "/PID", str(child.pid), "/T", "/F"],
                    capture_output=True, check=False, timeout=10,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            finally:
                child.kill()
        else:
            os.killpg(child.pid, signal.SIGKILL)
        child.communicate(timeout=10)
        raise ReplayError(f"{Path(args[0]).name}: deadline exceeded ({timeout}s)") from exc
    return child.returncode, stdout, stderr


def checked(args, *, label, cwd, env, timeout=60, data=None):
    status, stdout, stderr = run(args, cwd=cwd, env=env, timeout=timeout, data=data)
    if status:
        detail = stderr.decode("utf-8", errors="replace").strip()[-2000:]
        raise ReplayError(f"{label}: exit {status} {detail}")
    return stdout


def system_env():
    keep = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"}
    return {key: value for key, value in os.environ.items() if key.upper() in keep}


def git_environment():
    return {**system_env(), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"}


def git(baseline, *args, data=None):
    return checked(
        ["git", "-c", f"safe.directory={baseline.as_posix()}", "-c",
         "core.autocrlf=true" if WINDOWS else "core.autocrlf=false", *args],
        label=f"baseline git {args[0]}", cwd=baseline, env=git_environment(), data=data,
    )


def verify_baseline(baseline):
    require(Path(os.fsdecode(git(baseline, "rev-parse", "--show-toplevel").strip())).resolve() == baseline,
            "baseline path must be the checkout root")
    require(git(baseline, "rev-parse", "HEAD").decode().strip() == BASELINE,
            f"baseline HEAD must be {BASELINE}")
    require(not git(baseline, "status", "--porcelain=v1", "--untracked-files=all").strip(),
            "baseline checkout has tracked or untracked changes")


def git_blobs(baseline, specifiers):
    request = "".join(f"{specifier}\n" for specifier in specifiers).encode()
    output = io.BytesIO(git(baseline, "cat-file", "--batch", data=request))
    blobs = {}
    for specifier in specifiers:
        header = output.readline().split()
        require(len(header) == 3 and header[1] == b"blob", f"missing Git blob: {specifier}")
        size = int(header[2])
        blobs[specifier] = output.read(size)
        require(len(blobs[specifier]) == size and output.read(1) == b"\n",
                f"truncated Git blob: {specifier}")
    require(not output.read(1), "unexpected extra Git cat-file output")
    return blobs


def roster(rows, key, label):
    require(isinstance(rows, list) and len(rows) == len(PAGE_IDS), f"{label}: expected 24 pages")
    by_page = {row[key]: row for row in rows}
    require(set(by_page) == set(PAGE_IDS), f"{label}: missing or duplicate page IDs")
    return by_page


def quantity_vector(rows, label):
    require(isinstance(rows, list) and len(rows) == 6, f"{label}: expected six table rows")
    values = {}
    for row in rows:
        site = row["site"].strip(" \t\r\n\v\f").upper()
        require(site in SITES and site not in values, f"{label}: invalid or repeated site")
        require(type(row["units"]) is int, f"{label}: noninteger units")
        values[site] = row["units"]
    return tuple(values[site] for site in SITES)


def load_rgb(data, label):
    with Image.open(io.BytesIO(data)) as image:
        require(image.size == SIZE and image.mode == "RGB" and image.format == "PNG"
                and data[24:26] == bytes((8, 2)) and getattr(image, "n_frames", 1) == 1,
                f"{label}: expected single 960×880 8-bit RGB PNG")
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        return image.copy()


def identity(data, image, vector):
    return {"pngSha256": sha(data), "rgbSha256": sha(image.tobytes()), "siteUnits": vector}


def verify_ink(image, box, label):
    require(isinstance(box, list) and len(box) == 4 and all(type(n) is int for n in box),
            f"{label}: expected an integer half-open rectangle")
    left, top, right, bottom = box
    require(0 < left < right < SIZE[0] and 0 < top < bottom < SIZE[1],
            f"{label}: rectangle lacks a one-pixel exterior perimeter")
    # A flat exterior ring establishes the local background, including corners.
    # Detect a one-channel difference of one byte so visible antialiasing counts.
    padded = image.crop((left - 1, top - 1, right + 1, bottom + 1))
    background = Image.new("RGB", padded.size, padded.getpixel((0, 0)))
    difference = ImageChops.difference(padded, background)
    require(difference.getbbox() == (1, 1, right - left + 1, bottom - top + 1),
            f"{label}: RGB ink bounds or surrounding background do not match rectangle")


def verify_notes(image, gold, page_id, vector):
    business = gold["class"] == "business"
    annotation = gold["annotation"]
    notes = gold["noteWords"]
    require(gold["annotationKind"] == ("header" if business else "row")
            and isinstance(annotation, str) and isinstance(notes, list)
            and len(notes) >= 3 and len(notes) == len(annotation.split()),
            f"{page_id}: invalid annotation or missing note words")
    tokens = annotation.split()
    boxes = [("siteBox", gold["siteBox"]), ("unitsBox", gold["unitsBox"])]
    unit, unit_box = gold["unitText"], gold["unitBox"]
    if gold["qualified"]:
        require(isinstance(unit, str) and len(unit.split()) == 1, f"{page_id}: invalid unit text")
        boxes.append(("unitBox", unit_box))
    else:
        require(unit is None and unit_box is None, f"{page_id}: unexpected unit fields")
    for index, (token, note) in enumerate(zip(tokens, notes, strict=True), 1):
        require(note["text"] == token, f"{page_id}: incorrect annotation word at ordinal {index}")
        boxes.append((f"note word {index}", note["box"]))
    header_site, header_number, header_number_box = (
        gold[key] for key in ("headerSiteBox", "headerNumber", "headerNumberBox")
    )
    if business:
        require(type(header_number) is int and 101 <= header_number <= 989 and header_number not in vector,
                f"{page_id}: invalid business header number")
        number_positions = [i for i, token in enumerate(tokens) if token == str(header_number)]
        shared_positions = [i for i, note in enumerate(notes) if note["box"] == header_number_box]
        require(len(number_positions) == 1 and 0 < number_positions[0] < len(tokens) - 1
                and shared_positions == number_positions,
                f"{page_id}: header number does not share exactly its annotation word's rectangle")
        boxes.append(("headerSiteBox", header_site))
    else:
        require(header_site is None and header_number is None and header_number_box is None,
                f"{page_id}: unexpected business header fields")
    for name, box in boxes:
        verify_ink(image, box, f"{page_id} {name}")
    note_boxes = [note["box"] for note in notes]
    preceding = header_site if business else (unit_box if gold["qualified"] else gold["unitsBox"])
    require(all(left[2] <= right[0] for left, right in zip([preceding, *note_boxes], note_boxes)),
            f"{page_id}: annotation word rectangles are out of reading order")
    require(gold["noteBox"] == [min(box[0] for box in note_boxes), min(box[1] for box in note_boxes),
                                max(box[2] for box in note_boxes), max(box[3] for box in note_boxes)],
            f"{page_id}: annotation bounds disagree with its word rectangles")
    for index, (name, (left, top, right, bottom)) in enumerate(boxes):
        for other, (x1, y1, x2, y2) in boxes[index + 1:]:
            require(max(left, x1) >= min(right, x2) or max(top, y1) >= min(bottom, y2),
                    f"{page_id}: overlapping {name} and {other}")


def expected_files(directory, names):
    require(directory.is_dir() and not directory.is_symlink()
            and not (WINDOWS and directory.is_junction()), f"expected physical directory: {directory}")
    require({path.name for path in directory.iterdir()} == set(names),
            f"unexpected directory roster: {directory}")


def load_holdout(corpus):
    public = corpus / "public"
    expected_files(public, {"manifest.json", "images"})
    expected_files(public / "images", {f"{page}.png" for page in PAGE_IDS})
    sources = {"manifest.json": regular(public / "manifest.json")}
    gold_bytes = regular(corpus / "gold.json")
    manifest, gold = parse(sources["manifest.json"]), parse(gold_bytes)
    require(set(manifest) == {"pages", "pins", "schema"} and type(manifest["schema"]) is int
            and manifest["schema"] == 1 and manifest["pins"] == PINS and sha(gold_bytes) != sha(sources["manifest.json"]),
            "invalid public manifest schema or pins")
    require(gold["seed"] == 20261204 and gold["fontSha256"] == FONT_SHA, "invalid gold authoring pins")
    pages = roster(manifest["pages"], "id", "public manifest")
    annotations = roster(gold["pages"], "pageId", "gold")
    cells, qualifications, identities = Counter(), Counter(), {}
    for number, page_id in enumerate(PAGE_IDS, 1):
        page, annotation = pages[page_id], annotations[page_id]
        file, lookup, broad = f"images/{page_id}.png", f"q{2 * number - 1:03}", f"q{2 * number:03}"
        require(set(page) == {"id", "file", "sha256", "width", "height", "questions"}
                and (page["width"], page["height"]) == SIZE and page["file"] == file,
                f"{page_id}: invalid public page fields")
        questions = page["questions"]
        require(isinstance(questions, list) and len(questions) == 2
                and all(set(question) == {"id", "text"} for question in questions),
                f"{page_id}: invalid question schema")
        queries = {question["id"]: question["text"] for question in questions}
        site, units, page_class, layout, qualified = (
            annotation[key] for key in ("site", "units", "class", "layout", "qualified")
        )
        require(annotation["id"] == lookup and annotation["totalQid"] == broad
                and site in SITES and set(queries) == {lookup, broad}
                and queries[lookup] == f"How many units are listed for {site}?" and queries[broad] in BROAD,
                f"{page_id}: lookup/broad question or gold join mismatch")
        require(type(qualified) is bool and page_class in ("business", "quantity")
                and (page_class == "quantity" or not qualified) and isinstance(layout, str) and layout.strip(),
                f"{page_id}: invalid class, qualification or layout")
        vector = quantity_vector(annotation["rows"], page_id)
        require(all(101 <= value <= 989 for value in vector) and len(set(vector)) == 6
                and type(units) is int and units == vector[SITES.index(site)]
                and type(annotation["total"]) is int and annotation["total"] == sum(vector),
                f"{page_id}: gold quantities mismatch")
        sources[file] = data = regular(public / file)
        require(page["sha256"] == annotation["sourceSha256"] == sha(data), f"{page_id}: source SHA-256 mismatch")
        image = load_rgb(data, page_id)
        verify_notes(image, annotation, page_id, vector)
        identities[page_id] = identity(data, image, vector)
        cells[layout, page_class, site] += 1
        if qualified:
            qualifications[layout] += 1
    layouts = {layout for layout, _, _ in cells}
    require(len(layouts) == 2 and len(cells) == 24 and all(count == 1 for count in cells.values())
            and all(qualifications[layout] == 3 for layout in layouts), "holdout assignment is not balanced")
    return sources, sha(gold_bytes), identities


def historical_identities(baseline):
    files = ("manifest.json", "ledger-gold.json", *(f"images/{page}.png" for page in PAGE_IDS))
    prefixes = {pr: f"{BASELINE}:research/results/{path}" for pr, path in HISTORICAL.items()}
    blobs = git_blobs(baseline, [f"{prefix}/{file}" for prefix in prefixes.values() for file in files])
    prior = {}
    for pr, prefix in prefixes.items():
        manifest, gold = (parse(blobs[f"{prefix}/{file}"]) for file in files[:2])
        pages = roster(manifest["pages"], "id", f"#{pr} manifest")
        annotations = roster(gold["pages"], "id", f"#{pr} gold")
        for page in PAGE_IDS:
            file = f"images/{page}.png"
            data = blobs[f"{prefix}/{file}"]
            label = f"#{pr}/{page}"
            digest = sha(data)
            require(pages[page]["file"] == file and pages[page]["sha256"] == digest
                    and annotations[page].get("sourceSha256", digest) == digest,
                    f"{label}: historical source mismatch")
            vector = quantity_vector(annotations[page]["rows"], label)
            prior[label] = identity(data, load_rgb(data, label), vector)
    return prior


def verify_freshness(prior, fresh):
    require(len(prior) == 96 and len(fresh) == 24, "incorrect freshness rosters")
    for key in ("pngSha256", "rgbSha256", "siteUnits"):
        known = {entry[key]: label for label, entry in prior.items()}
        for page, entry in fresh.items():
            previous = known.get(entry[key])
            require(previous is None, f"freshness collision for {page} against {previous}: {key}")
            known[entry[key]] = page


def stage_files(root, files):
    for file, data in files.items():
        path = root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def inventory(root):
    return {path.relative_to(root).as_posix(): file_sha(path)
            for path in sorted(root.rglob("*")) if path.is_file()}


def npm_command(node):
    if WINDOWS:
        # Use the adjacent JS entry point so cmd.exe cannot reinterpret paths.
        cli = node.parent / "node_modules/npm/bin/npm-cli.js"
        require(cli.is_file(), "npm CLI missing beside node.exe")
        return [node, cli]
    npm = shutil.which("npm")
    require(npm, "npm was not found")
    return [npm]


def install_runtime(scratch, baseline, language, cache):
    spec = [f"{BASELINE}:{file}" for file in SCRIPTS]
    blobs = git_blobs(baseline, [*spec, f"{PRODUCT}:{BUNDLE}"])
    scripts = {file: blobs[f"{BASELINE}:{file}"] for file in SCRIPTS}
    bundle = blobs[f"{PRODUCT}:{BUNDLE}"]
    require(sha(bundle) == PINS["bundleSha256"], "product Git blob SHA-256 mismatch")
    require(sha(scripts[SELECTOR]) == PINS["selectorSha256"], "selector Git blob SHA-256 mismatch")
    stage_files(scratch, {**scripts, BUNDLE: bundle, f"language/{LANGUAGE}": language,
                          "child-offline.cjs": CHILD_GUARD.encode()})
    for directory in ("home", "tmp"):
        (scratch / directory).mkdir()
    user_npmrc, global_npmrc = scratch / "user.npmrc", scratch / "global.npmrc"
    user_npmrc.touch()
    global_npmrc.touch()
    env = {**system_env(), "HOME": str(scratch / "home"), "USERPROFILE": str(scratch / "home"),
           **{key: str(scratch / "tmp") for key in ("TEMP", "TMP", "TMPDIR")}}
    node_name = shutil.which("node")
    require(node_name, "Node.js was not found")
    node = Path(node_name).resolve()
    npm = npm_command(node)
    guard = scratch / NET_GUARD
    options = f'--require="{guard.as_posix()}"'
    npm_env = {**env, "NODE_OPTIONS": options, "D03_NET_LOG": str(scratch / "npm-network.jsonl"),
               "D03_STEP": "npm"}
    research = scratch / "research"
    npm_version = checked([*npm, "--version"], label="npm version", cwd=research, env=npm_env).decode().strip()
    checked(
        [*npm, "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund", "--logs-max=0",
         "--update-notifier=false", "--include=optional", "--userconfig", user_npmrc, "--globalconfig", global_npmrc,
         "--cache", cache],
        label="locked offline npm install", cwd=research, env=npm_env, timeout=180,
    )
    script = ("const s=require('sharp'); console.log(JSON.stringify({node:process.version,"
              "sharp:s.versions.sharp,vips:s.versions.vips,tesseract:require('tesseract.js/package.json').version}));")
    versions = parse(checked([node, "-e", script], label="runtime versions", cwd=research, env=npm_env))
    require(versions == VERSIONS, f"unexpected historical runtime versions: {versions}")
    check_network(scratch / "npm-network.jsonl", {"npm"})
    runtime = {
        "version": {**versions, "npm": npm_version, "python": sys.version.split()[0], "pillow": PIL.__version__},
        "platform": {"system": platform.system(), "architecture": platform.machine()},
        "nodeExecutableSha256": file_sha(node),
        "scripts": {file: sha(data) for file, data in scripts.items()},
        "offlineChildPreloadSha256": sha(CHILD_GUARD.encode()),
        "installed": inventory(research / "node_modules"),
        "install": "npm ci --offline --ignore-scripts --include=optional --no-audit --no-fund",
    }
    return node, env, options, runtime


def check_network(log, required):
    records = [parse(line) for line in regular(log).splitlines()]
    require(all(event["event"] == "guard" for event in records),
            f"blocked network attempt during {', '.join(sorted(required))}")
    require(required <= {event["step"] for event in records}, "offline guard was not loaded for every expected process")
    return len(records)


def run_pipeline(scratch, out, sources, seal, node, env, options):
    public = scratch / "public"
    stage_files(public, sources)
    require(inventory(public) == {file: sha(data) for file, data in sources.items()}, "public staging mismatch")
    prepared = out / "prepared"
    neighbor, context = out / "neighbor.jsonl", out / "context.jsonl"
    stages = (
        ("prepare", [scratch / PREPARE, "--manifest", public / "manifest.json",
                     "--freeze-sha", seal["manifestSha256"], "--source-root", public,
                     "--bundle", scratch / BUNDLE, "--lang-dir", scratch / "language", "--out", prepared], 900),
        ("neighbor", [scratch / NEIGHBOR, "--views", prepared / "views.jsonl", "--image-root", prepared,
                      "--lang-dir", scratch / "language", "--out", neighbor], 900),
        ("context", [scratch / CONTEXT, "--trace", neighbor, "--out", context], 60),
    )
    metadata = {
        "sealSha256": sha(encode(seal)), "runtimeVersions": seal["runtime"]["version"], "stages": {},
        "network": "Node offline guard with public-only product allowed root",
    }
    try:
        for name, args, timeout in stages:
            log = scratch / f"{name}-network.jsonl"
            stage = metadata["stages"][name] = {"deadlineSeconds": timeout}
            preload = ""
            expected = {name}
            if name == "prepare":
                preload = f' --require="{(scratch / "child-offline.cjs").as_posix()}"'
                expected.add("product")
            process_env = {**env, "NODE_OPTIONS": options + preload, "B7_PRODUCT_GUARD": options,
                           "D03_NET_LOG": str(log), "D03_STEP": name}
            code, stdout, stderr = run([node, *args], cwd=scratch, env=process_env, timeout=timeout)
            stage.update(exitCode=code, stdout=stdout.decode("utf-8", errors="replace").strip(),
                         stderr=stderr.decode("utf-8", errors="replace").strip())
            stage["guardInitializations"] = check_network(log, expected if code == 0 else {name})
            require(code == 0, f"{name} exited {code}, see metadata.json and any partial output")
        metadata["complete"] = True
    except (OSError, ReplayError, subprocess.SubprocessError) as exc:
        metadata.update(complete=False, failure=str(exc))
        raise
    finally:
        metadata["outputSha256"] = inventory(out)
        (out / "metadata.json").write_bytes(encode(metadata))


def default_cache():
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "npm-cache"
    return Path.home() / ".npm"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("baseline", "corpus", "lang-dir", "out"):
        parser.add_argument(f"--{flag}", required=True, type=Path)
    parser.add_argument("--npm-cache", type=Path, default=default_cache(), help="prepopulated local npm cache")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--seal-only", action="store_true", help="validate and write seal.json without OCR")
    mode.add_argument("--seal", type=Path, help="verify a prior seal.json before starting OCR")
    args = parser.parse_args()

    try:
        require(sys.version_info[:2] == (3, 12) and PIL.__version__ == "12.3.0",
                "expected Python 3.12 and Pillow 12.3.0")
        baseline, corpus, out = (path.resolve() for path in (args.baseline, args.corpus, args.out))
        require(not out.exists() and not args.out.is_symlink() and out.parent.is_dir(),
                "output directory must be new and its parent must exist")
        require(not out.is_relative_to(corpus) and not out.is_relative_to(baseline),
                "output directory must be outside the corpus and baseline")
        prior_seal = regular(args.seal) if args.seal else None
        verify_baseline(baseline)
        sources, gold_sha, fresh = load_holdout(corpus)
        prior = historical_identities(baseline)
        verify_freshness(prior, fresh)
        language = regular(args.lang_dir / LANGUAGE)
        require(sha(language) == PINS["langSha256"], "local language SHA-256 mismatch")
        with tempfile.TemporaryDirectory(prefix="b7-replay-", dir=out.parent) as temp:
            scratch = Path(temp)
            node, env, options, runtime = install_runtime(scratch, baseline, language, args.npm_cache.resolve())
            seal = {
                "schema": 1, "baseline": BASELINE, "product": PRODUCT, "pins": PINS, "runtime": runtime,
                "manifestSha256": sha(sources["manifest.json"]), "goldSha256": gold_sha, "pages": fresh,
                "historical": {"count": len(prior), "prs": list(HISTORICAL), "identitySha256": sha(encode(prior))},
                "runnerSha256CanonicalLf": sha(Path(__file__).read_bytes().replace(b"\r\n", b"\n")),
                "inkCheck": "nonbackground RGB with a one-pixel ring",
            }
            seal_bytes = encode(seal)
            if prior_seal is not None:
                require(prior_seal == seal_bytes, "preregistered seal differs from current corpus, runner or runtime")
            out.mkdir()
            if args.seal_only:
                (out / "seal.json").write_bytes(seal_bytes)
            else:
                run_pipeline(scratch, out, sources, seal, node, env, options)
        return 0
    except (ReplayError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"B7 replay: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
