"""Verify the frozen B7 npm package closure without loading package code."""

from collections.abc import Iterable
import hashlib
from pathlib import Path
import re
import stat


_ROOTS = {"sharp", "tesseract.js"}
_PREFIX = "node_modules/"
_NAME_PART = r"[a-z0-9][a-z0-9._-]*(?<!\.)"
_PACKAGE_NAME = re.compile(rf"(?:@{_NAME_PART}/)?{_NAME_PART}")
_WASM = "@img/sharp-wasm32"


def _dependencies(record: dict, key: str) -> set[str]:
    values = record.get(key, {})
    if not isinstance(values, dict):
        raise ValueError(f"expected a dependency map: {key}")
    return set(values)


def package_closure(lock_packages: dict) -> set[str]:
    """Walk both kinds of dependencies from the two OCR entry packages."""
    for location, record in lock_packages.items():
        if not isinstance(record, dict) or (
            location != "" and (
                not isinstance(location, str) or not location.startswith(_PREFIX)
                or not _PACKAGE_NAME.fullmatch(location[len(_PREFIX):])
            )
        ):
            raise ValueError(f"expected a flat npm package lock: {location}")

    seen = set()
    pending = list(_ROOTS)
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        record = lock_packages.get(_PREFIX + name)
        if record is None:
            raise ValueError(f"package missing from npm lock: {name}")
        seen.add(name)
        pending.extend(_dependencies(record, "dependencies"))
        pending.extend(_dependencies(record, "optionalDependencies"))
    return seen


def tree_digest(entries: Iterable[tuple[str, bytes]]) -> str:
    """Hash each sorted UTF-8 path, a NUL and its raw SHA-256 digest."""
    result = hashlib.sha256()
    for path, digest in sorted(entries, key=lambda entry: entry[0].encode("utf-8")):
        if "\0" in path or len(digest) != 32:
            raise ValueError(f"invalid package tree entry: {path!r}")
        result.update(path.encode("utf-8"))
        result.update(b"\0")
        result.update(digest)
    return result.hexdigest()


def _local_mode(path: Path) -> int:
    info = path.lstat()
    # A Windows junction is a reparse point, not necessarily a symlink.
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"linked package path: {path}")
    return info.st_mode


def _require_directory(path: Path) -> None:
    if not stat.S_ISDIR(_local_mode(path)):
        raise ValueError(f"expected a package directory: {path}")


def _installed_package(modules: Path, name: str) -> Path | None:
    directory = modules
    for part in name.split("/"):
        directory /= part
        try:
            _require_directory(directory)
        except FileNotFoundError:
            return None
    if name.startswith("@"):
        # Node searches the scope's node_modules before the flat install.
        scoped_modules = directory.parent / "node_modules"
        try:
            scoped_modules.lstat()
        except FileNotFoundError:
            pass
        else:
            raise ValueError(f"unexpected scope-level node_modules: {scoped_modules}")
    return directory


def _tree_entries(directory: Path, prefix: str = "") -> Iterable[tuple[str, bytes]]:
    for child in directory.iterdir():
        relative = prefix + child.name
        mode = _local_mode(child)
        if stat.S_ISDIR(mode):
            yield from _tree_entries(child, relative + "/")
        elif stat.S_ISREG(mode):
            with child.open("rb") as stream:
                yield relative, hashlib.file_digest(stream, "sha256").digest()
        else:
            raise ValueError(f"expected a regular package file: {child}")


def _sharp_available(installed: set[str], platform: str, arch: str, libc: str) -> bool:
    # Follow the bindings selected by the pinned sharp 0.35.4 loader.
    if platform == "freebsd" and arch in {"arm64", "x64"}:
        native = {"@img/sharp-freebsd-wasm32", _WASM}
    elif platform == "linux" and arch == "wasm32" and libc != "musl":
        native = {"@img/sharp-webcontainers-wasm32", _WASM}
    else:
        os_name = "linuxmusl" if platform == "linux" and libc == "musl" else platform
        suffix = f"{os_name}-{arch}"
        native = {f"@img/sharp-{suffix}"}
        if platform in {"darwin", "linux"}:
            native.add(f"@img/sharp-libvips-{suffix}")
    return native <= installed or _WASM in installed


def verify_packages(modules: Path, lock_packages: dict, pins: dict[str, str],
                    platform: str, arch: str, libc: str) -> None:
    """Verify the installed closure plus the binding needed on this platform."""
    closure = package_closure(lock_packages)
    missing_pins = closure - pins.keys()
    if missing_pins:
        raise ValueError(f"missing package tree pins: {', '.join(sorted(missing_pins))}")

    _require_directory(modules)
    installed = set()
    for name in sorted(closure):
        directory = _installed_package(modules, name)
        if directory is not None:
            if tree_digest(_tree_entries(directory)) != pins[name]:
                raise ValueError(f"package tree SHA-256 mismatch: {directory}")
            installed.add(name)

    required = set(_ROOTS)
    for name in installed:
        record = lock_packages[_PREFIX + name]
        required.update(_dependencies(record, "dependencies") - _dependencies(record, "optionalDependencies"))
    missing = required - installed
    if missing:
        raise ValueError(f"required local packages missing: {', '.join(sorted(missing))}")

    if not _sharp_available(installed, platform, arch, libc):
        raise ValueError(f"no pinned sharp binding with its runtime for {platform}-{arch} {libc}".rstrip())
