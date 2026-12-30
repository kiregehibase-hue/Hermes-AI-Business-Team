import json
import unittest
from types import SimpleNamespace

from teams.youtube_content import (
    STAGES,
    YouTubeRequestError,
    build_plan,
    parse_request,
    youtube_content_handler,
)


def valid_request():
    return {
        "schema_version": 1,
        "workflow": "youtube_content",
        "channel_goal": "Plan a long-form YouTube video",
        "topic": "Your selected topic",
        "target_audience": "US audience",
        "target_duration_minutes": 10,
        "output_language": "English",
    }



class FakeResearchAdapter:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result or {
            "topic": "Your selected topic",
            "status": "research_collected",
            "discovered_count": 1,
            "extraction_attempt_count": 1,
            "extracted_count": 1,
            "sources": [{"url": "https://example.com/article", "title": "Example"}],
            "extracted_sources": [{
                "url": "https://example.com/article",
                "fetch_status": "content_extracted",
                "extracted_text": "A" * 250,
                "content_length": 250,
                "evidence_status": "extracted_unverified",
            }],
            "verification_status": "not_performed",
        }
        self.error = error

    def research(self, topic):
        self.calls.append(topic)
        if self.error is not None:
            raise self.error
        return self.result
class FakeContext:
    def __init__(self, checkpoint=None):
        self.saved = []
        self.current = checkpoint

    def latest_checkpoint(self):
        return self.current

    def checkpoint(self, payload):
        self.current = {
            "payload": payload,
            "checkpoint_number": len(self.saved) + 1,
        }
        self.saved.append(payload)
        return self.current


