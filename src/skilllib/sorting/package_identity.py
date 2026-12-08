"""Deterministic file identity for one overlap cluster.

The model is not asked to judge a cluster until this check has passed.
Licenses, dotfiles, and ``.meta.json`` are not conflict inputs.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

_FILE = re.compile(r"(?<![\w/])((?:\./)?(?:scripts|references|assets)/[\w./-]+\.[A-Za-z0-9]+)")
_IGNORE = {
    "license",
    "license.md",
    "license.txt",
    "copying",
    "copying.md",
    "copying.txt",
    ".meta.json",
}
_PACKAGE_DIRS = ("scripts", "references", "assets")


def skill_directory(root: Path, repository: str, skill_path: str) -> Path | None:
    """The skill folder in a cached checkout, when ``SKILL.md`` is on disk."""

    parent = Path(skill_path).parent
    bases = []
    from skilllib.cacheloc import configured_cache

    configured = configured_cache(root)
    if configured is not None:
        bases.append(configured)
    bases.append(root / "cache")
    seen: set[str] = set()
    for base in bases:
        key = str(base)
        if key in seen:
            continue
        seen.add(key)
        directory = base / "repos" / repository / parent
        if (directory / "SKILL.md").is_file():
            return directory
    return None


def manifest(directory: Path | None) -> dict[str, str | None] | None:
    """Map package-relative paths to content hashes. ``None`` means the file was named and is absent."""

    if directory is None or not (directory / "SKILL.md").is_file():
        return None
    text = (directory / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    found: dict[str, Path | None] = {}
    for folder in _PACKAGE_DIRS:
        base = directory / folder
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or _ignored(path.name):
                continue
            found[path.relative_to(directory).as_posix()] = path
    for match in _FILE.findall(text):
        relative = match.lstrip("./")
        if relative in found or _ignored(Path(relative).name):
            continue
        candidate = directory / relative
        found[relative] = candidate if candidate.is_file() else None
    return {relative: None if path is None else _hash(path) for relative, path in found.items()}


def classify(manifests: list[dict[str, str | None] | None]) -> str:
    """One label for the copies that could be read.

    ``byte_conflict`` and ``unresolved`` stop the model. ``file_equivalent``
    and ``file_superset`` are decided here. ``file_disjoint`` and ``text_only``
    still need a text decision.
    """

    present = [item for item in manifests if item is not None]
    if len(present) < 2:
        return "unresolved"
    paths: set[str] = set()
    for item in present:
        paths.update(item)
    for relative in paths:
        values = [item[relative] for item in present if relative in item]
        if any(value is None for value in values):
            return "unresolved"
        if len(set(values)) > 1:
            return "byte_conflict"
    sets = [frozenset(relative for relative, digest in item.items() if digest is not None) for item in present]
    if not any(sets):
        return "text_only"
    largest = max(sets, key=len)
    if all(item <= largest for item in sets):
        if all(item == largest for item in sets):
            return "file_equivalent"
        return "file_superset"
    return "file_disjoint"


def superset_index(manifests: list[dict[str, str | None] | None]) -> int | None:
    """Index of a present manifest that contains every other present manifest."""

    present = [(index, item) for index, item in enumerate(manifests) if item is not None]
    if len(present) < 2:
        return None
    sets = [(index, frozenset(relative for relative, digest in item.items() if digest is not None)) for index, item in present]
    largest = max(sets, key=lambda item: len(item[1]))
    if all(item[1] <= largest[1] for item in sets):
        return largest[0]
    return None


def _ignored(name: str) -> bool:
    return name.startswith(".") or name.lower() in _IGNORE


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()
