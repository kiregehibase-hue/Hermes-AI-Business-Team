import tempfile
import unittest
from pathlib import Path

from integrations.skill_catalog import SkillCatalog
from integrations.skill_evaluator import SkillEvaluator


class SkillEvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.skill_dir = self.root / "sample-skill"
        self.skill_dir.mkdir()

        (self.skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: Sample Skill\n"
            "description: A test skill for evaluation.\n"
            "license: MIT\n"
            "platforms:\n"
            "  - windows\n"
            "---\n"
            "# Sample Skill\n",
            encoding="utf-8",
        )

        self.evaluator = SkillEvaluator()

    def tearDown(self):
        self.temp_dir.cleanup()

    def get_skill(self, **catalog_options):
        snapshot = SkillCatalog(
            [self.root], **catalog_options
        ).discover()
        self.assertEqual(len(snapshot.skills), 1)
        return snapshot.skills[0]

    def test_evaluation_contains_all_required_categories(self):
        result = self.evaluator.evaluate(self.get_skill())

        expected = {
            "metadata",
            "provenance",
            "license",
            "platform_compatibility",
            "maintenance",
            "dependencies",
            "security",
            "duplication",
            "capability_fit",
            "business_value",
            "trust",
        }

        self.assertEqual(
            {finding.category for finding in result.findings},
            expected,
        )

    def test_local_provenance_does_not_claim_external_authentication(self):
        result = self.evaluator.evaluate(self.get_skill())

        self.assertEqual(
            result.finding("provenance").status,
            "verified",
        )

    def test_external_provenance_remains_unverified(self):
        skill = self.get_skill(
            source_kind="nvidia",
            source_uri="https://github.com/NVIDIA/example",
        )
        result = self.evaluator.evaluate(skill)

        self.assertEqual(
            result.finding("provenance").status,
            "declared_unverified",
        )

    def test_declared_license_and_platform_are_not_verified(self):
        result = self.evaluator.evaluate(self.get_skill())

        self.assertEqual(
            result.finding("license").status,
            "declared_unverified",
        )
        self.assertEqual(
            result.finding("platform_compatibility").status,
            "declared_unverified",
        )

    def test_security_and_dependencies_start_unassessed(self):
        result = self.evaluator.evaluate(self.get_skill())

        self.assertEqual(
            result.finding("security").status,
            "not_assessed",
        )
        self.assertEqual(
            result.finding("dependencies").status,
            "not_declared",
        )

    def test_undeclared_dependencies_are_distinguished(self):
        skill = self.get_skill()
        result = self.evaluator.evaluate(skill)
        finding = result.finding("dependencies")

        self.assertEqual(finding.status, "not_declared")
        self.assertIn("No dependency declaration", finding.detail)

    def test_declared_dependencies_remain_unverified(self):
        skill_dir = self.skill_dir
        (skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: Sample Skill\n"
            "description: A test skill for evaluation.\n"
            "dependencies:\n"
            "  - requests\n"
            "  - pydantic\n"
            "---\n"
            "# Sample Skill\n",
            encoding="utf-8",
        )

        result = self.evaluator.evaluate(self.get_skill())
        finding = result.finding("dependencies")

        self.assertEqual(finding.status, "declared_unverified")
        self.assertIn("requests", finding.detail)
        self.assertIn("pydantic", finding.detail)
        self.assertIn("not been verified", finding.detail)

    def test_explicitly_empty_dependencies_remain_unverified(self):
        (self.skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: Sample Skill\n"
            "description: A test skill for evaluation.\n"
            "dependencies: []\n"
            "---\n"
            "# Sample Skill\n",
            encoding="utf-8",
        )

        result = self.evaluator.evaluate(self.get_skill())
        finding = result.finding("dependencies")

        self.assertEqual(finding.status, "declared_unverified")
        self.assertIn("declaration is empty", finding.detail)
        self.assertIn("runtime dependencies", finding.detail)

    def test_dependency_declaration_never_enables_loading(self):
        skill = self.get_skill()
        result = self.evaluator.evaluate(skill)

        self.assertTrue(result.approval_required)
        self.assertFalse(result.load_eligible)

    def test_evaluation_never_approves_or_enables_loading(self):
        result = self.evaluator.evaluate(self.get_skill())

        self.assertTrue(result.approval_required)
        self.assertFalse(result.load_eligible)


if __name__ == "__main__":
    unittest.main()
