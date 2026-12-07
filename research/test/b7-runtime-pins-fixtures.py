"""Check the B7 supplement generator with small, in-memory release archives."""

import base64
import hashlib
import importlib.util
import io
import sys
import tarfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("b7_pins", TOOLS / "b7-build-runtime-pins.py")
pins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pins)


def archive(members, fmt=tarfile.PAX_FORMAT):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz", format=fmt) as bundle:
        for name, kind in members:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            if entry.isfile():
                entry.size = 5
                bundle.addfile(entry, io.BytesIO(b"hello"))
            else:
                bundle.addfile(entry)
    return output.getvalue()


def integrity(raw):
    return "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode()


class ArchiveTest(unittest.TestCase):
    def test_order_and_nested_paths(self):
        files = [("package/b/note.txt", tarfile.REGTYPE), ("package/A.txt", tarfile.REGTYPE)]
        expected = hashlib.sha256(
            b"A.txt\0" + hashlib.sha256(b"hello").digest() +
            b"b/note.txt\0" + hashlib.sha256(b"hello").digest()
        ).hexdigest()
        for entries in (files, list(reversed(files))):
            raw = archive(entries)
            self.assertEqual(pins.archive_tree(raw, integrity(raw)), expected)

    def test_archive_must_match_lock_before_parsing(self):
        with self.assertRaisesRegex(ValueError, "integrity|SHA-512"):
            pins.archive_tree(b"not an archive", integrity(b"other"))

    def test_only_regular_members_and_directories(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                raw = archive([("package/item", kind)])
                pins.archive_tree(raw, integrity(raw))

    def test_archive_member_names_are_unambiguous(self):
        for names in (["package/a", "package/a"], ["package/a", "package/A"],
                      ["package/B/one", "package/b/two"], ["package/a", "package/a/b"],
                      ["other/item"], ["package/a/../b"], ["package/C:/doc"],
                      ["package/back\\slash"], ["/package/absolute"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                raw = archive([(n, tarfile.REGTYPE) for n in names])
                pins.archive_tree(raw, integrity(raw))

    def test_long_member_names_use_the_same_rules(self):
        for fmt in (tarfile.PAX_FORMAT, tarfile.GNU_FORMAT):
            with self.subTest(fmt=fmt), self.assertRaises(ValueError):
                long = "x" * 110
                raw = archive([(f"package/{long}/../file", tarfile.REGTYPE)], fmt)
                pins.archive_tree(raw, integrity(raw))


if __name__ == "__main__":
    unittest.main()
