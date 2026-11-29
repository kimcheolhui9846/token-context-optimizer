"""Paired manuscript/appendix edition: pinned identities, builder refusals and offline verification."""
import contextlib
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import build_package
import d03_editions as editions
import d03_repro

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
# The earlier reader tooling that supports the 2026-11-29 base but not the pair.
OLD_TOOLS = "82e8d380b5f25f39a4ea1beed2c11e755f6de557"
OTHER_SOURCE = "a768783cd894f9ab2b715de7d28707b59da279bf"
PINNED_TOOL_FILES = [
    "research/tools/d03/" + name for name in (
        "d03_editions.py", "d03_repro.py", "d03_checks.py", "d03_delivery.py", "d03_reader_view.py",
        "interpretation-manuscript.txt", "requirements.txt", "requirements-win-cp312.lock")
] + ["docs/research/d03-reproduction-guide.md", "docs/research/d03-reproduction-rules.md"]


def git(repo, *args, data=None):
    return subprocess.run(["git", *args], cwd=repo, input=data, capture_output=True, check=True).stdout


def build(repo, source, tools, out):
    return subprocess.run([sys.executable, "-B", str(HERE / "build_package.py"), "--repo", str(repo),
                           "--commit", source, "--tools-commit", tools, "--out", str(out)],
                          capture_output=True, text=True)


def reader(pkg, *args):
    return subprocess.run([sys.executable, "-B", str(pkg / "tools/d03_repro.py"), *args, "--package", str(pkg)],
                          capture_output=True, text=True, encoding="utf-8")


