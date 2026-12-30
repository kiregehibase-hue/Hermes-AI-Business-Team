import tempfile
import unittest
from pathlib import Path

from business.team_blueprint import SpecialistRole
from integrations.skill_catalog import SkillCatalog
from integrations.skill_evaluator import SkillEvaluator
from integrations.skill_recommender import SkillRecommendationEngine
from integrations.skill_role_matcher import SkillRoleMatcher


class SkillRecommendationEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.skill_dir = self.root / "market-research"
        self.skill_dir.mkdir()

        self.skill_file = self.skill_dir / "SKILL.md"
        self.write_skill(
            "# Market Research\n"
            "Conduct market sizing and competitive analysis.\n"
            "Use sourced evidence for business decisions.\n"
        )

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

        self.engine = SkillRecommendationEngine(
            SkillEvaluator(),
            SkillRoleMatcher(),
            recommended_threshold=50,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_skill(self, body):
        self.skill_file.write_text(
            "---\n"
            "name: market-research\n"
            "description: Market sizing and competitor research.\n"
            "license: MIT\n"
            "platforms:\n"
            "  - windows\n"
            "---\n"
            + body,
            encoding="utf-8",
        )

    def get_snapshot(self):
        return SkillCatalog([self.root]).discover()

    def test_relevant_skill_is_recommended_for_human_review(self):
        report = self.engine.recommend(
            self.get_snapshot(), self.role
        )

        self.assertEqual(len(report.recommendations), 1)
        item = report.recommendations[0]

        self.assertEqual(item.status, "recommended")
        self.assertGreaterEqual(item.relevance_score, 50)
        self.assertTrue(item.approval_required)
        self.assertTrue(item.evaluation.approval_required)
        self.assertFalse(item.evaluation.load_eligible)

    def test_recommendation_does_not_claim_verified_capability(self):
        report = self.engine.recommend(
            self.get_snapshot(), self.role
        )

        item = report.recommendations[0]
        self.assertIn(
            "capability is not verified",
            item.reasons[0],
        )

    def test_unassessed_findings_are_exposed_as_review_flags(self):
        report = self.engine.recommend(
            self.get_snapshot(), self.role
        )

        item = report.recommendations[0]
        self.assertIn("security:not_assessed", item.review_flags)
        self.assertIn("trust:unreviewed", item.review_flags)

    def test_irrelevant_skill_is_not_recommended(self):
        self.skill_file.write_text(
            "---\n"
            "name: gardening\n"
            "description: Gardening and plant care instructions.\n"
            "---\n"
            "# Gardening\n"
            "Grow flowers and prune trees.\n",
            encoding="utf-8",
        )

        report = self.engine.recommend(
            self.get_snapshot(), self.role
        )

        self.assertEqual(
            report.recommendations[0].status,
            "not_recommended",
        )
        self.assertEqual(
            report.recommendations[0].relevance_score,
            0,
        )

    def test_catalog_errors_are_preserved(self):
        from integrations.skill_catalog import SkillCatalogSnapshot

        snapshot = SkillCatalogSnapshot(
            skills=self.get_snapshot().skills,
            errors=("one unreadable skill",),
        )

        report = self.engine.recommend(snapshot, self.role)
        self.assertEqual(
            report.catalog_errors,
            ("one unreadable skill",),
        )

    def test_invalid_snapshot_is_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.recommend(None, self.role)

    def test_invalid_role_is_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.recommend(self.get_snapshot(), None)

    def test_invalid_threshold_is_rejected(self):
        with self.assertRaises(ValueError):
            SkillRecommendationEngine(
                SkillEvaluator(),
                SkillRoleMatcher(),
                recommended_threshold=0,
            )


    def test_duplicate_skill_ids_require_review(self):
        duplicate_dir = self.root / "market-research-copy"
        duplicate_dir.mkdir()

        (duplicate_dir / "SKILL.md").write_text(
            "---\n"
            "name: market-research\n"
            "description: Market sizing and competitor research.\n"
            "---\n"
            "# Market Research\n"
            "Conduct market sizing and competitive analysis.\n",
            encoding="utf-8",
        )

        report = self.engine.recommend(
            self.get_snapshot(), self.role
        )

        self.assertEqual(len(report.recommendations), 2)

        for item in report.recommendations:
            self.assertEqual(item.status, "review_required")
            self.assertTrue(
                any("Duplicate skill ID" in reason
                    for reason in item.reasons)
            )


if __name__ == "__main__":
    unittest.main()
