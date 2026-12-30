import unittest

from business.team_blueprint import SpecialistRole, TeamBlueprint


class TeamBlueprintTests(unittest.TestCase):

    def make_role(self, role_id, name, capability):
        return SpecialistRole(
            role_id=role_id,
            name=name,
            responsibilities=(f"Handle {name.lower()} work",),
            capabilities=(capability,),
            skill_ids=(),
        )

    def make_blueprint(self, industry="marine_biology"):
        return TeamBlueprint(
            team_id="ocean_ai",
            display_name="Ocean AI Team",
            industry=industry,
            mission="Build a profitable ocean research business",
            description="Research and commercialize useful ocean insights",
            roles=(
                self.make_role("research", "Research Specialist", "research"),
                self.make_role("sales", "Sales Specialist", "sales"),
                self.make_role("delivery", "Delivery Specialist", "delivery"),
            ),
            workflows=("research_to_product", "customer_delivery"),
            revenue_streams=("research_contracts", "data_products"),
            kpis=("monthly_revenue", "customer_retention"),
        )

    def test_accepts_arbitrary_industry(self):
        blueprint = self.make_blueprint("unusual_future_industry")
        self.assertEqual(blueprint.industry, "unusual_future_industry")

    def test_generates_one_agent_per_specialist_role(self):
        definitions = self.make_blueprint().to_agent_definitions()

        self.assertEqual(len(definitions), 3)
        self.assertEqual(
            {agent.agent_id for agent in definitions},
            {
                "ocean_ai_research",
                "ocean_ai_sales",
                "ocean_ai_delivery",
            },
        )

    def test_agents_receive_team_capability(self):
        definitions = self.make_blueprint().to_agent_definitions()

        for agent in definitions:
            self.assertIn("team:ocean_ai", agent.capabilities)

    def test_preserves_role_capabilities_and_skills(self):
        role = SpecialistRole(
            "analysis", "Analysis Specialist",
            ("Analyze evidence",),
            ("analysis", "reporting"),
            ("data_analysis",),
            3,
        )
        blueprint = TeamBlueprint(
            "science_team", "Science Team", "science",
            "Create useful scientific services", "Scientific operations",
            (role,), (), (), (),
        )

        agent = blueprint.to_agent_definitions()[0]
        self.assertEqual(agent.capabilities[:2], ("analysis", "reporting"))
        self.assertEqual(agent.skill_ids, ("data_analysis",))
        self.assertEqual(agent.max_concurrency, 3)

    def test_rejects_duplicate_role_ids(self):
        role = self.make_role("research", "Research", "research")
        with self.assertRaisesRegex(ValueError, "Duplicate specialist"):
            TeamBlueprint(
                "duplicate_team", "Duplicate Team", "any industry",
                "Mission", "Description", (role, role), (), (), (),
            )

    def test_rejects_empty_roles(self):
        with self.assertRaisesRegex(ValueError, "at least one"):
            TeamBlueprint(
                "empty_team", "Empty Team", "any industry",
                "Mission", "Description", (), (), (), (),
            )

    def test_rejects_invalid_concurrency(self):
        with self.assertRaisesRegex(ValueError, "positive integer"):
            SpecialistRole(
                "worker", "Worker", ("Work",), ("work",),
                max_concurrency=0,
            )

    def test_rejects_invalid_team_id(self):
        with self.assertRaisesRegex(ValueError, "Invalid team_id"):
            TeamBlueprint(
                "Invalid ID", "Team", "any industry",
                "Mission", "Description",
                (self.make_role("worker", "Worker", "work"),),
                (), (), (),
            )


if __name__ == "__main__":
    unittest.main()
