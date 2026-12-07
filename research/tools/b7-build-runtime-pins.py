"""Rebuild the B7 replay supplement from the npm archives in its sealed research lock."""

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import tarfile
from urllib.request import urlopen

from b7_runtime_packages import package_closure, tree_digest

LOCK = Path(__file__).resolve().parents[1] / "package-lock.json"
LOCK_LF_SHA256 = "df4a66b38c983e555beafc0910fef781b2ede8ffc9e3c95eca45ac6e5a86fe1e"


def archive_tree(raw: bytes, integrity: str) -> str:
    observed = base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")
    if integrity != "sha512-" + observed:
        raise ValueError("npm archive SHA-512 integrity mismatch")

    entries = []
    paths = {}
    members = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for member in archive:
            if member.isdir() and member.name == "package":
                continue
            root, _, name = member.name.partition("/")
            parts = name.split("/")
            if (root != "package" or "\\" in name or ":" in name or "\0" in name
                    or any(part in {"", ".", ".."} for part in parts)):
                raise ValueError(f"unexpected npm archive path: {member.name}")
            if name in members:
                raise ValueError(f"duplicate npm archive member: {name}")
            members.add(name)
            if not member.isdir() and member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE):
                raise ValueError(f"unexpected npm archive member type: {name}")
            for index in range(1, len(parts) + 1):
                prefix = "/".join(parts[:index])
                kind = "dir" if index < len(parts) or member.isdir() else "file"
                entry = (prefix, kind)
                if paths.setdefault(prefix.casefold(), entry) != entry:
                    raise ValueError(f"conflicting npm archive path: {prefix}")
            if not member.isdir():
                with archive.extractfile(member) as file:
                    entries.append((name, hashlib.file_digest(file, "sha256").digest()))
    return tree_digest(entries)


def build(archives: Path, fetch: bool) -> dict:
    lock_bytes = LOCK.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(lock_bytes).hexdigest() != LOCK_LF_SHA256:
        raise ValueError("expected the original B7 research lock")
    locked = json.loads(lock_bytes)["packages"]
    pins = {}
    if fetch:
        archives.mkdir(parents=True, exist_ok=True)
    for name in sorted(package_closure(locked)):
        entry = locked["node_modules/" + name]
        algorithm, encoded = entry["integrity"].split("-", 1)
        if algorithm != "sha512":
            raise ValueError(f"expected SHA-512 in lock for {name}")
        filename = base64.b64decode(encoded, validate=True).hex() + ".tgz"
        archive = archives / filename
        if archive.is_file():
            raw = archive.read_bytes()
        elif fetch:
            url = entry["resolved"]
            if not url.startswith("https://registry.npmjs.org/"):
                raise ValueError(f"unexpected registry for {name}")
            with urlopen(url, timeout=60) as response:
                raw = response.read()
        else:
            raise FileNotFoundError(f"missing locked archive for {name}: {archive}")
        pins[name] = archive_tree(raw, entry["integrity"])
        if fetch and not archive.exists():
            archive.write_bytes(raw)
    return {"lockSha256": LOCK_LF_SHA256, "packages": pins}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", required=True, type=Path, help="directory of SHA512-hex.tgz files")
    parser.add_argument("--output", required=True, type=Path, help="destination supplement JSON")
    parser.add_argument("--fetch", action="store_true", help="retrieve missing archives from the locked URLs")
    args = parser.parse_args()
    manifest = build(args.archives, args.fetch)
    args.output.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
