"""Search serves the occurrence named by a validated decision."""

import json
import tempfile
import unittest
from pathlib import Path

from skilllib.integrate import FIND, LOAD, call_tool, clear_finder_cache
from skilllib.sorting.served import DECISIONS_PATH, cards_for_search


def _file(root: Path, repository: str, path: str, text: str) -> str:
    destination = root / "cache" / "skills" / repository / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8")
    return f"{repository}::{path}"


def _source(occurrence: str) -> dict:
    repository, path = occurrence.split("::", 1)
    return {
        "role": "peer",
        "occurrence_id": occurrence,
        "repository": repository,
        "path": path,
        "cache_path": f"cache/skills/{repository}/{path}",
        "present": True,
    }


class ServedCardsTest(unittest.TestCase):
    def tearDown(self) -> None:
        clear_finder_cache()

    def test_decisions_replace_the_combined_card(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            canonical = _file(root, "acme/new", "skills/review/SKILL.md", "Canonical review steps.\n")
            other = _file(root, "acme/old", "skills/review/SKILL.md", "Old review steps.\n")
            left = _file(root, "acme/left", "skills/scan/SKILL.md", "Left scan steps.\n")
            right = _file(root, "acme/right", "skills/scan/SKILL.md", "Right scan steps.\n")
            kept = _file(root, "acme/solo", "skills/solo/SKILL.md", "Solo steps.\n")
            cards = [
                {
                    "id": "combined::review",
                    "name": "review",
                    "kind": "combined",
                    "description": "A synthesized review.",
                    "domains": ["software-engineering"],
                    "provenance": {"conflict_note": "averaged the two copies"},
                    "sources": [_source(other), _source(canonical)],
                    "links": {"requires": [], "alternative": [], "follows": []},
                    "applicability": {"gap": ""},
                },
                {
                    "id": "combined::scan",
                    "name": "scan",
                    "kind": "combined",
                    "description": "A synthesized scan.",
                    "domains": ["security"],
                    "provenance": {"conflict_note": "merged the scans"},
                    "sources": [_source(left), _source(right)],
                    "links": {"requires": [], "alternative": [], "follows": []},
                    "applicability": {"gap": ""},
                },
                {
                    "id": kept,
                    "name": "solo",
                    "kind": "separate",
                    "description": "A skill that occurs once.",
                    "domains": ["general"],
                    "provenance": {"conflict_note": ""},
                    "sources": [_source(kept)],
                    "links": {"requires": [], "alternative": [], "follows": []},
                    "applicability": {"gap": ""},
                },
            ]
            catalog = root / "catalog"
            catalog.mkdir()
            (catalog / "routing_cards.jsonl").write_text(
                "".join(json.dumps(card) + "\n" for card in cards),
                encoding="utf-8",
            )
            (catalog / "task_families.json").write_text("{}\n", encoding="utf-8")
            decisions = [
                {
                    "name": "review",
                    "relation": "equivalent",
                    "canonical_occurrence_id": canonical,
                    "occurrences": [other, canonical],
                    "judge": "package",
                    "rationale": "The new copy is the superset.",
                },
                {
                    "name": "scan",
                    "relation": "incompatible",
                    "canonical_occurrence_id": None,
                    "occurrences": [left, right],
                    "judge": "package",
                    "rationale": "The same relative path has two different files.",
                },
            ]
            (catalog / DECISIONS_PATH.name).write_text(
                "".join(json.dumps(item) + "\n" for item in decisions),
                encoding="utf-8",
            )
            served = cards_for_search(cards, root)
            ids = [card["id"] for card in served]
            self.assertEqual(ids, [canonical, left, right, kept])
            review = next(card for card in served if card["id"] == canonical)
            self.assertEqual([source["occurrence_id"] for source in review["sources"]], [canonical])
            self.assertEqual(review["provenance"]["conflict_note"], "")
            scan_ids = {card["id"] for card in served if card["name"] == "scan"}
            self.assertEqual(scan_ids, {left, right})

            clear_finder_cache()
            loaded = call_tool(LOAD, {"skill_id": canonical}, root=root)
            self.assertIn("Canonical review steps.", loaded["text"])
            self.assertNotIn("Old review steps.", loaded["text"])
            left_body = call_tool(LOAD, {"skill_id": left}, root=root)["text"]
            right_body = call_tool(LOAD, {"skill_id": right}, root=root)["text"]
            self.assertIn("Left scan steps.", left_body)
            self.assertNotIn("Right scan steps.", left_body)
            self.assertIn("Right scan steps.", right_body)
            self.assertNotIn("Left scan steps.", right_body)
            found = call_tool(FIND, {"task": "review a pull request"}, root=root)
            found_ids = [card["id"] for card in found["cards"]]
            self.assertIn(canonical, found_ids)
            self.assertNotIn("combined::review", found_ids)
