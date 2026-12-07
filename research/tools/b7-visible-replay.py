"""Verify the original B7 seal and local runtime before starting the public OCR replay."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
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
# Supplemental release trees derived from the sealed research lock.
PACKAGE_TREES_SHA = "7e3d34cce984fe77befeb759289c33241a75523242f812930302f27b589d60f4"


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


# Use the same Node binary and resolution directory as the OCR runner.
NODE_PROBE = """
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { readFileSync } from 'node:fs';
const req = createRequire(process.argv[1]);
const library = req.resolve('tesseract.js/package.json');
const core = createRequire(library).resolve('tesseract.js-core/package.json');
const sharp = fileURLToPath(import.meta.resolve('sharp'));
let libc = '';
if (process.platform === 'linux' && process.arch !== 'wasm32') {
  process.report.excludeEnv = true;
  const {header, sharedObjects} = process.report.getReport();
  if (header.glibcVersionRuntime) libc = 'glibc';
  else if (sharedObjects?.some(p => p.includes('ld-musl-') || p.includes('libc.musl-'))) libc = 'musl';
  if (!libc) {
    try {
      const ldd = readFileSync('/usr/bin/ldd', 'utf8');
      if (ldd.includes('musl')) libc = 'musl';
      else if (ldd.includes('GNU C Library') || ldd.includes('GLIBC')) libc = 'glibc';
    } catch (e) { if (e.code !== 'ENOENT') throw e; }
  }
  if (!libc) throw new Error('cannot establish the B7 sharp libc family');
}
// Check npm's optional binary locations without loading a binding.
const fromSharp = createRequire(sharp);
const resolvedOptional = [];
for (const name of JSON.parse(process.argv[2])) {
  const entry = name.startsWith('@img/sharp-libvips-') ? '/package' : '/sharp.node';
  try { resolvedOptional.push([name, fromSharp.resolve(name + entry)]); }
  catch (e) {
    if (e.code !== 'MODULE_NOT_FOUND' && e.code !== 'ERR_PACKAGE_PATH_NOT_EXPORTED') throw e;
  }
}
console.log(JSON.stringify([process.version, process.platform, process.arch, libc, library, core, sharp, resolvedOptional]));
"""


def main(argv=None):
    verify_packages = runpy.run_path(str(Path(__file__).with_name("b7_runtime_packages.py")))["verify_packages"]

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
        supplement = json.loads(checked_bytes(root / RESULTS / "replay-package-trees.json", PACKAGE_TREES_SHA))
        optional_names = [name for name in supplement["packages"] if name.startswith("@img/sharp-")]
        probe = subprocess.run(
            [node, "--input-type=module", "-e", NODE_PROBE, str(runner), json.dumps(optional_names)],
            cwd=runner.parent, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if probe.returncode:
            cause = next((line for line in probe.stderr.splitlines() if line.startswith(("Error:", "Error ["))),
                         f"Node exited with status {probe.returncode}")
            raise ValueError(f"{cause}. Check Node and run npm ci --prefix research --ignore-scripts --include=optional")
        version, platform, arch, libc, library, core, sharp, optional_paths = json.loads(probe.stdout)
        modules = root / "research/node_modules"
        for actual, local in ((library, "tesseract.js/package.json"), (core, "tesseract.js-core/package.json"),
                              (sharp, "sharp/dist/index.mjs")):
            if Path(actual) != modules / local:
                raise ValueError(f"unexpected installed package location: {actual}")
        for name, path in optional_paths:
            if not Path(path).is_relative_to(modules / name):
                raise ValueError(f"unexpected location for {name}: {path}")
        verify_inputs(root, args.bundle, args.lang_dir, freeze, runtime, version)
        lock_name = "research/package-lock.json"
        if supplement["lockSha256"] != freeze["codeGitLf"][lock_name]:
            raise ValueError("supplement must match the frozen research lock")
        locked = json.loads(checked_bytes(root / lock_name, supplement["lockSha256"], git_lf=True))
        verify_packages(modules, locked["packages"], supplement["packages"], platform, arch, libc)
        return subprocess.run([node, str(runner), "--bundle", str(args.bundle.absolute()),
                               "--lang-dir", str(args.lang_dir.absolute()), "--out", str(args.out.absolute())],
                              cwd=root, env=env).returncode
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"b7-visible-replay: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
