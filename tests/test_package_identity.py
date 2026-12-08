import unittest
from pathlib import Path

from skilllib.sorting.package_identity import classify, manifest, superset_index


def _skill(root: Path, name: str, script: str | None, extra: str | None = None) -> Path:
    directory = root / name
    (directory / "scripts").mkdir(parents=True)
    (directory / "SKILL.md").write_text("Run `scripts/run.py`.\n", encoding="utf-8")
    (directory / "LICENSE").write_text("MIT\n", encoding="utf-8")
    if script is not None:
        (directory / "scripts" / "run.py").write_text(script, encoding="utf-8")
    if extra is not None:
        (directory / "scripts" / "extra.py").write_text(extra, encoding="utf-8")
    return directory


class PackageIdentityTest(unittest.TestCase):
    def test_same_bytes_are_equivalent_and_a_license_is_ignored(self):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            left = _skill(base, "a", "print(1)\n")
            right = _skill(base, "b", "print(1)\n")
            (right / "LICENSE").write_text("Apache\n", encoding="utf-8")
            manifests = [manifest(left), manifest(right)]
            self.assertEqual(classify(manifests), "file_equivalent")
            self.assertEqual(superset_index(manifests), 0)

    def test_different_bytes_at_one_path_conflict(self):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            manifests = [manifest(_skill(base, "a", "print(1)\n")), manifest(_skill(base, "b", "print(2)\n"))]
            self.assertEqual(classify(manifests), "byte_conflict")

    def test_a_strict_file_subset_serves_the_superset(self):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            manifests = [
                manifest(_skill(base, "a", "print(1)\n")),
                manifest(_skill(base, "b", "print(1)\n", extra="print(3)\n")),
            ]
            self.assertEqual(classify(manifests), "file_superset")
            self.assertEqual(superset_index(manifests), 1)

    def test_disjoint_scripts_stay_eligible_for_a_text_decision(self):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            left = base / "a"
            right = base / "b"
            (left / "scripts").mkdir(parents=True)
            (right / "scripts").mkdir(parents=True)
            (left / "SKILL.md").write_text("Run `scripts/one.py`.\n", encoding="utf-8")
            (right / "SKILL.md").write_text("Run `scripts/two.py`.\n", encoding="utf-8")
            (left / "scripts" / "one.py").write_text("print(1)\n", encoding="utf-8")
            (right / "scripts" / "two.py").write_text("print(2)\n", encoding="utf-8")
            self.assertEqual(classify([manifest(left), manifest(right)]), "file_disjoint")

    def test_a_missing_checkout_is_unresolved(self):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            self.assertEqual(classify([manifest(_skill(base, "a", "print(1)\n")), None]), "unresolved")

    def test_text_only_packages_have_no_file_conflict(self):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            left = base / "a"
            right = base / "b"
            left.mkdir()
            right.mkdir()
            (left / "SKILL.md").write_text("Look around.\n", encoding="utf-8")
            (right / "SKILL.md").write_text("Look around carefully.\n", encoding="utf-8")
            self.assertEqual(classify([manifest(left), manifest(right)]), "text_only")


if __name__ == "__main__":
    unittest.main()
