import json
import tempfile
import unittest
from pathlib import Path

from skilllib.sorting.enrich import enrich_cards, is_thin
from skilllib.sorting.families import build_task_families, heuristic_namer, write_family_pages
from skilllib.sorting.finder import Finder
from skilllib.sorting.links import extract_links, link_cards
from skilllib.sorting.promptpack import render_prompt


def card(skill_id, name, **overrides):
    base = {
        "schema_version": "1",
        "id": skill_id,
        "name": name,
        "aliases": [name],
        "kind": "separate",
        "description": "",
        "positive_scope": [],
        "negative_scope": [],
        "inputs": [],
        "outputs": [],
        "domains": ["science"],
        "scenario": name,
        "preconditions": [],
        "side_effects": ["read-only"],
        "provenance": {"conflict_note": "", "peer_ids": []},
        "body": {"cache_path": f"cache/skills/acme/skills/{name}/SKILL.md", "present": True, "sha256": name, "scripts_checked_out": False},
        "sources": [
            {
                "role": "leader",
                "repository": "acme/skills",
                "path": f"skills/{name}/SKILL.md",
                "cache_path": f"cache/skills/acme/skills/{name}/SKILL.md",
                "present": True,
            }
        ],
    }
    base.update(overrides)
    return base


class EnrichTests(unittest.TestCase):
    def test_thin_means_a_body_missing_scope_or_io(self) -> None:
        self.assertFalse(is_thin(card("a", "a", body={"present": False})))
        full = card("a", "a", description="Do a thing.", negative_scope=["other"], inputs=["x"])
        self.assertFalse(is_thin(full))
        self.assertTrue(is_thin(card("a", "a", description="Do a thing.", negative_scope=["other"])))

    def test_fill_keeps_existing_text_and_reuses_a_saved_call(self) -> None:
        class Client:
            def __init__(self):
                self.calls = 0

            def complete(self, messages, max_tokens=800):
                self.calls += 1
                return json.dumps(
                    {
                        "description": "Invented description",
                        "positive_scope": ["ranked gene list"],
                        "negative_scope": ["raw counts"],
                        "inputs": ["gene list"],
                        "outputs": ["plot"],
                    }
                )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text_path = root / "cache/skills/acme/skills/gsea/SKILL.md"
            text_path.parent.mkdir(parents=True)
            text_path.write_text("---\nname: gsea\ndescription: Run GSEA.\n---\n", encoding="utf-8")
            target = card(
                "acme::gsea",
                "gsea",
                description="Run GSEA.",
                body={"cache_path": "cache/skills/acme/skills/gsea/SKILL.md", "present": True, "sha256": "abc", "scripts_checked_out": False},
            )
            client = Client()
            summary = enrich_cards([target], root, client, max_cards=5)
            self.assertEqual(target["description"], "Run GSEA.")
            self.assertEqual(target["negative_scope"], ["raw counts"])
            self.assertEqual(summary["enrich"]["filled"], 1)
            target["negative_scope"] = []
            target["inputs"] = []
            target["outputs"] = []
            target["positive_scope"] = []
            enrich_cards([target], root, client, max_cards=5)
            self.assertEqual(client.calls, 1)
            self.assertEqual(target["negative_scope"], ["raw counts"])


class FamilyTests(unittest.TestCase):
    def test_product_skills_skip_families(self) -> None:
        cards = [
            card("g1", "gmail-automation", domains=["agent-tooling"], scenario="gmail-automation"),
            card("g2", "gmail-send", domains=["agent-tooling"], scenario="gmail-send"),
            card("m1", "gsea", domains=["science"], scenario="gene-set-enrichment", description="Ranked genes."),
        ]
        document = build_task_families(cards, name_family=heuristic_namer)
        products = {row["product"]: row["skill_ids"] for row in document["exact"]}
        self.assertEqual(products["gmail"], ["g1", "g2"])
        science = document["domains"][0]
        self.assertEqual(science["name"], "science")
        self.assertEqual(science["families"][0]["skill_ids"], ["m1"])
        with tempfile.TemporaryDirectory() as tmp:
            page = write_family_pages(document, Path(tmp))
            self.assertIn("science", page.read_text(encoding="utf-8"))


