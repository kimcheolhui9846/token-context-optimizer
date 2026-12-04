"""Verify the original B7 seal and local runtime before starting the public OCR replay."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


RESULTS = Path("research/results/b7-visible-quantity")
RUNNER = Path("research/tools/b7-visible-ocr.mjs")
# freeze.json is from seal commit c0895b7. runtime-files.json
# contains the module hashes recorded identically by both original OCR runs.
FREEZE_SHA = "5f331b3f1aa0ed080bfe28732a37f376a20d5fe48bcd7a9f93d7d41b172c9b74"
# Pin the runner with the late-initialization cleanup fix.
RUNNER_LF_SHA = "d2499e5e182bfcd2581a9a3ce2c74943c0adf160a1fd735e17cb352af0b4dc32"
RUNTIME_SHA = "748c12ffc67dfbef390498f4b72552ed5cb600d3d97758c95adc3b9f58e734b2"


def checked_bytes(path, expected, *, git_lf=False):
    data = path.read_bytes()
    if git_lf:
        data = data.replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")
    return data


def verify_inputs(root: Path, bundle: Path, lang_dir: Path, freeze: dict,
                  runtime_files: dict, node_version: str) -> None:
    if node_version != freeze["versions"]["node"]:
        raise ValueError(f"expected Node {freeze['versions']['node']}, found {node_version}")

    if {p.name for p in bundle.iterdir()} != {"manifest.json", "images"}:
        raise ValueError("expected only manifest.json and images/ in the sealed bundle")
    images = bundle / "images"
    if images.is_symlink() or images.is_junction():
        raise ValueError("sealed images directory is a link")
    files = [bundle / "manifest.json", *images.iterdir()]
    sealed = freeze["sealedFileSha256"]
    if {p.relative_to(bundle).as_posix() for p in files} != set(sealed):
        raise ValueError("delivered files differ from sealed file list")
    if sealed["manifest.json"] != freeze["manifestSha256"]:
        raise ValueError("inconsistent frozen manifest SHA-256")
    for path in files:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"expected a regular sealed file: {path}")
        checked_bytes(path, sealed[path.relative_to(bundle).as_posix()])
    checked_bytes(lang_dir / "eng.traineddata", freeze["langSha256"])

    for name, digest in freeze["codeGitLf"].items():
        checked_bytes(root / name, digest, git_lf=True)
    modules = root / "research/node_modules"
    assets = freeze["assets"]
    for name, digest in (assets | runtime_files).items():
        if assets.get(name, digest) != digest:
            raise ValueError(f"conflicting runtime pins: {name}")
        checked_bytes(modules / name, digest)
    # The original runner inventories these directories before choosing a core.
    for pattern in ("tesseract.js-core/tesseract-core*.js", "tesseract.js-core/tesseract-core*.wasm",
                    "tesseract.js/src/worker-script/**/*.js", "tesseract.js/src/worker/node/**/*.js"):
        for path in modules.glob(pattern):
            if path.relative_to(modules).as_posix() not in runtime_files:
                raise ValueError(f"unregistered runtime asset: {path}")


# Resolve as the runner does, without importing installed package code.
NODE_PROBE = """
const {createRequire} = require('node:module');
const library = createRequire(process.argv[1]).resolve('tesseract.js/package.json');
const core = createRequire(library).resolve('tesseract.js-core/package.json');
console.log(JSON.stringify([process.version, library, core]));
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--bundle", "--lang-dir", "--out"):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    runner = root / RUNNER
    try:
        freeze = json.loads(checked_bytes(root / RESULTS / "freeze.json", FREEZE_SHA))
        runtime = json.loads(checked_bytes(root / RESULTS / "runtime-files.json", RUNTIME_SHA))
        checked_bytes(runner, RUNNER_LF_SHA, git_lf=True)
        allowed = {"PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "TMPDIR"}
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        env["OMP_THREAD_LIMIT"] = "1"
        node = shutil.which("node")
        if node is None:
            raise ValueError("node executable not found")
        probe = subprocess.check_output([node, "-e", NODE_PROBE, str(runner)], cwd=root, env=env)
        version, library, core = json.loads(probe)
        for name, path in (("tesseract.js", library), ("tesseract.js-core", core)):
            if Path(path) != (root / "research/node_modules" / name / "package.json").resolve():
                raise ValueError(f"unexpected installed package location: {path}")
        verify_inputs(root, args.bundle, args.lang_dir, freeze, runtime, version)
        return subprocess.run([node, str(runner), "--bundle", str(args.bundle.absolute()),
                               "--lang-dir", str(args.lang_dir.absolute()), "--out", str(args.out.absolute())],
                              cwd=root, env=env).returncode
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"b7-visible-replay: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
