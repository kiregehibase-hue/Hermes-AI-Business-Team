import json
import unittest
from types import SimpleNamespace

from teams.business_research_contracts import (
    CONTRACT_ID,
    build_market_definition_deliverable,
    validate_market_definition_deliverable,
    MarketDefinitionContractError,
)


def make_task():
    request = {
        "schema_version": 1,
        "workflow": "business_research",
        "business_unit": "digital_products",
        "objective": "Evaluate a digital product opportunity",
        "market": "AI productivity tools",
        "target_customer": "Small business owners",
        "geography": "United States",
        "research_questions": [
            "What customer problems remain unsolved?",
            "Which competitors serve this market?",
        ],
        "constraints": ["No paid research subscriptions"],
    }
    return SimpleNamespace(
        task_id="business-research-001",
        description=json.dumps(request),
        required_capabilities=("team:business_research",),
    )


class MarketDefinitionContractTests(unittest.TestCase):

    def test_valid_deliverable_is_built_and_validated(self):
        task = make_task()
        workflow_id = "workflow-market-001"

        deliverable = build_market_definition_deliverable(
            task, workflow_id
        )
        result = json.dumps(deliverable)

        validated = validate_market_definition_deliverable(
            result, task, workflow_id
        )

        self.assertEqual(validated["contract_id"], CONTRACT_ID)
        self.assertEqual(validated["workflow_id"], workflow_id)
        self.assertEqual(validated["task_id"], task.task_id)
        self.assertEqual(validated["status"], "draft")

    def test_wrong_workflow_id_is_rejected(self):
        task = make_task()
        result = json.dumps(
            build_market_definition_deliverable(task, "workflow-one")
        )

        with self.assertRaises(MarketDefinitionContractError):
            validate_market_definition_deliverable(
                result, task, "workflow-two"
            )

    def test_fabricated_verification_claim_is_rejected(self):
        task = make_task()
        deliverable = build_market_definition_deliverable(
            task, "workflow-one"
        )
        deliverable["provenance"]["market_claims_verified"] = True

        with self.assertRaises(MarketDefinitionContractError):
            validate_market_definition_deliverable(
                json.dumps(deliverable), task, "workflow-one"
            )

    def test_mismatched_request_field_is_rejected(self):
        task = make_task()
        deliverable = build_market_definition_deliverable(
            task, "workflow-one"
        )
        deliverable["market_definition"]["market"] = "Different market"

        with self.assertRaises(MarketDefinitionContractError):
            validate_market_definition_deliverable(
                json.dumps(deliverable), task, "workflow-one"
            )

    def test_extra_uncontracted_field_is_rejected(self):
        task = make_task()
        deliverable = build_market_definition_deliverable(
            task, "workflow-one"
        )
        deliverable["revenue_forecast"] = 1000000

        with self.assertRaises(MarketDefinitionContractError):
            validate_market_definition_deliverable(
                json.dumps(deliverable), task, "workflow-one"
            )

    def test_malformed_json_is_rejected(self):
        with self.assertRaises(MarketDefinitionContractError):
            validate_market_definition_deliverable(
                "{invalid", make_task(), "workflow-one"
            )

    def test_wrong_task_capability_is_rejected(self):
        task = make_task()
        task.required_capabilities = ("team:youtube_content",)

        with self.assertRaises(MarketDefinitionContractError):
            build_market_definition_deliverable(task, "workflow-one")


if __name__ == "__main__":
    unittest.main()
