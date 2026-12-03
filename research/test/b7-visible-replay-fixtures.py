"""Offline fixtures for verification of the frozen B7 OCR replay inputs."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


spec = importlib.util.spec_from_file_location(
    "b7_replay", Path(__file__).resolve().parents[1] / "tools/b7-visible-replay.py"
)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_file(directory, name, data):
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha(data)


PSM = "tesseract.js/src/constants/PSM.js"
WORKER = "tesseract.js/src/worker-script/index.js"
CORE = "tesseract.js-core/tesseract-core-simd-lstm.js"
GIT_FILES = (
    "research/tools/b7-lookup-guard.mjs",
    "research/tools/b7-number-context.mjs",
    "research/package-lock.json",
    "package-lock.json",
)


class ReplayInputsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bundle = self.root / "bundle"
        self.lang = self.root / "lang"
        self.modules = self.root / "research/node_modules"
        self.node = "v24.18.0"

        image = "images/example.png"
        pixels = write_file(self.bundle, image, b"synthetic image bytes")
        trials = [{"file": image, "sha256": pixels}]
        manifest = json.dumps({"trials": trials}).encode() + b"\n"
        manifest_sha = write_file(self.bundle, "manifest.json", manifest)
        language_sha = write_file(self.lang, "eng.traineddata", b"synthetic English data")

        worker_sha = write_file(self.modules, WORKER, b"// worker\n")
        psm_sha = write_file(self.modules, PSM, b"// page segmentation modes\n")
        core_sha = write_file(self.modules, CORE, b"// SIMD LSTM core\n")
        assets = {PSM: psm_sha, WORKER: worker_sha}
        self.runtime = {CORE: core_sha, WORKER: worker_sha}
        for package in ("tesseract.js", "tesseract.js-core"):
            name = f"{package}/package.json"
            data = json.dumps({"name": package, "version": "5.1.1"}).encode()
            assets[name] = self.runtime[name] = write_file(self.modules, name, data)

        self.freeze = {
            "versions": {"node": self.node, "tesseract": "5.1.1", "core": "5.1.1"},
            "manifestSha256": manifest_sha,
            "sealedFileSha256": {"manifest.json": manifest_sha, image: pixels},
            "langSha256": language_sha,
            "assets": assets,
            "codeGitLf": {name: write_file(self.root, name, b"first\nsecond\n") for name in GIT_FILES},
        }

    def verify(self):
        return replay.verify_inputs(
            self.root, self.bundle, self.lang, self.freeze, self.runtime, self.node
        )

    def test_frozen_inputs_pass(self):
        self.assertIsNone(self.verify())

    def test_changed_inputs_fail(self):
        paths = [
            self.modules / PSM,  # Recorded only in the pre-run freeze.
            self.modules / CORE,  # Recorded only in the official run's runtime inventory.
            self.modules / WORKER,
            self.lang / "eng.traineddata",
            self.bundle / "images/example.png",
            self.bundle / "manifest.json",
            *(self.root / name for name in GIT_FILES),
        ]
        for path in paths:
            with self.subTest(path=path.relative_to(self.root)):
                original = path.read_bytes()
                path.write_bytes(original + b"!")
                try:
                    with self.assertRaises(ValueError):
                        self.verify()
                finally:
                    path.write_bytes(original)

    def test_missing_runtime_and_language_files_fail(self):
        for path in (self.modules / PSM, self.modules / CORE, self.lang / "eng.traineddata"):
            with self.subTest(path=path.relative_to(self.root)):
                original = path.read_bytes()
                path.unlink()
                try:
                    with self.assertRaises(OSError):
                        self.verify()
                finally:
                    path.write_bytes(original)

    def test_node_version_must_match(self):
        self.node = "v24.18.1"
        with self.assertRaises(ValueError):
            self.verify()

    def test_manifest_must_match_both_recorded_digests(self):
        self.freeze["manifestSha256"] = sha(b"other manifest")
        with self.assertRaises(ValueError):
            self.verify()

    def test_overlapping_runtime_assets_must_match_both_inventories(self):
        for name, inventory in (("freeze", self.freeze["assets"]), ("official run", self.runtime)):
            with self.subTest(inventory=name):
                original = inventory[WORKER]
                inventory[WORKER] = sha(b"other worker")
                try:
                    with self.assertRaises(ValueError):
                        self.verify()
                finally:
                    inventory[WORKER] = original

    def test_git_checkout_crlf_matches_both_policies_and_locks(self):
        for name in GIT_FILES:
            path = self.root / name
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertIsNone(self.verify())

    def test_installed_assets_require_exact_line_endings(self):
        path = self.modules / PSM
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        with self.assertRaises(ValueError):
            self.verify()

    def test_extra_bundle_image_fails(self):
        write_file(self.bundle, "images/unsealed.png", b"extra image")
        with self.assertRaises(ValueError):
            self.verify()

    def test_unrecorded_core_variant_fails(self):
        write_file(self.modules, "tesseract.js-core/tesseract-core-unknown.js", b"extra core")
        with self.assertRaises(ValueError):
            self.verify()


if __name__ == "__main__":
    unittest.main()