class PairedEdition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.tmp = Path(holder.name)
        # A disposable repository pins the working-tree tools; existing objects are read-only.
        cls.repo = cls.tmp / "fixture"
        cls.repo.mkdir()
        git(cls.repo, "init", "-q")
        objects = git(ROOT, "rev-parse", "--path-format=absolute", "--git-path", "objects").strip()
        (cls.repo / ".git/objects/info/alternates").write_bytes(objects + b"\n")
        head = git(ROOT, "rev-parse", "HEAD").decode().strip()
        git(cls.repo, "read-tree", head)
        for path in PINNED_TOOL_FILES:
            data = (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
            blob = git(cls.repo, "hash-object", "-w", "--stdin", data=data).decode().strip()
            git(cls.repo, "update-index", "--add", "--cacheinfo", "100644", blob, path)
        tree = git(cls.repo, "write-tree").decode().strip()
        cls.tools = git(cls.repo, "-c", "user.name=D03 Fixture", "-c", "user.email=d03@example.invalid",
                        "commit-tree", tree, "-p", head, data=b"local D03 fixture\n").decode().strip()
        cls.outs = [cls.tmp / "first", cls.tmp / "second"]
        for out in cls.outs:
            run = build(cls.repo, editions.PAIRED_COMMIT, cls.tools, out)
            if run.returncode:
                raise AssertionError(f"paired build failed: {run.stdout}{run.stderr}")

    def extract(self):
        folder = Path(tempfile.mkdtemp(dir=self.tmp))
        with zipfile.ZipFile(self.outs[0] / "d03-repro.zip") as archive:
            archive.extractall(folder)
        return folder / "d03-repro"

    def assert_verifies(self, pkg, expected=True):
        run = reader(pkg, "verify-manifest")
        self.assertEqual(run.returncode, 0 if expected else 2, run.stdout + run.stderr)

    def test_two_builds_are_identical_and_keep_exact_source_bytes(self):
        first, second = self.outs
        for name in ("d03-repro.zip", "d03-repro/MANIFEST.json", "build.json"):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)
        with zipfile.ZipFile(first / "d03-repro.zip") as archive:
            self.assertEqual(archive.namelist(), [i.filename for i in archive.infolist()])
            self.assertEqual({(i.date_time, i.external_attr >> 16, i.create_system, i.compress_type)
                              for i in archive.infolist()},
                             {((2026, 11, 23, 0, 0, 0), 0o644, 3, zipfile.ZIP_DEFLATED)})
        pkg = self.extract()
        for path, blob, sha in ((editions.MANUSCRIPT_PATH, editions.PAIRED_BLOB, editions.PAIRED_SHA256),
                                (editions.APPENDIX_PATH, editions.APPENDIX_BLOB, editions.APPENDIX_SHA256)):
            data = (pkg / path).read_bytes()
            self.assertEqual(data, git(ROOT, "cat-file", "blob", blob))
            self.assertEqual(hashlib.sha256(data).hexdigest(), sha)
        meta = json.loads((pkg / "MANIFEST.json").read_bytes())
        self.assertEqual(meta["pairedEdition"], editions.PAIRED_IDENTITY)
        self.assertEqual(sum(e["role"] == "raw-input" for e in meta["files"]), 252)
        self.assert_verifies(pkg)

    def test_reader_links_the_exact_table_offline(self):
        pkg = self.extract()
        view = (pkg / "READER.ko.md").read_text(encoding="utf-8")
        self.assertEqual(view.count("](PAIRED-TABLE.ko.md)"), 1)
        self.assertNotIn(editions.APPENDIX_COMMIT, view)
        table = (pkg / "PAIRED-TABLE.ko.md").read_text(encoding="utf-8")
        rows = [line for line in table.split("\n") if line.startswith("|")]
        cells = [[c.strip() for c in line.strip("|").split("|")] for line in rows]
        self.assertEqual([len(row) for row in cells], [8] * 12)  # header, rule and 10 rows
        self.assertEqual([row[0] for row in cells[2:]], ["GPT-4o"] * 5 + ["Haiku 4.5"] * 5)
        appendix = (pkg / editions.APPENDIX_PATH).read_text(encoding="utf-8")
        self.assertIn("\n".join(rows), appendix)
        for target in re.findall(r"\]\(([^)#]+)", table):
            self.assertTrue((pkg / target).is_file(), target)

    def test_tampering_and_forged_provenance_are_rejected_then_restored(self):
        pkg = self.extract()
        manifest_path = pkg / "MANIFEST.json"
        original_manifest = manifest_path.read_bytes()

        for path in (editions.APPENDIX_PATH, editions.PAIRED_TABLE_PATH, editions.MANUSCRIPT_PATH):
            member = pkg / path
            saved = member.read_bytes()
            with self.subTest(missing=path):
                member.unlink()
                self.assert_verifies(pkg, False)
                member.write_bytes(saved)
            with self.subTest(forged_hash=path):
                changed = saved[:-2] + bytes([saved[-2] ^ 1]) + saved[-1:]
                member.write_bytes(changed)
                self.assert_verifies(pkg, False)
                meta = json.loads(original_manifest)
                entry = next(e for e in meta["files"] if e["path"] == path)
                entry.update(sha256=hashlib.sha256(changed).hexdigest(), gitBlob=editions.git_blob(changed))
                manifest_path.write_text(json.dumps(meta), encoding="utf-8")
                self.assert_verifies(pkg, False)
                member.write_bytes(saved)
                manifest_path.write_bytes(original_manifest)

        def drop_appendix(meta):
            meta["files"] = [e for e in meta["files"] if e["path"] != editions.APPENDIX_PATH]

        def appendix_entry(meta):
            return next(e for e in meta["files"] if e["path"] == editions.APPENDIX_PATH)

        forgeries = {
            "base": lambda m: m.update(baseCommit=OTHER_SOURCE),
            "identity-removed": lambda m: m.pop("pairedEdition"),
            "appendix-commit": lambda m: m["pairedEdition"]["appendix"].update(commit=OTHER_SOURCE),
            "entry-commit": lambda m: appendix_entry(m).update(appendixCommit=OTHER_SOURCE),
            "entry-source": lambda m: appendix_entry(m).update(source="docs/research/other.md"),
            "appendix-unlisted": drop_appendix,
            "format": lambda m: m.update(format="d03-manifest-2"),
        }
        for name, forge in forgeries.items():
            with self.subTest(forged=name):
                meta = json.loads(original_manifest)
                forge(meta)
                manifest_path.write_text(json.dumps(meta), encoding="utf-8")
                self.assert_verifies(pkg, False)
        manifest_path.write_bytes(original_manifest)
        self.assert_verifies(pkg)

    def test_another_interpretation_declaration_is_rejected_even_when_rehashed(self):
        pkg = self.extract()
        manifest_path = pkg / "MANIFEST.json"
        meta = json.loads(manifest_path.read_bytes())
        entry = next(e for e in meta["files"] if e["path"] == editions.CAPABILITY_PATH)
        for declared in (editions.LEGACY_BLOB, editions.PAIRED_BLOB):
            with self.subTest(declared=declared):
                data = declared.encode("ascii") + b"\n"
                (pkg / editions.CAPABILITY_PATH).write_bytes(data)
                entry.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), gitBlob=editions.git_blob(data))
                manifest_path.write_text(json.dumps(meta), encoding="utf-8")
                self.assert_verifies(pkg, False)

    def test_tools_with_another_interpretation_declaration_are_refused_without_output(self):
        # The paired blob passes the generic recognized-declaration check, so only the pin can refuse it.
        git(self.repo, "read-tree", self.tools)
        blob = git(self.repo, "hash-object", "-w", "--stdin",
                   data=editions.PAIRED_BLOB.encode("ascii") + b"\n").decode().strip()
        git(self.repo, "update-index", "--add", "--cacheinfo", "100644", blob, editions.CAPABILITY_SOURCE)
        tree = git(self.repo, "write-tree").decode().strip()
        tools = git(self.repo, "-c", "user.name=D03 Fixture", "-c", "user.email=d03@example.invalid",
                    "commit-tree", tree, "-p", self.tools, data=b"other declaration\n").decode().strip()
        out = self.tmp / "other-declaration"
        run = build(self.repo, editions.PAIRED_COMMIT, tools, out)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("reader does not support this manuscript edition", run.stdout)
        self.assertFalse(out.exists())

    def test_derived_metadata_is_bound_to_the_tools_and_declared_role(self):
        pkg = self.extract()
        manifest_path = pkg / "MANIFEST.json"
        original = manifest_path.read_bytes()

        def entry(meta, path):
            return next(e for e in meta["files"] if e["path"] == path)

        def assert_rejected(forge):
            meta = json.loads(original)
            forge(meta)
            manifest_path.write_text(json.dumps(meta), encoding="utf-8")
            # In process, so the many mutations stay quick and fail for the identity reason only.
            self.assertEqual(d03_repro.verify_manifest(pkg)["corrupt"], ["MANIFEST.json"])

        meta = json.loads(original)
        tool = "tools/d03_editions.py"
        expected = {"path": tool, "sourceCommit": meta["toolsCommit"],
                    "gitBlob": editions.git_blob((pkg / tool).read_bytes())}
        markers = ((editions.READER_VIEW_PATH, "linkTransform"), (editions.PAIRED_TABLE_PATH, "transform"))
        for path, key in markers:
            self.assertEqual(entry(meta, path)[key], expected)
        self.assertNotIn("transform", entry(meta, editions.APPENDIX_PATH))

        for path, key in markers:
            with self.subTest(marker=key, missing=True):
                assert_rejected(lambda m: entry(m, path).pop(key))
            for field in expected:
                mutations = {
                    "changed": lambda link: link.update({field: OTHER_SOURCE}),
                    "deleted": lambda link: link.pop(field),
                    "extra": lambda link: link.update({f"{field}Extra": link[field]}),
                }
                for name, mutate in mutations.items():
                    with self.subTest(marker=key, field=field, mutation=name):
                        assert_rejected(lambda m: mutate(entry(m, path)[key]))

        others = {
            "appendix-transform": lambda m: entry(m, editions.APPENDIX_PATH).update(transform=expected),
            "appendix-link": lambda m: entry(m, editions.APPENDIX_PATH).update(linkTransform=expected),
            "table-link": lambda m: entry(m, editions.PAIRED_TABLE_PATH).update(linkTransform=expected),
            "roles-missing": lambda m: m.pop("roles"),
            "role-missing": lambda m: m["roles"].pop(editions.PAIRED_ROLE),
            "role-rights": lambda m: m["roles"][editions.PAIRED_ROLE].update(rights="public"),
            "role-distribution": lambda m: m["roles"][editions.PAIRED_ROLE].update(distribution="public"),
            "role-extra": lambda m: m["roles"][editions.PAIRED_ROLE].update(extra="public"),
        }
        for name, forge in others.items():
            with self.subTest(forged=name):
                assert_rejected(forge)
        # The generic file check also reports these, so require the identity check to reject them itself.
        for field, value in (("sha256", "0" * 64), ("bytes", 1)):
            with self.subTest(table=field):
                meta = json.loads(original)
                entry(meta, editions.PAIRED_TABLE_PATH)[field] = value
                listed = {e["path"]: e for e in meta["files"]}
                self.assertFalse(editions.valid_identity(pkg, meta, listed))

        manifest_path.write_bytes(original)
        self.assert_verifies(pkg)

    def test_every_rewritten_table_link_must_be_packaged(self):
        pkg = self.extract()
        table = (pkg / editions.PAIRED_TABLE_PATH).read_text(encoding="utf-8")
        target = re.search(r"\]\((expected/results/[^)#]+)", table).group(1)

        # Verification: dropping the file together with its entry must not pass.
        manifest_path = pkg / "MANIFEST.json"
        meta = json.loads(manifest_path.read_bytes())
        meta["files"] = [e for e in meta["files"] if e["path"] != target]
        manifest_path.write_text(json.dumps(meta), encoding="utf-8")
        (pkg / target).unlink()
        self.assert_verifies(pkg, False)

        # Build: a plan lacking a linked result is refused before any output.
        out = self.tmp / "unlinked"
        plan = build_package.plan
        argv = ["build_package.py", "--repo", str(self.repo), "--commit", editions.PAIRED_COMMIT,
                "--tools-commit", self.tools, "--out", str(out)]
        with mock.patch.object(build_package, "plan",
                               lambda *args: [row for row in plan(*args) if row[0] != target]), \
                mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(io.StringIO()) as printed:
            code = build_package.main()
        self.assertEqual(code, 2, printed.getvalue())
        self.assertIn("paired table links a file outside the package", printed.getvalue())
        self.assertFalse(out.exists())

    def test_wrong_source_or_old_tools_are_refused_without_output(self):
        cases = (
            ("old-tools", editions.PAIRED_COMMIT, OLD_TOOLS),
            ("appendix-as-source", editions.APPENDIX_COMMIT, self.tools),
            ("missing-source", "0" * 40, self.tools),
            ("source-tool-swap", self.tools, editions.PAIRED_COMMIT),
        )
        for name, source, tools in cases:
            with self.subTest(case=name):
                out = self.tmp / name
                run = build(self.repo, source, tools, out)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertFalse(out.exists())

    def test_paired_blob_from_another_commit_is_refused(self):
        tree = git(self.repo, "rev-parse", f"{editions.PAIRED_COMMIT}^{{tree}}").decode().strip()
        copy = git(self.repo, "-c", "user.name=D03 Fixture", "-c", "user.email=d03@example.invalid",
                   "commit-tree", tree, data=b"same files, other commit\n").decode().strip()
        out = self.tmp / "other-commit"
        run = build(self.repo, copy, self.tools, out)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertFalse(out.exists())

    def test_pinned_object_fails_closed(self):
        args = (self.repo, editions.APPENDIX_COMMIT, editions.APPENDIX_SOURCE,
                editions.APPENDIX_BLOB, editions.APPENDIX_SHA256)
        data = build_package.pinned_object(*args)
        with self.assertRaises(subprocess.CalledProcessError):
            build_package.pinned_object(self.repo, "0" * 40, *args[2:])
        with self.assertRaises(ValueError):
            build_package.pinned_object(*args[:4], "0" * 64)
        with mock.patch.object(build_package, "blob_id", return_value=editions.APPENDIX_BLOB), \
                mock.patch.object(build_package, "git", return_value=data + b"x"):
            with self.assertRaises(ValueError):
                build_package.pinned_object(*args)
        with mock.patch.object(build_package, "blob_id", return_value="0" * 40):
            with self.assertRaises(ValueError):
                build_package.pinned_object(*args)

    def test_offline_all_and_compare_on_a_fresh_extraction(self):
        if not shutil.which("node"):
            self.skipTest("node is unavailable")
        try:
            import matplotlib  # noqa: F401
            import pypdfium2  # noqa: F401
        except ImportError:
            self.skipTest("figure dependencies are unavailable")
        pkg = self.extract()
        out = pkg.parent / "run"
        run = reader(pkg, "all", "--out", str(out))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        summary = json.loads(run.stdout)
        self.assertEqual((summary["passed"], summary["total"], len(summary["requiredPDFs"])), (7, 7, 4))
        appendix = pkg / editions.APPENDIX_PATH
        saved = appendix.read_bytes()
        appendix.unlink()
        self.assertEqual(reader(pkg, "compare", "--out", str(out)).returncode, 2)
        appendix.write_bytes(saved)
        again = reader(pkg, "compare", "--out", str(out))
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)


if __name__ == "__main__":
    unittest.main()