class FinderTests(unittest.TestCase):
    def test_exact_product_and_negative_scope(self) -> None:
        gsea = card(
            "combined::gsea",
            "gsea",
            description="Test a ranked gene list with GSEA.",
            positive_scope=["Running GSEA on a ranked gene list"],
            negative_scope=["Differential expression on raw expression matrices"],
            kind="combined",
        )
        gmail = card(
            "combined::gmail-automation",
            "gmail-automation",
            domains=["agent-tooling"],
            scenario="gmail-automation",
            description="Automate Gmail send and reply.",
        )
        families = {
            "exact": [{"product": "gmail", "skill_ids": [gmail["id"]]}],
            "domains": [
                {
                    "name": "science",
                    "families": [
                        {
                            "name": "gene-sets",
                            "definition": "Gene set enrichment on ranked lists.",
                            "skill_ids": [gsea["id"]],
                        }
                    ],
                }
            ],
        }
        finder = Finder([gsea, gmail], families)
        ranked = finder.find("Run GSEA on a ranked gene list", domain="science")["cards"]
        self.assertEqual(ranked[0]["name"], "gsea")
        self.assertEqual(ranked[0]["family"], "gene-sets")
        rejected = finder.find("Run differential expression on a raw expression matrix", domain="science")["cards"]
        self.assertNotIn("gsea", [item["name"] for item in rejected])
        mailed = finder.find("Automate Gmail to send a reply")["cards"]
        self.assertEqual(mailed[0]["name"], "gmail-automation")
        self.assertEqual(finder.find("Fold an origami crane")["cards"], [])

    def test_find_fills_frontmatter_before_ranking(self) -> None:
        thin = card("acme::pid", "speed-controller", description="", positive_scope=[])
        rich = card(
            "acme::generic",
            "traffic-model",
            description="Adaptive cruise control for vehicle traffic displays and planning charts.",
            positive_scope=["Plan a traffic display"],
        )
        body = (
            "---\n"
            "name: speed-controller\n"
            "description: PID control loops for adaptive cruise control and vehicle speed.\n"
            "---\n"
            "# PID\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / thin["sources"][0]["cache_path"]
            path.parent.mkdir(parents=True)
            path.write_text(body, encoding="utf-8")
            fetched = {"called": False}

            def fetch(url, timeout):
                fetched["called"] = True
                raise OSError(url)

            ranked = Finder([thin, rich]).find(
                "adaptive cruise control and vehicle speed",
                root=root,
                fetch=fetch,
            )["cards"]
        self.assertEqual(ranked[0]["name"], "speed-controller")
        self.assertIn("adaptive cruise control", ranked[0]["description"])
        self.assertEqual(ranked[0]["positive_scope"], ["PID control loops for adaptive cruise control and vehicle speed."])
        self.assertGreater(ranked[0]["score"], ranked[1]["score"])
        self.assertFalse(fetched["called"])

    def test_find_fetches_a_missing_file_before_ranking(self) -> None:
        thin = card("acme::pid", "speed-controller", description="", positive_scope=[])
        rich = card(
            "acme::generic",
            "traffic-model",
            description="Adaptive cruise control for vehicle traffic displays and planning charts.",
            positive_scope=["Plan a traffic display"],
        )
        body = (
            b"---\n"
            b"name: speed-controller\n"
            b"description: PID control loops for adaptive cruise control and vehicle speed.\n"
            b"---\n"
            b"# PID\n"
        )

        def fetch(url, timeout):
            return body

        with tempfile.TemporaryDirectory() as tmp:
            ranked = Finder([thin, rich]).find(
                "adaptive cruise control and vehicle speed",
                root=Path(tmp),
                fetch=fetch,
            )["cards"]
        self.assertEqual(ranked[0]["name"], "speed-controller")
        self.assertIn("PID control loops", ranked[0]["description"])

    def test_load_uses_a_prepared_checkout_instead_of_a_stored_gap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "cache/repos/acme/skills/skills/gsea"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("procedure\n", encoding="utf-8")
            (skill / "run.sh").write_text("echo\n", encoding="utf-8")
            target = card("acme::gsea", "gsea")
            target["applicability"] = {
                "gap": "Bundled files are named but not checked out (run.sh). Run: python -m skilllib visit acme/skills"
            }
            loaded = Finder([target]).load(root, "acme::gsea", fetch=self._fail_fetch)
        self.assertIn("procedure", loaded["text"])
        self.assertNotIn("gap", loaded)
        self.assertTrue(loaded["scripts_checked_out"])
        self.assertEqual(loaded["directory"], str(skill))
        self.assertEqual(loaded["files"], ["SKILL.md", "run.sh"])

    def test_load_reports_missing_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "cache/skills/acme/skills/gsea/SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text("run gsea\n", encoding="utf-8")
            target = card("acme::gsea", "gsea")
            loaded = Finder([target]).load(root, "acme::gsea")
        self.assertIn("run gsea", loaded["text"])
        self.assertFalse(loaded["scripts_checked_out"])

    def test_load_reads_a_checkout_when_the_cache_flag_is_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "cache/repos/acme/skills/skills/gsea/SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text("from the checkout\n", encoding="utf-8")
            target = card("acme::gsea", "gsea")
            target["sources"][0]["present"] = False
            target["body"]["present"] = False
            loaded = Finder([target]).load(root, "acme::gsea", fetch=self._fail_fetch)
            self.assertIn("from the checkout", loaded["text"])
            self.assertNotIn("gap", loaded)
            cached = root / "cache/skills/acme/skills/skills/gsea/SKILL.md"
            self.assertEqual(cached.read_text(encoding="utf-8"), "from the checkout\n")

    def test_load_downloads_one_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = card("acme::gsea", "gsea")
            target["sources"][0]["present"] = False

            def fetch(url, timeout):
                self.assertIn("acme/skills", url)
                return b"downloaded procedure\n"

            loaded = Finder([target]).load(root, "acme::gsea", fetch=fetch)
            self.assertIn("downloaded procedure", loaded["text"])
            self.assertTrue((root / "cache/skills/acme/skills/skills/gsea/SKILL.md").is_file())

    def test_load_names_the_repository_when_the_file_cannot_be_obtained(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = card("acme::gsea", "gsea")
            target["sources"][0]["present"] = True
            loaded = Finder([target]).load(root, "acme::gsea", fetch=self._fail_fetch)
        self.assertEqual(loaded["text"], "")
        self.assertEqual(loaded["gap"], "acme/skills")
        self.assertTrue(loaded["missing_body"])

    @staticmethod
    def _fail_fetch(url, timeout):
        raise OSError(f"no network for {url}")


class LinkTests(unittest.TestCase):
    def test_a_skill_file_names_requires_alternative_and_follows(self) -> None:
        names = {"report-writing", "triage-validation", "debugging-and-error-recovery", "offensive-osint", "bugcrowd-reporting", "web2-recon", "observability"}
        text = """
For the generic templates, use the `report-writing` skill. Before deciding to report, use `triage-validation`.

**NOT for:**
- Diagnosing a failure happening right now — use the `debugging-and-error-recovery` skill

## Related Skills & Chains

- **`offensive-osint`** — Workflow primitive: this skill produces the URL set; offensive-osint provides the probes.
"""
        found = extract_links(text, names, "bugcrowd-reporting")
        self.assertEqual(found["requires"], ["report-writing", "triage-validation"])
        self.assertEqual(found["alternative"], ["debugging-and-error-recovery"])
        self.assertEqual(found["follows"], ["offensive-osint"])

    def test_follows_pair_and_checkout_gap(self) -> None:
        recon = card(
            "recon",
            "web2-recon",
            description="Recon a web target and produce a URL set.",
            links={"requires": [], "alternative": [], "follows": ["offensive-osint"]},
        )
        osint = card(
            "osint",
            "offensive-osint",
            description="Apply offensive osint probes to a URL set from recon.",
        )
        found = Finder([recon, osint]).find("Recon a web target then apply offensive osint probes")
        self.assertEqual([step["name"] for step in found["pairs"][0]["steps"]], ["web2-recon", "offensive-osint"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "cache/skills/acme/skills/gsea/SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text("Run `Rscript scripts/main.R` after reading references/algorithm.md\n", encoding="utf-8")
            target = card("acme::gsea", "gsea", description="Run GSEA.")
            summary = link_cards([target], root)
            self.assertIn("scripts/main.R", target["applicability"]["bundled_files"])
            self.assertIn("python -m skilllib visit", target["applicability"]["gap"])
            loaded = Finder([target]).load(root, "acme::gsea")
            self.assertEqual(loaded["text"], "")
            self.assertIn("not checked out", loaded["gap"])
            self.assertNotIn("directory", loaded)
            self.assertGreater(summary["links"]["gaps"], 0)

    def test_a_named_file_elsewhere_in_the_repository_is_checked_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "cache/skills/acme/skills/gsea/SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("Read references/algorithm.md before the run.\n", encoding="utf-8")
            shared = root / "cache/repos/acme/skills/shared/references/algorithm.md"
            shared.parent.mkdir(parents=True)
            shared.write_text("steps\n", encoding="utf-8")
            (root / "cache/repos/acme/skills/skills/gsea").mkdir(parents=True)
            (root / "cache/repos/acme/skills/skills/gsea/SKILL.md").write_text(
                "Read references/algorithm.md before the run.\n", encoding="utf-8"
            )
            target = card("acme::gsea", "gsea", description="Run GSEA.")
            link_cards([target], root)
            self.assertEqual(target["applicability"]["gap"], "")
            self.assertTrue(target["applicability"]["checked_out"])
            loaded = Finder([target]).load(root, "acme::gsea")
            self.assertIn("algorithm.md", loaded["text"])
            self.assertNotIn("gap", loaded)
            self.assertTrue(loaded["scripts_checked_out"])
            self.assertEqual(
                loaded["directory"],
                str(root / "cache/repos/acme/skills/skills/gsea"),
            )
            self.assertIn("SKILL.md", loaded["files"])
            self.assertIn("../../shared/references/algorithm.md", loaded["files"])

    def test_load_returns_the_peer_that_is_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ready_dir = root / "cache/repos/acme/skills/skills/gsea"
            ready_dir.mkdir(parents=True)
            ready_text = "Run the ready copy.\nSee scripts/main.R\n"
            (ready_dir / "SKILL.md").write_text(ready_text, encoding="utf-8")
            (ready_dir / "scripts").mkdir()
            (ready_dir / "scripts/main.R").write_text("cat\n", encoding="utf-8")
            ready_cache = root / "cache/skills/acme/skills/gsea/SKILL.md"
            ready_cache.parent.mkdir(parents=True)
            ready_cache.write_text(ready_text, encoding="utf-8")
            missing_cache = root / "cache/skills/other/skills/gsea/SKILL.md"
            missing_cache.parent.mkdir(parents=True)
            missing_cache.write_text("Run the other copy.\nSee scripts/main.R\n", encoding="utf-8")
            target = card(
                "combined::gsea",
                "gsea",
                kind="combined",
                description="Run GSEA.",
                sources=[
                    {
                        "role": "peer",
                        "repository": "acme/skills",
                        "path": "skills/gsea/SKILL.md",
                        "cache_path": "cache/skills/acme/skills/gsea/SKILL.md",
                        "present": True,
                    },
                    {
                        "role": "peer",
                        "repository": "other/skills",
                        "path": "skills/gsea/SKILL.md",
                        "cache_path": "cache/skills/other/skills/gsea/SKILL.md",
                        "present": True,
                    },
                ],
            )
            link_cards([target], root)
            self.assertIn("other/skills", target["applicability"]["gap"])
            self.assertNotIn("acme/skills", target["applicability"]["gap"])
            loaded = Finder([target]).load(root, "combined::gsea")
            self.assertIn("ready copy", loaded["text"])
            self.assertNotIn("other copy", loaded["text"])
            self.assertIn("other/skills", loaded["gap"])
            self.assertFalse(loaded["scripts_checked_out"])


class PromptTests(unittest.TestCase):
    def test_working_set_uses_the_description(self) -> None:
        target = card("combined::gsea", "gsea", description="Run GSEA on a ranked gene list.")
        text = render_prompt({target["id"]: target}, [target["id"]])
        self.assertIn("science:", text)
        self.assertIn("find_skills", text)
        self.assertIn("load_skill", text)
        self.assertIn("- gsea: Run GSEA on a ranked gene list.", text)
        self.assertIn("at most 3", text)


if __name__ == "__main__":
    unittest.main()
