"""Serve both copies of a script collision, and the one the task asks for.

Only clusters whose script versions already produced different ``--help``
output are included. Every other card stays on the October index.
"""

from __future__ import annotations

import json
from pathlib import Path

ORACLE_PATH = Path("benchmark") / "experiments" / "overlap-task-index" / "script-oracle.json"


def load_alternatives(path: Path) -> dict[str, list[dict]]:
    """Map a skill name to the script versions whose captured outputs differ."""

    if not path.is_file():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    grouped: dict[str, list[dict]] = {}
    for item in document.get("results") or []:
        if item.get("decision") != "different_output":
            continue
        name = str(item.get("name") or "")
        if not name:
            continue
        for version in item.get("versions") or []:
            run = version.get("run") or {}
            if run.get("status") not in {"started", "timeout"}:
                continue
            grouped.setdefault(name, []).append({
                "hash": version.get("hash") or "",
                "path": version.get("path") or "",
                "relative": item.get("relative") or "",
                "output": run.get("output") or "",
            })
    return {name: versions for name, versions in grouped.items() if len(versions) >= 2}


def select_version(versions: list[dict], required_output: str) -> dict | None:
    """Return the version whose hash or frozen output the task asked for."""

    asked = required_output.strip()
    if not asked:
        return None
    by_hash = [version for version in versions if version["hash"] == asked]
    if len(by_hash) == 1:
        return by_hash[0]
    by_text = [
        version for version in versions
        if asked == version["output"].strip() or (len(asked) >= 20 and asked in version["output"])
    ]
    if len(by_text) == 1:
        return by_text[0]
    return None


def annotate_search(cards: list[dict], versions_by_name: dict[str, list[dict]]) -> list[dict]:
    """Attach both script copies to a search hit. Other cards stay unchanged."""

    if not versions_by_name:
        return cards
    annotated = []
    for card in cards:
        versions = versions_by_name.get(str(card.get("name") or ""))
        if not versions:
            annotated.append(card)
            continue
        item = dict(card)
        item["retain_both"] = True
        item["alternatives"] = [
            {
                "hash": version["hash"],
                "relative": version["relative"],
                "output": (version.get("output") or "")[:500],
            }
            for version in versions
        ]
        annotated.append(item)
    return annotated


def apply_retain_both(result: dict, required_output: str, versions: list[dict]) -> dict:
    """Attach the retained copies. A requested output replaces the served text."""

    alternatives = [
        {"hash": version["hash"], "relative": version["relative"], "output": version["output"][:500]}
        for version in versions
    ]
    result = dict(result)
    result["retain_both"] = True
    result["alternatives"] = alternatives
    if not required_output.strip():
        return result
    chosen = select_version(versions, required_output)
    if chosen is None:
        result["success"] = False
        result["error"] = "required_output does not match a retained script version"
        return result
    text = _skill_text(Path(chosen["path"])) if chosen["path"] else ""
    if text.strip():
        result["text"] = text
    result["served_copy"] = {
        "hash": chosen["hash"],
        "relative": chosen["relative"],
        "path": chosen["path"],
    }
    result["success"] = True
    return result


def _skill_text(script: Path) -> str:
    current = script.parent
    for _ in range(8):
        candidate = current / "SKILL.md"
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate.read_text(encoding="utf-8", errors="replace")[:12000]
        if current.parent == current:
            break
        current = current.parent
    return ""
