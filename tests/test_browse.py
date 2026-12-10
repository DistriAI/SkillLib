import tempfile
import unittest
from pathlib import Path

from skilllib.browse import write_browse_site


class BrowseTests(unittest.TestCase):
    def test_pages_link_a_skill_back_to_its_repositories(self) -> None:
        index = {
            "domains": [
                {
                    "name": "documents",
                    "scenarios": [
                        {
                            "name": "pdf",
                            "skills": [
                                {
                                    "name": "pdf",
                                    "kind": "combined",
                                    "rationale": "The copies disagree.",
                                    "leader": {"role": "combined", "instruction": "Use either copy."},
                                    "variants": [
                                        {
                                            "role": "peer",
                                            "repository": "anthropics/skills",
                                            "path": "skills/pdf/SKILL.md",
                                            "html_url": "https://github.com/anthropics/skills",
                                        },
                                        {
                                            "role": "peer",
                                            "repository": "openai/skills",
                                            "path": "skills/.curated/pdf/SKILL.md",
                                            "html_url": "https://github.com/openai/skills",
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ]
        }
        index["domains"][0]["scenarios"][0]["skills"].append(
            {
                "name": "notes",
                "kind": "separate",
                "rationale": "This skill name occurs once, so it stays a separate skill.",
                "leader": {"occurrence_id": "acme/skills::skills/notes/SKILL.md", "repository": "acme/skills", "path": "skills/notes/SKILL.md"},
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp)
            counts = write_browse_site(
                index,
                destination,
                {"acme/skills::skills/notes/SKILL.md": "Write a short note."},
                {
                    "pdf": {
                        "name": "pdf",
                        "relation": "incompatible",
                        "file_relation": "byte_conflict",
                        "rationale": "The same relative path has two different files.",
                    }
                },
            )
            root = (destination / "index.html").read_text(encoding="utf-8")
            skill = (destination / "documents" / "pdf" / "pdf.html").read_text(encoding="utf-8")
            separate = (destination / "documents" / "pdf" / "notes.html").read_text(encoding="utf-8")
            scenario = (destination / "documents" / "pdf" / "index.html").read_text(encoding="utf-8")
            packages = (destination / "packages" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(counts["domains"], 1)
        self.assertIn("documents/index.html", root)
        self.assertIn("packages/index.html", root)
        self.assertIn("https://github.com/anthropics/skills", skill)
        self.assertIn("https://github.com/openai/skills", skill)
        self.assertIn('href="../../index.html"', skill)
        self.assertIn("Served kind: combined", skill)
        self.assertIn("Package relation", skill)
        self.assertIn("File check: byte_conflict", skill)
        self.assertIn("does not rename that kind", skill)
        self.assertNotIn("Package relation", separate)
        self.assertIn("incompatible", scenario)
        self.assertIn("Write a short note.", separate)
        self.assertIn("This skill name occurs once, so it stays a separate skill.", separate)
        self.assertIn("byte_conflict", packages)
        self.assertIn("Search still offers those kinds.", packages)
        self.assertIn("not a second overlap type", packages)


if __name__ == "__main__":
    unittest.main()
