import unittest

from business.business_planner import (
    BusinessPlanner,
    BusinessPlanningError,
)


def valid_plan(objective):
    return {
        "workflow_id": "market-entry",
        "objective": objective,
        "team": {
            "team_id": "market-team",
            "display_name": "Market Research Team",
            "industry": "Market Research",
            "mission": "Research and validate profitable opportunities.",
            "description": "A team that evaluates market opportunities.",
            "roles": [
                {
                    "role_id": "researcher",
                    "name": "Market Researcher",
                    "responsibilities": ["Research customer demand"],
                    "capabilities": ["market_research"],
                    "skill_ids": [],
                    "max_concurrency": 1,
                }
            ],
            "workflows": ["market_validation"],
            "revenue_streams": ["Research services"],
            "kpis": ["Validated opportunities"],
        },
        "stages": ["research"],
        "stage_specs": {
            "research": {
                "role_id": "researcher",
                "title": "Research the market",
                "instructions": "Identify and evaluate customer demand.",
                "required_capabilities": ["market_research"],
                "max_retries": 2,
            }
        },
    }


class BusinessPlannerTests(unittest.TestCase):

    def test_creates_validated_plan(self):
        objective = "Find a profitable market opportunity"
        planner = BusinessPlanner(
            lambda requested, constraints, attempt: valid_plan(requested)
        )

        plan = planner.create_plan(objective)

        self.assertEqual(plan.objective, objective)
        self.assertEqual(plan.workflow_id, "market-entry")
        self.assertEqual(plan.stages, ("research",))
        self.assertEqual(plan.blueprint.team_id, "market-team")
        self.assertEqual(
            plan.stage_specs["research"]["role_id"],
            "researcher",
        )

    def test_retries_invalid_generated_plan(self):
        objective = "Validate a business opportunity"
        calls = []

        def generate(requested, constraints, attempt):
            calls.append(attempt)
            if attempt == 1:
                return {"invalid": True}
            return valid_plan(requested)

        planner = BusinessPlanner(generate)
        plan = planner.create_plan(objective)

        self.assertEqual(calls, [1, 2])
        self.assertEqual(plan.objective, objective)

    def test_stops_after_bounded_validation_attempts(self):
        calls = []
        planner = BusinessPlanner(
            lambda objective, constraints, attempt: (
                calls.append(attempt) or {"invalid": True}
            )
        )

        with self.assertRaises(BusinessPlanningError):
            planner.create_plan("Create a profitable business")

        self.assertEqual(calls, [1, 2])

    def test_rejects_objective_mismatch(self):
        planner = BusinessPlanner(
            lambda objective, constraints, attempt: valid_plan(
                "A different objective"
            )
        )

        with self.assertRaises(BusinessPlanningError):
            planner.create_plan("Build a profitable business")

    def test_rejects_missing_stage_capability(self):
        objective = "Research a market"
        data = valid_plan(objective)
        data["stage_specs"]["research"]["required_capabilities"] = [
            "unapproved_capability"
        ]
        planner = BusinessPlanner(
            lambda requested, constraints, attempt: data
        )

        with self.assertRaises(BusinessPlanningError):
            planner.create_plan(objective)

    def test_rejects_empty_stage_specs(self):
        objective = "Research a profitable market"
        data = valid_plan(objective)
        data["stage_specs"] = {}

        planner = BusinessPlanner(
            lambda requested, constraints, attempt: data
        )

        with self.assertRaisesRegex(
            BusinessPlanningError, "explicit specialist assignment"
        ):
            planner.create_plan(objective)

    def test_rejects_empty_objective(self):
        planner = BusinessPlanner(
            lambda objective, constraints, attempt: valid_plan(objective)
        )

        with self.assertRaises(BusinessPlanningError):
            planner.create_plan("   ")

    def test_rejects_non_callable_generator(self):
        with self.assertRaises(BusinessPlanningError):
            BusinessPlanner(None)

    def test_rejects_non_mapping_constraints(self):
        planner = BusinessPlanner(
            lambda objective, constraints, attempt: valid_plan(objective)
        )

        with self.assertRaises(BusinessPlanningError):
            planner.create_plan("Research a market", constraints=[])


if __name__ == "__main__":
    unittest.main()
