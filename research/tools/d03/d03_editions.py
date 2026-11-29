"""Supported manuscript editions and their offline package identities."""
import ast
import hashlib
import json
import re
from pathlib import Path

LEGACY_BLOB = "c22a37b89b083c445f7ba483868aabe7041ddc02"
REVISED_BLOB = "08a8474b9105c0ef351dd7f638176bf59e5a158e"
MANUSCRIPT_SOURCE = "docs/research/image-first-paper-draft.ko.md"
MANUSCRIPT_PATH = "expected/manuscript/image-first-paper-draft.ko.md"
EDITION_MODULE = "research/tools/d03/d03_editions.py"
# Older reader commits have only the 11/26 edition module. Newer ones ship
# this declaration alongside the reader so the builder can check either tree.
CAPABILITY_NAME = "interpretation-manuscript.txt"
CAPABILITY_SOURCE = "research/tools/d03/" + CAPABILITY_NAME
CAPABILITY_PATH = "tools/" + CAPABILITY_NAME
CAPABILITY_FILE = Path(__file__).with_name(CAPABILITY_NAME)
CAPTION_BLOBS = {REVISED_BLOB}
if CAPABILITY_FILE.is_file():
    declaration = CAPABILITY_FILE.read_bytes().strip()
    if re.fullmatch(rb"[0-9a-f]{40}", declaration):
        CAPTION_BLOBS.add(declaration.decode("ascii"))

# The paired edition is one manuscript object plus one appendix object. Its
# identities are constants here, never values taken from a package manifest.
D03_PAIRED_VERSION = 1
PAIRED_COMMIT = "baea232391b2ab84c0f2d5d638afbc0edb927f9d"
PAIRED_BLOB = "fa7bea5354158a935d6577929467cb69f697f3cb"
PAIRED_SHA256 = "6c9d3f2701c04f724cf90a5449eb2af03a51ad5fa172b7f93940f852c3f39bbe"
APPENDIX_COMMIT = "8867a806f005ffcde8137fc0b454ef5d8ded251b"
APPENDIX_SOURCE = "docs/research/2026-10-16-experiment2-results.md"
APPENDIX_BLOB = "0ea0feabab4ef2986a4cb3307927c1c886d63aad"
APPENDIX_SHA256 = "f8a4c6896db37a6e76a8233fe385814a3300974e013dc75e09c225291af2c2f8"
APPENDIX_PATH = "expected/appendix/2026-10-16-experiment2-results.md"
PAIRED_TABLE_PATH = "PAIRED-TABLE.ko.md"
PAIRED_TABLE_LINES = (66, 87)
PAIRED_ROLE = "paired-appendix"
# Paired tools keep declaring the 11/27 manuscript so the same file still serves that edition.
PAIRED_DECLARATION = "9c4d36a639b7e54afc2c93ed9b8160e846038031"
PAIRED_RIGHTS = ("committed in the public repository; paired with the manuscript for local review", "restricted")
PAIRED_IDENTITY = {
    "version": D03_PAIRED_VERSION,
    "identification": "local identified technical reproduction copy; not one of the anonymous submission files",
    "manuscript": {"commit": PAIRED_COMMIT, "path": MANUSCRIPT_SOURCE, "gitBlob": PAIRED_BLOB,
                   "sha256": PAIRED_SHA256},
    "appendix": {"commit": APPENDIX_COMMIT, "path": APPENDIX_SOURCE, "gitBlob": APPENDIX_BLOB,
                 "sha256": APPENDIX_SHA256},
}
CAPTION_BLOBS.add(PAIRED_BLOB)

FROZEN_NOV26_READER = "f62808a26f47e2de61b664bb26e7598937745538"
FROZEN_NOV27_READER = "2ccaaa7aa454ce2a9e41343ce333721eb91a9067"
FROZEN_READERS = frozenset({FROZEN_NOV26_READER, FROZEN_NOV27_READER})
REPRO_PATH = "tools/d03_repro.py"
READER_PATHS = frozenset({CAPABILITY_PATH, "README.ko.md", "RULES.ko.md", REPRO_PATH, "tools/d03_checks.py",
                          "tools/d03_editions.py"})

D03_DELIVERY_VERSION = 1
DELIVERY_FORMAT = "d03-manifest-3"
READER_VIEW_PATH = "READER.ko.md"
TRANSFORM_PATH = "tools/d03_reader_view.py"
DELIVERY_MODULE_PATH = "tools/d03_delivery.py"
DELIVERY_TOOL_PATHS = READER_PATHS | {TRANSFORM_PATH, DELIVERY_MODULE_PATH,
                                    "requirements.txt", "requirements-win-cp312.lock"}
DELIVERY_REQUIRED_PATHS = DELIVERY_TOOL_PATHS | {READER_VIEW_PATH, "tools/d03_figprobe.py",
                                                "tools/guard/node-netguard.cjs", "tools/guard/py/sitecustomize.py"}
