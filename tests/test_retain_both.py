"""Load serves the script copy whose frozen output the task names."""

import json
import tempfile
import unittest
from pathlib import Path

from skilllib.sorting.retain_both import annotate_search, apply_retain_both, load_alternatives, select_version


class RetainBothTests(unittest.TestCase):
    def test_a_requested_output_selects_that_copy(self) -> None:
        versions = [
            {"hash": "aaa", "path": "", "relative": "scripts/run.py", "output": "usage: alpha tool"},
            {"hash": "bbb", "path": "", "relative": "scripts/run.py", "output": "usage: beta tool"},
        ]
        chosen = select_version(versions, "usage: beta tool")
        self.assertEqual(chosen["hash"], "bbb")
        served = apply_retain_both({"name": "demo", "text": "leader"}, "bbb", versions)
        self.assertTrue(served["success"])
        self.assertEqual(served["served_copy"]["hash"], "bbb")
        self.assertEqual(len(served["alternatives"]), 2)

    def test_an_unknown_output_is_refused(self) -> None:
        versions = [
            {"hash": "aaa", "path": "", "relative": "scripts/run.py", "output": "usage: alpha"},
            {"hash": "bbb", "path": "", "relative": "scripts/run.py", "output": "usage: beta"},
        ]
        served = apply_retain_both({"name": "demo", "text": "leader"}, "neither", versions)
        self.assertFalse(served["success"])
        self.assertIn("required_output", served["error"])

    def test_search_lists_both_copies_only_for_a_retained_name(self) -> None:
        versions = {
            "video-downloader": [
                {"hash": "aaa", "relative": "scripts/download_video.py", "output": "usage: https only"},
                {"hash": "bbb", "relative": "scripts/download_video.py", "output": "usage: any url"},
            ]
        }
        cards = annotate_search(
            [{"id": "one", "name": "video-downloader"}, {"id": "two", "name": "solo"}],
            versions,
        )
        self.assertTrue(cards[0]["retain_both"])
        self.assertEqual([item["hash"] for item in cards[0]["alternatives"]], ["aaa", "bbb"])
        self.assertNotIn("retain_both", cards[1])

    def test_only_differing_outputs_are_indexed(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "script-oracle.json"
            path.write_text(json.dumps({
                "results": [
                    {
                        "name": "kept",
                        "relative": "scripts/run.py",
                        "decision": "different_output",
                        "versions": [
                            {"hash": "aaa", "path": "/tmp/a.py", "run": {"status": "started", "output": "alpha"}},
                            {"hash": "bbb", "path": "/tmp/b.py", "run": {"status": "started", "output": "beta"}},
                        ],
                    },
                    {
                        "name": "same",
                        "relative": "scripts/run.py",
                        "decision": "same_output",
                        "versions": [
                            {"hash": "ccc", "path": "/tmp/c.py", "run": {"status": "started", "output": "same"}},
                            {"hash": "ddd", "path": "/tmp/d.py", "run": {"status": "started", "output": "same"}},
                        ],
                    },
                ]
            }), encoding="utf-8")
            indexed = load_alternatives(path)
        self.assertEqual(set(indexed), {"kept"})
        self.assertEqual({item["hash"] for item in indexed["kept"]}, {"aaa", "bbb"})


if __name__ == "__main__":
    unittest.main()
