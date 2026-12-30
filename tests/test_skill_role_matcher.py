import hashlib
import tempfile
import unittest
from pathlib import Path

from business.team_blueprint import SpecialistRole
from integrations.skill_catalog import SkillCatalog
from integrations.skill_role_matcher import SkillRoleMatcher


class SkillRoleMatcherTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.skill_dir = self.root / "market-research"
        self.skill_dir.mkdir()
        self.skill_file = self.skill_dir / "SKILL.md"
        self.write_skill(
            "# Market Research\n"
            "Conduct market sizing, competitive analysis and "
            "investor due diligence.\n"
            "Use sourced evidence for business decisions.\n"
        )
        self.matcher = SkillRoleMatcher()
        self.role = SpecialistRole(
            role_id="market-analyst",
            name="Market Analyst",
            responsibilities=(
                "Conduct market research and competitor analysis",
                "Prepare investor due diligence",
            ),
            capabilities=(
                "market sizing",
                "competitive analysis",
                "business decisions",
            ),
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_skill(self, body):
        self.skill_file.write_text(
            "---\n"
            "name: market-research\n"
            "description: Market sizing and competitor research.\n"
            "---\n"
            + body,
            encoding="utf-8",
        )

    def get_skill(self):
        snapshot = SkillCatalog([self.root]).discover()
        self.assertEqual(len(snapshot.skills), 1)
        self.assertEqual(snapshot.errors, ())
        return snapshot.skills[0]

    def test_relevant_skill_matches_dynamic_role(self):
        result = self.matcher.match(self.get_skill(), self.role)

        self.assertEqual(result.skill_id, "market-research")
        self.assertEqual(result.role_id, "market-analyst")
        self.assertGreater(result.relevance_score, 0)
        self.assertIn("market", result.matched_terms)
        self.assertIn("analysis", result.matched_terms)

    def test_match_evidence_identifies_source_fields(self):
        result = self.matcher.match(self.get_skill(), self.role)

        self.assertTrue(result.evidence)
        self.assertTrue(
            any("skill_text" in item for item in result.evidence)
        )

    def test_unmatched_role_terms_are_reported(self):
        result = self.matcher.match(self.get_skill(), self.role)

        self.assertTrue(result.unmatched_role_terms)

    def test_irrelevant_skill_has_zero_match(self):
        self.skill_file.write_text(
            "---\n"
            "name: gardening\n"
            "description: Gardening and plant care instructions.\n"
            "---\n"
            "# Gardening\n"
            "Grow flowers, prune trees and prepare garden soil.\n",
            encoding="utf-8",
        )
        result = self.matcher.match(self.get_skill(), self.role)

        self.assertEqual(result.relevance_score, 0)
        self.assertEqual(result.matched_terms, ())

    def test_match_does_not_claim_verified_capability(self):
        result = self.matcher.match(self.get_skill(), self.role)

        self.assertEqual(result.assessment_type, "heuristic_text_match")
        self.assertFalse(result.capability_verified)

    def test_changed_skill_content_is_rejected(self):
        skill = self.get_skill()
        self.skill_file.write_text(
            self.skill_file.read_text(encoding="utf-8")
            + "\nChanged after cataloguing.\n",
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ValueError, "changed since cataloguing"):
            self.matcher.match(skill, self.role)

    def test_path_outside_discovery_root_is_rejected(self):
        skill = self.get_skill()
        outside = self.root.parent / "outside-skill.md"
        try:
            outside.write_text("untrusted content", encoding="utf-8")
            from dataclasses import replace

            escaped_skill = replace(skill, path=outside)
            with self.assertRaisesRegex(ValueError, "Cannot assess skill"):
                self.matcher.match(escaped_skill, self.role)
        finally:
            outside.unlink(missing_ok=True)

    def test_malformed_role_text_is_rejected(self):
        from types import SimpleNamespace

        invalid_role = SimpleNamespace(
            role_id="invalid-role",
            name="Invalid Role",
            responsibilities=("valid responsibility", 123),
            capabilities=("valid capability",),
        )
        with self.assertRaisesRegex(ValueError, "non-empty strings"):
            self.matcher.match(self.get_skill(), invalid_role)
    def test_non_skill_record_is_rejected(self):
        with self.assertRaises(TypeError):
            self.matcher.match(object(), self.role)


if __name__ == "__main__":
    unittest.main()



