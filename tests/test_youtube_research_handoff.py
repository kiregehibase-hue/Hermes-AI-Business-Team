import json
import tempfile
import unittest
from pathlib import Path

from business.team_blueprint import SpecialistRole, TeamBlueprint
from orchestration.task_engine import Task, TaskStatus
from orchestration.task_store import TaskStore
from orchestration.worker_runner import WorkerContext


TOPIC = "Practical applications of artificial intelligence"


class YouTubeResearchHandoffIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = TaskStore(
            Path(self.temp_dir.name) / "handoff.db"
        )

        self.research_role = SpecialistRole(
            role_id="research",
            name="Research Specialist",
            responsibilities=("Collect topic research",),
            capabilities=("team:youtube_content",),
        )
        self.production_role = SpecialistRole(
            role_id="production",
            name="Production Specialist",
            responsibilities=("Prepare video production",),
            capabilities=("youtube:production",),
        )

        self.blueprint = TeamBlueprint(
            team_id="youtube_content",
            display_name="YouTube Content Team",
            industry="digital_media",
            mission="Create original videos",
            description="Research and produce videos",
            roles=(self.research_role, self.production_role),
            workflows=("youtube_content", "youtube_production"),
            revenue_streams=("ad_revenue",),
            kpis=("watch_hours",),
        )

        self.store.create_team_from_blueprint(self.blueprint)
        self._create_source_workflow()
        self._create_production_workflow()

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def _create_source_workflow(self):
        self.source_workflow_id = "source-youtube-workflow"
        self.source_task_id = "source-youtube-research"

        research_spec = {
            "role_id": "research",
            "title": "Research topic",
            "instructions": "Collect bounded topic research.",
            "required_capabilities": ["team:youtube_content"],
            "max_retries": 1,
        }

        self.store.create_business_workflow(
            self.source_workflow_id,
            "youtube_content",
            "Research the video topic",
            ["research_brief"],
            {"research_brief": research_spec},
            {
                "schema_version": 1,
                "workflow": "youtube_content",
                "topic": TOPIC,
            },
        )

        source_agent_id = self.blueprint.agent_id_for(
            self.research_role
        )

        task = Task(
            self.source_task_id,
            "Research video topic",
            "Collect research for the video.",
            ("team:youtube_content",),
            max_retries=1,
        )

        self.store.create_and_bind_business_workflow_stage_task(
            self.source_workflow_id,
            "research_brief",
            task,
            source_agent_id,
        )

        claimed = self.store.claim_assigned_task(
            self.source_task_id,
            "source-worker",
            300,
        )
        self.assertIsNotNone(claimed)

        self.research_result = {
            "topic": TOPIC,
            "status": "research_collected",
            "verification_status": "not_performed",
            "discovered_count": 1,
            "extraction_attempt_count": 1,
            "extracted_count": 1,
            "sources": [{
                "url": "https://example.com/research-source",
                "title": "Synthetic handoff test source",
            }],
            "extracted_sources": [{
                "url": "https://example.com/research-source",
                "fetch_status": "content_extracted",
                "extracted_text": "A" * 250,
                "content_length": 250,
                "evidence_status": "extracted_unverified",
            }],
        }

        checkpoint = {
            "schema_version": 1,
            "workflow": "youtube_content",
            "task_id": self.source_task_id,
            "completed_stages": ["research_brief"],
            "research_result": self.research_result,
        }

        saved = self.store.save_checkpoint_for_lease(
            self.source_task_id,
            checkpoint,
            claimed.lease_owner,
            claimed.lease_generation,
        )
        self.assertIsNotNone(saved)

        completed = self.store.complete_task_for_lease(
            self.source_task_id,
            "Research checkpoint saved.",
            claimed.lease_owner,
            claimed.lease_generation,
        )
        self.assertIsNotNone(completed)
        self.assertEqual(completed.status, TaskStatus.COMPLETED)

        self.store.complete_business_workflow_stage_from_task(
            self.source_workflow_id,
            "research_brief",
            self.source_task_id,
            source_agent_id,
        )

    def _create_production_workflow(self):
        self.production_workflow_id = "production-youtube-workflow"
        self.production_task_id = "production-youtube-script"

        production_spec = {
            "role_id": "production",
            "title": "Prepare script",
            "instructions": "Create a script from collected research.",
            "required_capabilities": ["youtube:production"],
            "max_retries": 1,
        }

        self.production_request = {
            "schema_version": 1,
            "workflow": "youtube_production",
            "topic": TOPIC,
            "research_handoff": {
                "source_workflow_id": self.source_workflow_id,
                "source_task_id": self.source_task_id,
            },
        }

        self.store.create_business_workflow(
            self.production_workflow_id,
            "youtube_content",
            "Produce a video",
            ["script"],
            {"script": production_spec},
            self.production_request,
        )

        production_agent_id = self.blueprint.agent_id_for(
            self.production_role
        )

        task = Task(
            self.production_task_id,
            "Prepare video script",
            "Use the validated research handoff.",
            ("youtube:production",),
            max_retries=1,
        )

        self.store.create_and_bind_business_workflow_stage_task(
            self.production_workflow_id,
            "script",
            task,
            production_agent_id,
        )

        self.claimed_production_task = (
            self.store.claim_assigned_task(
                self.production_task_id,
                "production-worker",
                300,
            )
        )
        self.assertIsNotNone(self.claimed_production_task)

        self.context = WorkerContext(
            self.store,
            self.claimed_production_task,
            "production-worker",
            300,
        )

    def test_completed_research_is_handed_off_from_sqlite(self):
        result = self.context.youtube_research_handoff()

        self.assertIsInstance(result, dict)
        self.assertEqual(
            result["source_workflow_id"],
            self.source_workflow_id,
        )
        self.assertEqual(
            result["source_task_id"],
            self.source_task_id,
        )
        self.assertEqual(
            result["research_result"],
            self.research_result,
        )
        self.assertEqual(
            result["verification_status"],
            "not_performed",
        )

    def test_empty_research_checkpoint_is_rejected_at_handoff(self):
        checkpoint = self.store.get_latest_checkpoint(
            self.source_task_id
        )
        empty_result = {
            "topic": TOPIC,
            "status": "research_collected",
            "verification_status": "not_performed",
            "discovered_count": 0,
            "extraction_attempt_count": 0,
            "extracted_count": 0,
            "sources": [],
            "extracted_sources": [],
        }
        checkpoint["payload"]["research_result"] = empty_result

        self.store._connection.execute(
            """
            UPDATE task_checkpoints
            SET payload = ?
            WHERE task_id = ? AND checkpoint_number = ?
            """,
            (
                json.dumps(checkpoint["payload"]),
                self.source_task_id,
                checkpoint["checkpoint_number"],
            ),
        )
        self.store._connection.commit()

        self.assertIsNone(
            self.context.youtube_research_handoff()
        )

    def test_boolean_production_schema_version_is_rejected(self):
        self.production_request["schema_version"] = True

        with self.store._connection:
            self.store._connection.execute(
                """
                UPDATE business_workflows
                SET request_payload_json = ?
                WHERE workflow_id = ?
                """,
                (
                    json.dumps(self.production_request),
                    self.production_workflow_id,
                ),
            )

        self.assertIsNone(
            self.context.youtube_research_handoff()
        )

    def test_boolean_source_schema_version_is_rejected(self):
        self.store._connection.execute(
            """
            UPDATE business_workflows
            SET request_payload_json = ?
            WHERE workflow_id = ?
            """,
            (
                json.dumps({
                    "schema_version": True,
                    "workflow": "youtube_content",
                    "topic": TOPIC,
                }),
                self.source_workflow_id,
            ),
        )
        self.store._connection.commit()

        self.assertIsNone(
            self.context.youtube_research_handoff()
        )

    def test_boolean_checkpoint_schema_version_is_rejected(self):
        checkpoint = self.store.get_latest_checkpoint(
            self.source_task_id
        )
        checkpoint["payload"]["schema_version"] = True

        self.store._connection.execute(
            """
            UPDATE task_checkpoints
            SET payload = ?
            WHERE task_id = ? AND checkpoint_number = ?
            """,
            (
                json.dumps(checkpoint["payload"]),
                self.source_task_id,
                checkpoint["checkpoint_number"],
            ),
        )
        self.store._connection.commit()

        self.assertIsNone(
            self.context.youtube_research_handoff()
        )


if __name__ == "__main__":
    unittest.main()