_COMMIT = re.compile(r"[0-9a-f]{40}")


def git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def is_pinned(data: bytes, blob: str, sha256: str) -> bool:
    return git_blob(data) == blob and hashlib.sha256(data).hexdigest() == sha256


def paired_table(appendix: bytes) -> bytes:
    """The paired A/D table section of the pinned appendix, readable offline.

    Text and table rows are unchanged; only links to result files point into the package.
    """
    first, last = PAIRED_TABLE_LINES
    notice = ("> 로컬 식별용 기술 재현 사본입니다. 익명 심사 파일이 아닙니다.\n"
              f"> 아래는 [부록 전문]({APPENDIX_PATH})의 {first}–{last}행입니다. "
              "결과 파일 링크의 대상만 패키지 경로로 바꿨습니다.\n\n")
    section = b"".join(appendix.splitlines(keepends=True)[first - 1:last])
    return notice.encode("utf-8") + section.replace(b"](../../research/results/", b"](expected/results/")


def paired_table_targets(table: bytes) -> set:
    """Package paths of the result files that the table's rewritten links point to."""
    return {target.decode("utf-8") for target in re.findall(rb"\]\((expected/results/[^)#\s]+)", table)}


def paired_reader_view(view: bytes) -> bytes:
    """Point the one pinned appendix URL of the reader copy at the local table."""
    first, last = PAIRED_TABLE_LINES
    url = (rb"https://github\.com/[^/\s()]+/[^/\s()]+/blob/"
           + re.escape(f"{APPENDIX_COMMIT}/{APPENDIX_SOURCE}#L{first}-L{last}".encode("ascii"))
           + rb"(?=\))")
    result, count = re.subn(url, PAIRED_TABLE_PATH.encode("ascii"), view)
    if count != 1:
        raise ValueError("paired manuscript does not link the pinned appendix table exactly once")
    return result


def declares_delivery(data: bytes) -> bool:
    """Read the pinned literal capability without running tool-commit code."""
    return _declares(data, "D03_DELIVERY_VERSION", D03_DELIVERY_VERSION)


def declares_paired(data: bytes) -> bool:
    return _declares(data, "D03_PAIRED_VERSION", D03_PAIRED_VERSION)


def _declares(data: bytes, name: str, version: int) -> bool:
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError):
        return False
    stores = [node for node in ast.walk(tree)
              if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == name]
    return len(stores) == 1 and any(
        isinstance(stmt, ast.Assign) and stmt.targets == stores and isinstance(stmt.value, ast.Constant)
        and type(stmt.value.value) is int and stmt.value.value == version
        for stmt in tree.body
    )


def tool_provenance(manifest, entries, required, tool_paths):
    return required <= entries.keys() and all(
        (item.get("sourceCommit") == manifest["toolsCommit"] if path in tool_paths else "sourceCommit" not in item)
        for path, item in entries.items()
    )


def valid_delivery(pkg, manifest, entries, actual, reader_blob):
    if (type(manifest.get("deliveryVersion")) is not int or manifest["deliveryVersion"] != D03_DELIVERY_VERSION
            or reader_blob in FROZEN_READERS
            or not tool_provenance(manifest, entries, DELIVERY_REQUIRED_PATHS, DELIVERY_TOOL_PATHS)
            or not all((pkg / path).is_file() for path in DELIVERY_REQUIRED_PATHS)):
        return False
    for path in DELIVERY_TOOL_PATHS:
        if git_blob((pkg / path).read_bytes()) != entries[path].get("gitBlob"):
            return False
    if not declares_delivery((pkg / "tools/d03_editions.py").read_bytes()):
        return False
    capability = (pkg / CAPABILITY_PATH).read_bytes().strip()
    if not re.fullmatch(rb"[0-9a-f]{40}", capability) or (
        actual not in (REVISED_BLOB, PAIRED_BLOB) and capability != actual.encode("ascii")
    ):
        return False

    view = entries[READER_VIEW_PATH]
    return (entries[MANUSCRIPT_PATH].get("source") == MANUSCRIPT_SOURCE
            and view.get("source") == MANUSCRIPT_SOURCE and view.get("gitBlob") == actual
            and view.get("role") == "manuscript-derived" and view.get("distribution") == "restricted"
            and view.get("rights") == "text taken from the manuscript"
            and view.get("transform") == {"path": TRANSFORM_PATH, "sourceCommit": manifest["toolsCommit"],
                                          "gitBlob": entries[TRANSFORM_PATH]["gitBlob"]})


