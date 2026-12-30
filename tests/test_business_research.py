import json
import unittest
from types import SimpleNamespace

from teams.business_research import (
    STAGES,
    BusinessResearchError,
    build_plan,
    business_research_handler,
    parse_request,
)


def valid_request():
    return {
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


class FakeContext:
    def __init__(self, checkpoint=None):
        self.current = checkpoint
        self.saved = []

    def latest_checkpoint(self):
        return self.current

    def checkpoint(self, payload):
        self.current = {
            "payload": payload,
            "checkpoint_number": len(self.saved) + 1,
        }
        self.saved.append(payload)
        return self.current


class BusinessResearchTests(unittest.TestCase):

    def make_task(self, request=None, capabilities=("team:business_research",)):
        return SimpleNamespace(
            task_id="business-research-001",
            description=json.dumps(
                request if request is not None else valid_request()
            ),
            required_capabilities=capabilities,
        )

    def test_valid_request_is_parsed(self):
        parsed = parse_request(json.dumps(valid_request()))
        self.assertEqual(parsed["business_unit"], "digital_products")
        self.assertEqual(len(parsed["research_questions"]), 2)

    def test_arbitrary_business_industries_are_supported(self):
        for unit in ("digital_products", "healthcare", "education", "manufacturing"):
            request = valid_request()
            request["business_unit"] = unit
            with self.subTest(unit=unit):
                self.assertEqual(
                    parse_request(json.dumps(request))["business_unit"],
                    unit,
                )

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(BusinessResearchError):
            parse_request("{invalid")

    def test_non_object_request_is_rejected(self):
        with self.assertRaises(BusinessResearchError):
            parse_request("[]")

    def test_unsupported_schema_is_rejected(self):
        request = valid_request()
        request["schema_version"] = 2
        with self.assertRaises(BusinessResearchError):
            parse_request(json.dumps(request))

    def test_unsupported_workflow_is_rejected(self):
        request = valid_request()
        request["workflow"] = "youtube_content"
        with self.assertRaises(BusinessResearchError):
            parse_request(json.dumps(request))

    def test_empty_business_unit_is_rejected(self):
        request = valid_request()
        request["business_unit"] = "  "
        with self.assertRaises(BusinessResearchError):
            parse_request(json.dumps(request))

    def test_missing_or_empty_required_strings_are_rejected(self):
        for field in (
            "business_unit",
            "objective",
            "market",
            "target_customer",
            "geography",
        ):
            request = valid_request()
            request[field] = "  "
            with self.subTest(field=field):
                with self.assertRaises(BusinessResearchError):
                    parse_request(json.dumps(request))

    def test_research_questions_must_contain_one_to_twelve_strings(self):
        for questions in ([], [" "], ["valid", 123], ["Q"] * 13):
            request = valid_request()
            request["research_questions"] = questions
            with self.subTest(questions=questions):
                with self.assertRaises(BusinessResearchError):
                    parse_request(json.dumps(request))

    def test_constraints_are_validated(self):
        for constraints in ([" "], [123], ["x"] * 13):
            request = valid_request()
            request["constraints"] = constraints
            with self.subTest(constraints=constraints):
                with self.assertRaises(BusinessResearchError):
                    parse_request(json.dumps(request))

    def test_plan_contains_all_research_stages(self):
        plan = build_plan(valid_request())
        self.assertEqual(
            [stage["id"] for stage in plan["stages"]],
            list(STAGES),
        )
        self.assertEqual(
            plan["governance"]["external_research"],
            "not_performed",
        )
        self.assertEqual(
            plan["governance"]["spending"],
            "requires_human_approval",
        )

    def test_handler_creates_plan_without_claiming_research_completion(self):
        context = FakeContext()
        result = json.loads(
            business_research_handler(self.make_task(), context)
        )

        self.assertEqual(result["status"], "research_plan_created")
        self.assertEqual(result["completed_stages"], [])
        self.assertEqual(result["planned_stages"], list(STAGES))
        self.assertEqual(
            [stage["status"] for stage in result["stages"]],
            ["pending"] * len(STAGES),
        )
        self.assertEqual(context.saved, [])

    def test_handler_resumes_completed_checkpoint(self):
        request = valid_request()
        checkpoint = {
            "payload": {
                "workflow": "business_research",
                "schema_version": 1,
                "task_id": "business-research-001",
                "request": request,
                "completed_stages": list(STAGES),
            },
            "checkpoint_number": len(STAGES),
        }
        context = FakeContext(checkpoint)

        result = json.loads(
            business_research_handler(self.make_task(request), context)
        )

        self.assertEqual(result["completed_stages"], [])
        self.assertEqual(result["planned_stages"], list(STAGES))
        self.assertEqual(context.saved, [])

    def test_handler_rejects_checkpoint_for_another_task(self):
        request = valid_request()
        checkpoint = {
            "payload": {
                "workflow": "business_research",
                "schema_version": 1,
                "task_id": "another-task",
                "request": request,
                "completed_stages": [],
            }
        }

        with self.assertRaises(BusinessResearchError):
            business_research_handler(
                self.make_task(request),
                FakeContext(checkpoint),
            )

    def test_handler_rejects_duplicate_checkpoint_stages(self):
        request = valid_request()
        checkpoint = {
            "payload": {
                "workflow": "business_research",
                "schema_version": 1,
                "task_id": "business-research-001",
                "request": request,
                "completed_stages": [STAGES[0], STAGES[0]],
            }
        }

        with self.assertRaises(BusinessResearchError):
            business_research_handler(
                self.make_task(request),
                FakeContext(checkpoint),
            )

    def test_handler_builds_market_definition_for_bound_stage(self):
        class BoundContext:
            def workflow_binding(self):
                return {
                    "workflow_id": "business-workflow-001",
                    "stage": "market_definition",
                }

        from teams.business_research_contracts import (
            validate_market_definition_deliverable,
        )

        task = self.make_task()
        result = business_research_handler(task, BoundContext())
        validated = validate_market_definition_deliverable(
            result, task, "business-workflow-001"
        )

        self.assertEqual(validated["stage"], "market_definition")
        self.assertEqual(validated["status"], "draft")
        self.assertFalse(
            validated["provenance"]["external_research_performed"]
        )
        self.assertFalse(validated["provenance"]["market_claims_verified"])

    def test_handler_rejects_bound_stage_without_deliverable_contract(self):
        class BoundContext:
            def workflow_binding(self):
                return {
                    "workflow_id": "business-workflow-001",
                    "stage": "competitor_landscape",
                }

            def latest_checkpoint(self):
                raise AssertionError(
                    "Unsupported mapped stage must not fall back to planning."
                )

        with self.assertRaisesRegex(
            BusinessResearchError,
            "No executable deliverable contract",
        ):
            business_research_handler(
                self.make_task(),
                BoundContext(),
            )

    def test_handler_rejects_wrong_capability(self):
        task = self.make_task(
            capabilities=("team:youtube_content",)
        )

        with self.assertRaises(BusinessResearchError):
            business_research_handler(task, FakeContext())


if __name__ == "__main__":
    unittest.main()
