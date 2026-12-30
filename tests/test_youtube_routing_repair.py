import json
import unittest
from types import SimpleNamespace

from master.business_coordinator import BusinessCoordinator
from teams.youtube_content import YouTubeRequestError


class YouTubeRoutingTests(unittest.TestCase):
    def setUp(self):
        self.coordinator = object.__new__(BusinessCoordinator)
        self.topic = "A fictional signal"
        self.spec = {"instructions": "Prepare the script.", "required_capabilities": ["youtube:production"]}

    def test_production_request_is_not_parsed_as_research(self):
        workflow = {"team_id": "youtube_content", "request_payload": {
            "schema_version": 1, "workflow": "youtube_production", "topic": self.topic}}
        self.assertEqual(self.coordinator._build_task_description(workflow, self.spec), self.spec["instructions"])

    def test_production_rejects_wrong_workflow(self):
        workflow = {"team_id": "youtube_content", "request_payload": {
            "schema_version": True, "workflow": "youtube_production", "topic": self.topic}}
        with self.assertRaises(YouTubeRequestError):
            self.coordinator._build_task_description(workflow, self.spec)

    def test_research_plan_result_is_validated_as_evidence(self):
        research = {"topic": self.topic, "status": "research_collected", "verification_status": "not_performed",
                    "discovered_count": 1, "extraction_attempt_count": 1, "extracted_count": 1,
                    "sources": [{"title": "Source", "url": "https://example.org/source"}],
                    "extracted_sources": [{"url": "https://example.org/source", "fetch_status": "content_extracted",
                                           "extracted_text": "x" * 250, "content_length": 250,
                                           "evidence_status": "extracted_unverified"}]}
        workflow = {"team_id": "youtube_content", "request_payload": {
            "schema_version": 1, "workflow": "youtube_content", "topic": self.topic}}
        self.coordinator.master = SimpleNamespace(store=SimpleNamespace(get_business_workflow=lambda _: workflow))
        plan = {"status": "plan_created", "workflow": "youtube_content", "topic": self.topic,
                "completed_stages": ["research_brief"], "research_brief": research}
        self.assertEqual(self.coordinator._validate_youtube_research(json.dumps(plan), None, "wf"), research)
        plan["topic"] = "different"
        with self.assertRaises(ValueError):
            self.coordinator._validate_youtube_research(json.dumps(plan), None, "wf")


if __name__ == "__main__":
    unittest.main()