def valid_paired(pkg, manifest, entries):
    """Bind the paired edition to its pinned objects, whatever the manifest claims."""
    if (manifest.get("format") != DELIVERY_FORMAT or manifest.get("baseCommit") != PAIRED_COMMIT
            or json.dumps(manifest.get("pairedEdition"), sort_keys=True) != json.dumps(PAIRED_IDENTITY, sort_keys=True)
            or not declares_paired((pkg / "tools/d03_editions.py").read_bytes())
            or (pkg / CAPABILITY_PATH).read_bytes().strip() != PAIRED_DECLARATION.encode("ascii")):
        return False
    for path, blob, sha256 in ((MANUSCRIPT_PATH, PAIRED_BLOB, PAIRED_SHA256),
                               (APPENDIX_PATH, APPENDIX_BLOB, APPENDIX_SHA256)):
        if path not in entries or not (pkg / path).is_file():
            return False
        data = (pkg / path).read_bytes()
        if (not is_pinned(data, blob, sha256) or entries[path].get("gitBlob") != blob
                or entries[path].get("sha256") != sha256 or entries[path].get("bytes") != len(data)):
            return False
    appendix = entries[APPENDIX_PATH]
    table = entries.get(PAIRED_TABLE_PATH)
    if table is None or not (pkg / PAIRED_TABLE_PATH).is_file():
        return False
    for item in (appendix, table):
        if (item.get("source") != APPENDIX_SOURCE or item.get("appendixCommit") != APPENDIX_COMMIT
                or item.get("gitBlob") != APPENDIX_BLOB or item.get("role") != PAIRED_ROLE
                or (item.get("rights"), item.get("distribution")) != PAIRED_RIGHTS):
            return False
    data = (pkg / PAIRED_TABLE_PATH).read_bytes()
    if (data != paired_table((pkg / APPENDIX_PATH).read_bytes()) or table.get("bytes") != len(data)
            or table.get("sha256") != hashlib.sha256(data).hexdigest()
            or not all(path in entries and (pkg / path).is_file() for path in paired_table_targets(data))):
        return False

    roles = manifest.get("roles")
    if not isinstance(roles, dict) or roles.get(PAIRED_ROLE) != {"rights": PAIRED_RIGHTS[0],
                                                                "distribution": PAIRED_RIGHTS[1]}:
        return False
    # Both derived files name the local module that made them; the appendix is an exact copy.
    tool = "tools/d03_editions.py"
    blob = git_blob((pkg / tool).read_bytes())
    marker = {"path": tool, "sourceCommit": manifest["toolsCommit"], "gitBlob": blob}
    view = entries[READER_VIEW_PATH]
    if (entries[tool].get("gitBlob") != blob or view.get("linkTransform") != marker
            or table.get("transform") != marker or "linkTransform" in table
            or "transform" in appendix or "linkTransform" in appendix):
        return False
    link =b"](" + PAIRED_TABLE_PATH.encode("ascii") + b")"
    return (pkg / READER_VIEW_PATH).read_bytes().count(link) == 1


def valid_identity(pkg, manifest, entries):
    """Bind archive format to the manuscript and shipped tools without Git."""
    entry = entries.get(MANUSCRIPT_PATH)
    if entry is None or not (pkg / MANUSCRIPT_PATH).is_file():
        return False
    actual = git_blob((pkg / MANUSCRIPT_PATH).read_bytes())
    if actual != manifest.get("manuscriptBlob") or actual != entry.get("gitBlob"):
        return False
    if actual != PAIRED_BLOB and ("pairedEdition" in manifest or manifest.get("baseCommit") == PAIRED_COMMIT):
        return False
    if actual == LEGACY_BLOB:
        return (manifest.get("format") == "d03-manifest-1"
                and "toolsCommit" not in manifest and "deliveryVersion" not in manifest)
    if actual not in CAPTION_BLOBS:
        return False
    for field in ("toolsCommit", "baseCommit"):
        value = manifest.get(field)
        if not isinstance(value, str) or not _COMMIT.fullmatch(value):
            return False

    reader = pkg / REPRO_PATH
    if REPRO_PATH not in entries or not reader.is_file():
        return False
    reader_blob = git_blob(reader.read_bytes())
    if reader_blob != entries[REPRO_PATH].get("gitBlob"):
        return False
    if actual == PAIRED_BLOB:
        return valid_delivery(pkg, manifest, entries, actual, reader_blob) and valid_paired(pkg, manifest, entries)
    if manifest.get("format") == DELIVERY_FORMAT:
        return valid_delivery(pkg, manifest, entries, actual, reader_blob)
    if manifest.get("format") != "d03-manifest-2" or "deliveryVersion" in manifest or reader_blob not in FROZEN_READERS:
        return False
    required = READER_PATHS
    if reader_blob == FROZEN_NOV26_READER:
        if actual != REVISED_BLOB:
            return False
        if CAPABILITY_PATH not in entries:
            required = READER_PATHS - {CAPABILITY_PATH}
    return tool_provenance(manifest, entries, required, READER_PATHS)
