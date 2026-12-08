"""Skill files search serves after the validated decisions.

``catalog/routing_cards.jsonl`` stays the published index. When
``catalog/validated_decisions.jsonl`` is present, find and load serve the
occurrence that decision names. An equivalent cluster serves its canonical
copy. Every other decided cluster serves each original file, not the
combined card.
"""

from __future__ import annotations

import json
from pathlib import Path

DECISIONS_PATH = Path("catalog") / "validated_decisions.jsonl"
_NOTE_LIMIT = 500


def cards_for_search(cards: list[dict], root: Path) -> list[dict]:
    """Return the cards find and load should index."""

    path = root / DECISIONS_PATH
    if not path.is_file():
        return cards
    return apply_decisions(cards, load_decisions(path), root)


def load_decisions(path: Path) -> dict[str, dict]:
    """The last finished decision for each skill name."""

    found: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        name = item.get("name")
        if name and item.get("judge") != "llm-error":
            found[name] = item
    return found


def apply_decisions(cards: list[dict], decisions: dict[str, dict], root: Path) -> list[dict]:
    """Replace each decided name with the occurrences that decision serves."""

    grouped: dict[str, list[dict]] = {}
    for card in cards:
        grouped.setdefault(card.get("name") or "", []).append(card)
    served: list[dict] = []
    seen: set[str] = set()
    for name, decision in decisions.items():
        group = grouped.get(name) or []
        template = group[0] if group else None
        chosen = _occurrences(decision)
        note = _note(decision, len(chosen) > 1)
        for occurrence in chosen:
            card = _occurrence_card(template, occurrence, chosen, root, note)
            if card is not None:
                _add(served, seen, card)
    for card in cards:
        if (card.get("name") or "") not in decisions:
            _add(served, seen, card)
    return served


def _occurrences(decision: dict) -> list[str]:
    canonical = str(decision.get("canonical_occurrence_id") or "")
    if decision.get("relation") == "equivalent" and canonical:
        return [canonical]
    return [str(item) for item in (decision.get("occurrences") or []) if item]


def _note(decision: dict, multiple: bool) -> str:
    if not multiple:
        return ""
    relation = str(decision.get("relation") or "alternative")
    rationale = str(decision.get("rationale") or "").strip()
    text = f"{relation}. {rationale}".strip()
    return text[:_NOTE_LIMIT]


def _occurrence_card(template: dict | None, occurrence: str, chosen: list[str], root: Path, note: str) -> dict | None:
    source = _source(root, occurrence)
    if source is None:
        return None
    if template is not None and template.get("id") == occurrence:
        card = json.loads(json.dumps(template))
        card["sources"] = [source]
    else:
        card = _fresh_card(template, occurrence, source)
    provenance = dict(card.get("provenance") or {})
    provenance["repository"] = source["repository"]
    provenance["path"] = source["path"]
    provenance["conflict_note"] = note
    provenance["peer_ids"] = []
    card["provenance"] = provenance
    card["kind"] = "separate"
    links = dict(card.get("links") or {})
    links["alternative"] = [item for item in chosen if item != occurrence]
    card["links"] = links
    body = dict(card.get("body") or {})
    body["cache_path"] = source["cache_path"]
    body["present"] = source["present"]
    card["body"] = body
    return card


def _fresh_card(template: dict | None, occurrence: str, source: dict) -> dict:
    name = (template or {}).get("name") or source["path"].rsplit("/", 1)[-1]
    return {
        "schema_version": "1",
        "id": occurrence,
        "name": name,
        "aliases": list((template or {}).get("aliases") or ([name] if name else [])),
        "kind": "separate",
        "description": "",
        "positive_scope": [],
        "negative_scope": [],
        "inputs": [],
        "outputs": [],
        "domains": list((template or {}).get("domains") or []),
        "scenario": (template or {}).get("scenario") or "",
        "preconditions": [],
        "side_effects": ["read-only"],
        "provenance": {},
        "body": {},
        "sources": [source],
        "links": {"requires": [], "alternative": [], "follows": []},
        "applicability": {"bundled_files": [], "checked_out": False, "gap": ""},
    }


def _source(root: Path, occurrence: str) -> dict | None:
    repository, separator, path = occurrence.partition("::")
    if not separator or not repository or not path:
        return None
    relative = Path("cache") / "skills" / repository / path
    recorded = root / relative
    present = recorded.is_file() and recorded.stat().st_size > 0
    if not present:
        from skilllib.cacheloc import configured_skill_file

        external = configured_skill_file(root, repository, path)
        present = external is not None
    return {
        "role": "leader",
        "occurrence_id": occurrence,
        "repository": repository,
        "path": path,
        "html_url": f"https://github.com/{repository}",
        "license": None,
        "cache_path": relative.as_posix(),
        "present": present,
    }


def _add(served: list[dict], seen: set[str], card: dict) -> None:
    ident = str(card.get("id") or "")
    if not ident or ident in seen:
        return
    seen.add(ident)
    served.append(card)