class YouTubeContentTests(unittest.TestCase):

    def make_task(self, request=None, capabilities=("team:youtube_content",)):
        return SimpleNamespace(
            task_id="youtube-test-001",
            description=json.dumps(request if request is not None else valid_request()),
            required_capabilities=capabilities,
        )

    def test_valid_request_is_parsed(self):
        parsed = parse_request(json.dumps(valid_request()))
        self.assertEqual(parsed["topic"], "Your selected topic")

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(YouTubeRequestError):
            parse_request("{invalid")

    def test_missing_field_is_rejected(self):
        request = valid_request()
        del request["topic"]
        with self.assertRaises(YouTubeRequestError):
            parse_request(json.dumps(request))

    def test_invalid_duration_is_rejected(self):
        for duration in (0, -1, 181, True, 10.5, "10"):
            request = valid_request()
            request["target_duration_minutes"] = duration
            with self.subTest(duration=duration):
                with self.assertRaises(YouTubeRequestError):
                    parse_request(json.dumps(request))

    def test_empty_topic_is_rejected(self):
        request = valid_request()
        request["topic"] = "  "
        with self.assertRaises(YouTubeRequestError):
            parse_request(json.dumps(request))

    def test_plan_contains_all_governed_stages(self):
        plan = build_plan(valid_request())
        self.assertEqual(
            [stage["id"] for stage in plan["stages"]],
            list(STAGES),
        )
        self.assertTrue(plan["script_guidance"]["research_required"])
        self.assertEqual(
            plan["governance"]["publishing"],
            "requires_human_approval",
        )

    def test_empty_research_result_does_not_complete_or_checkpoint_stage(self):
        empty_result = {
            "topic": "Your selected topic",
            "status": "research_collected",
            "discovered_count": 0,
            "extraction_attempt_count": 0,
            "extracted_count": 0,
            "sources": [],
            "extracted_sources": [],
            "verification_status": "not_performed",
        }
        context = FakeContext()

        with self.assertRaises(YouTubeRequestError):
            youtube_content_handler(
                self.make_task(),
                context,
                research_adapter=FakeResearchAdapter(result=empty_result),
            )

        self.assertEqual(context.saved, [])

    def test_handler_creates_plan_without_claiming_stages_completed(self):
        context = FakeContext()
        result = json.loads(
            youtube_content_handler(self.make_task(), context)
        )

        self.assertEqual(result["status"], "plan_created")
        self.assertEqual(result["completed_stages"], [])
        self.assertEqual(result["planned_stages"], list(STAGES))
        self.assertTrue(
            all(stage["status"] == "pending" for stage in result["stages"])
        )
        self.assertEqual(context.saved, [])

    def test_handler_resumes_from_existing_checkpoint(self):
        checkpoint = {
            "payload": {
                "workflow": "youtube_content",
                "schema_version": 1,
                "task_id": "youtube-test-001",
                "completed_stages": list(STAGES[:2]),
            }
        }
        context = FakeContext(checkpoint)

        result = json.loads(
            youtube_content_handler(self.make_task(), context)
        )

        self.assertEqual(result["completed_stages"], [])
        self.assertEqual(result["planned_stages"], list(STAGES))
        self.assertEqual(context.saved, [])

    def test_invalid_checkpoint_is_rejected(self):
        checkpoint = {
            "payload": {
                "workflow": "youtube_content",
                "schema_version": 1,
                "task_id": "youtube-test-001",
                "completed_stages": ["unknown_stage"],
            }
        }
        with self.assertRaises(YouTubeRequestError):
            youtube_content_handler(self.make_task(), FakeContext(checkpoint))

    def test_checkpoint_for_another_task_is_rejected(self):
        checkpoint = {
            "payload": {
                "workflow": "youtube_content",
                "schema_version": 1,
                "task_id": "different-task",
                "completed_stages": [],
            }
        }
        with self.assertRaises(YouTubeRequestError):
            youtube_content_handler(self.make_task(), FakeContext(checkpoint))

    def test_wrong_capability_is_rejected(self):
        task = self.make_task(capabilities=("team:business_research",))
        with self.assertRaises(YouTubeRequestError):
            youtube_content_handler(task, FakeContext())

    def test_duplicate_checkpoint_stages_are_rejected(self):
        checkpoint = {
            "payload": {
                "workflow": "youtube_content",
                "schema_version": 1,
                "task_id": "youtube-test-001",
                "completed_stages": ["topic_and_audience"] * 2,
            }
        }
        with self.assertRaises(YouTubeRequestError):
            youtube_content_handler(self.make_task(), FakeContext(checkpoint))



    def test_injected_research_is_collected_and_checkpointed(self):
        context = FakeContext()
        adapter = FakeResearchAdapter()

        result = json.loads(
            youtube_content_handler(
                self.make_task(), context, research_adapter=adapter
            )
        )

        self.assertEqual(adapter.calls, ["Your selected topic"])
        self.assertEqual(result["research_brief"], adapter.result)
        self.assertEqual(
            result["governance"]["external_research"],
            "collected_not_verified",
        )
        self.assertEqual(
            result["research_brief"]["verification_status"],
            "not_performed",
        )
        research_checkpoint = next(
            payload for payload in context.saved
            if "research_brief" in payload["completed_stages"]
        )
        self.assertEqual(
            research_checkpoint["research_result"], adapter.result
        )

    def test_recovery_reuses_checkpointed_research_without_repeating(self):
        first_context = FakeContext()
        first_adapter = FakeResearchAdapter()

        youtube_content_handler(
            self.make_task(), first_context, research_adapter=first_adapter
        )

        recovered_context = FakeContext(first_context.current)
        recovery_adapter = FakeResearchAdapter()

        result = json.loads(
            youtube_content_handler(
                self.make_task(),
                recovered_context,
                research_adapter=recovery_adapter,
            )
        )

        self.assertEqual(first_adapter.calls, ["Your selected topic"])
        self.assertEqual(recovery_adapter.calls, [])
        self.assertEqual(result["research_brief"], first_adapter.result)

    def test_failed_research_does_not_complete_research_stage(self):
        context = FakeContext()
        adapter = FakeResearchAdapter(error=RuntimeError("research failed"))

        with self.assertRaisesRegex(RuntimeError, "research failed"):
            youtube_content_handler(
                self.make_task(), context, research_adapter=adapter
            )

        self.assertEqual(context.saved, [])

    def test_invalid_checkpointed_research_is_rejected(self):
        checkpoint = {
            "payload": {
                "workflow": "youtube_content",
                "schema_version": 1,
                "task_id": "youtube-test-001",
                "completed_stages": ["topic_and_audience", "research_brief"],
                "research_result": {
                    "topic": "A different topic",
                    "status": "research_collected",
                    "verification_status": "not_performed",
                    "sources": [],
                    "extracted_sources": [],
                },
            }
        }

        with self.assertRaises(YouTubeRequestError):
            youtube_content_handler(
                self.make_task(),
                FakeContext(checkpoint),
                research_adapter=FakeResearchAdapter(),
            )
if __name__ == "__main__":
    unittest.main()

