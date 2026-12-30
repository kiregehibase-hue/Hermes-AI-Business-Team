import tempfile
import unittest
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from integrations import youtube_production as production
from integrations.youtube_production import (
    YouTubeProductionError,
    build_youtube_production_handler,
    validate_workflow_binding,
)


WORKFLOW_ID = "youtube-production-test"


def valid_request():
    return {
        "schema_version": 1,
        "workflow": "youtube_production",
        "topic": "A test topic",
        "target_duration_minutes": 1,
        "output_language": "English",
        "niche": "Technology",
        "hook_type": "POV",
        "research_handoff": {
            "source_workflow_id": "research-workflow",
            "source_task_id": "research-task",
        },
    }


def valid_handoff():
    return {
        "source_workflow_id": "research-workflow",
        "source_task_id": "research-task",
        "verification_status": "not_performed",
        "research_result": {
            "topic": "A test topic",
            "extracted_sources": [],
        },
    }


def valid_script():
    headings = (
        "## HOOK\n"
        "## INTRODUCTION\n"
        "## MAIN CONTENT\n"
        "## IMPORTANT INSIGHTS\n"
        "## CONCLUSION\n"
        "## OUTRO / CTA\n"
    )
    narration = " ".join(
        ["This is useful narration for the audience."] * 20
    )
    return headings + narration


class FakeContext:
    def __init__(
        self,
        binding=None,
        stage_spec=None,
        request=None,
        handoff=None,
    ):
        self.binding = binding or {
            "workflow_id": WORKFLOW_ID,
            "stage": "script",
        }
        self.stage_spec = stage_spec or {
            "role_id": "producer",
            "title": "Script",
            "instructions": "Prepare the script.",
            "required_capabilities": ["youtube:production"],
            "max_retries": 2,
        }
        self.request = request
        self.handoff = handoff
        self.checkpoint_called = False
        self.checkpoint_payload = None
        self.latest_checkpoint_record = None
        self.fail_checkpoint = False
        self.workflow_stage_checkpoints = {}

    def workflow_binding(self):
        return self.binding

    def workflow_stage_spec(self):
        return self.stage_spec

    def workflow_request_payload(self):
        return self.request

    def youtube_research_handoff(self):
        return self.handoff

    def workflow_stage_checkpoint(self, stage_name):
        return self.workflow_stage_checkpoints.get(stage_name)

    def latest_checkpoint(self):
        return self.latest_checkpoint_record

    def checkpoint(self, payload):
        if self.fail_checkpoint:
            raise RuntimeError("Simulated checkpoint failure.")
        self.checkpoint_called = True
        self.checkpoint_payload = payload
        self.latest_checkpoint_record = {
            "task_id": payload["task_id"],
            "checkpoint_number": 1,
            "payload": payload,
            "created_at": "test",
        }


class FakeModelClient:
    def __init__(self, response=None):
        self.response = response if response is not None else valid_script()
        self.calls = 0

    def generate_text(self, **kwargs):
        self.calls += 1
        return self.response


class YouTubeProductionTests(unittest.TestCase):
    def setUp(self):
        self.task = SimpleNamespace(
            task_id="youtube-production-task",
            assigned_agent="youtube_producer",
            required_capabilities=("youtube:production",),
        )
        self.context = FakeContext(
            request=valid_request(),
            handoff=valid_handoff(),
        )

    def test_valid_binding_returns_stage(self):
        stage = validate_workflow_binding(
            self.task, self.context, WORKFLOW_ID
        )
        self.assertEqual(stage, "script")

    def test_wrong_workflow_is_rejected(self):
        with self.assertRaises(YouTubeProductionError):
            validate_workflow_binding(
                self.task, self.context, "another-workflow"
            )

    def test_missing_binding_is_rejected(self):
        context = FakeContext(binding=None)
        context.binding = None
        with self.assertRaises(YouTubeProductionError):
            validate_workflow_binding(
                self.task, context, WORKFLOW_ID
            )

    def test_wrong_capability_is_rejected(self):
        task = SimpleNamespace(
            task_id="youtube-production-task",
            required_capabilities=("team:youtube_content",),
        )
        with self.assertRaises(YouTubeProductionError):
            validate_workflow_binding(
                task, self.context, WORKFLOW_ID
            )

    def test_upload_stage_is_rejected(self):
        context = FakeContext(
            binding={
                "workflow_id": WORKFLOW_ID,
                "stage": "upload",
            }
        )
        with self.assertRaises(YouTubeProductionError):
            validate_workflow_binding(
                self.task, context, WORKFLOW_ID
            )

    def test_missing_stage_specification_is_rejected(self):
        context = FakeContext(
            stage_spec={
                "role_id": "producer",
                "title": "Script",
                "instructions": "Prepare the script.",
                "required_capabilities": ["youtube:production"],
                "max_retries": 2,
            }
        )
        context.stage_spec = None
        with self.assertRaises(YouTubeProductionError):
            validate_workflow_binding(
                self.task, context, WORKFLOW_ID
            )

    def test_stage_spec_wrong_capability_is_rejected(self):
        spec = {
            "role_id": "producer",
            "title": "Script",
            "instructions": "Prepare the script.",
            "required_capabilities": ["team:youtube_content"],
            "max_retries": 1,
        }
        context = FakeContext(stage_spec=spec)
        with self.assertRaises(YouTubeProductionError):
            validate_workflow_binding(
                self.task, context, WORKFLOW_ID
            )

    def test_stage_spec_invalid_retry_limit_is_rejected(self):
        spec = {
            "role_id": "producer",
            "title": "Script",
            "instructions": "Prepare the script.",
            "required_capabilities": ["youtube:production"],
            "max_retries": True,
        }
        context = FakeContext(stage_spec=spec)
        with self.assertRaises(YouTubeProductionError):
            validate_workflow_binding(
                self.task, context, WORKFLOW_ID
            )

    def test_handler_routes_script_analysis_to_analysis_executor(self):
        context = FakeContext(
            binding={
                "workflow_id": WORKFLOW_ID,
                "stage": "script_analysis",
            },
            request=valid_request(),
            handoff=valid_handoff(),
        )
        factory = lambda: None
        handler = build_youtube_production_handler(
            WORKFLOW_ID,
            model_client_factory=factory,
        )

        expected_result = {"status": "analysis_dispatched"}
        with patch.object(
            production,
            "_execute_script_analysis_stage",
            return_value=expected_result,
        ) as executor:
            result = handler(self.task, context)

        self.assertEqual(result, expected_result)
        executor.assert_called_once_with(
            self.task, context, WORKFLOW_ID, factory
        )
        self.assertFalse(context.checkpoint_called)

    def test_non_script_stage_never_checkpoints_success(self):
        context = FakeContext(
            binding={
                "workflow_id": WORKFLOW_ID,
                "stage": "research",
            },
            request=valid_request(),
            handoff=valid_handoff(),
        )
        handler = build_youtube_production_handler(WORKFLOW_ID)
        with self.assertRaises(YouTubeProductionError):
            handler(self.task, context)
        self.assertFalse(context.checkpoint_called)

    def test_handler_rejects_empty_workflow_id(self):
        with self.assertRaises(YouTubeProductionError):
            build_youtube_production_handler("")

    def test_script_stage_generates_and_checkpoints_artifact(self):
        client = FakeModelClient()
        context = self.context

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                production, "PROJECT_ROOT", Path(temp_dir)
            ):
                handler = build_youtube_production_handler(
                    WORKFLOW_ID,
                    model_client_factory=lambda: client,
                )
                result = handler(self.task, context)

                self.assertEqual(client.calls, 1)
                self.assertTrue(context.checkpoint_called)
                self.assertEqual(
                    context.checkpoint_payload["stage"], "script"
                )
                self.assertEqual(
                    context.checkpoint_payload["evidence_status"],
                    "ai_generated_unverified",
                )
                self.assertFalse(
                    context.checkpoint_payload["publishing_performed"]
                )

                artifact = (
                    Path(temp_dir)
                    / context.checkpoint_payload["artifact"]["path"]
                )
                self.assertTrue(artifact.is_file())
                self.assertIn("artifact_path", result)

    def test_invalid_word_count_does_not_checkpoint(self):
        client = FakeModelClient(response="Too short.")
        context = self.context

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                production, "PROJECT_ROOT", Path(temp_dir)
            ):
                handler = build_youtube_production_handler(
                    WORKFLOW_ID,
                    model_client_factory=lambda: client,
                )
                with self.assertRaises(YouTubeProductionError):
                    handler(self.task, context)

                self.assertEqual(client.calls, 1)
                self.assertFalse(context.checkpoint_called)

    def test_missing_research_handoff_does_not_call_model(self):
        client = FakeModelClient()
        context = FakeContext(
            request=valid_request(),
            handoff=None,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                production, "PROJECT_ROOT", Path(temp_dir)
            ):
                handler = build_youtube_production_handler(
                    WORKFLOW_ID,
                    model_client_factory=lambda: client,
                )
                with self.assertRaises(YouTubeProductionError):
                    handler(self.task, context)

                self.assertEqual(client.calls, 0)
                self.assertFalse(context.checkpoint_called)

    def test_checkpoint_failure_does_not_report_success(self):
        client = FakeModelClient()
        context = self.context
        context.fail_checkpoint = True

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                production, "PROJECT_ROOT", Path(temp_dir)
            ):
                handler = build_youtube_production_handler(
                    WORKFLOW_ID,
                    model_client_factory=lambda: client,
                )
                with self.assertRaises(RuntimeError):
                    handler(self.task, context)

                self.assertEqual(client.calls, 1)
                self.assertFalse(context.checkpoint_called)

    def test_orphan_script_is_rejected_after_checkpoint_failure(self):
        client = FakeModelClient()
        context = self.context

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(production, "PROJECT_ROOT", Path(temp_dir)):
                handler = build_youtube_production_handler(
                    WORKFLOW_ID,
                    model_client_factory=lambda: client,
                )

                context.fail_checkpoint = True
                with self.assertRaises(RuntimeError):
                    handler(self.task, context)

                context.fail_checkpoint = False
                with self.assertRaises(YouTubeProductionError):
                    handler(self.task, context)

                self.assertEqual(client.calls, 1)
                self.assertIsNone(context.latest_checkpoint())

    def test_valid_checkpointed_script_is_reused(self):
        client = FakeModelClient()
        context = self.context

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(production, "PROJECT_ROOT", Path(temp_dir)):
                handler = build_youtube_production_handler(
                    WORKFLOW_ID,
                    model_client_factory=lambda: client,
                )

                first_result = handler(self.task, context)
                self.assertIsNotNone(context.latest_checkpoint())

                context.checkpoint_called = False
                context.checkpoint_payload = None

                second_result = handler(self.task, context)

                self.assertEqual(client.calls, 1)
                self.assertTrue(context.checkpoint_called)
                self.assertEqual(first_result, second_result)

    def test_tampered_checkpointed_script_is_rejected(self):
        client = FakeModelClient()
        context = self.context

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(production, "PROJECT_ROOT", Path(temp_dir)):
                handler = build_youtube_production_handler(
                    WORKFLOW_ID,
                    model_client_factory=lambda: client,
                )

                handler(self.task, context)
                artifact_path = (
                    Path(temp_dir)
                    / context.checkpoint_payload["artifact"]["path"]
                )
                artifact_path.write_text(
                    "Tampered content",
                    encoding="utf-8",
                )

                with self.assertRaises(YouTubeProductionError):
                    handler(self.task, context)

                self.assertEqual(client.calls, 1)



    def _make_analysis_report(self):
        return {
            "overall_score": 85,
            "verdict": "PASS",
            "category_scores": {
                "hook": 80,
                "retention": 85,
                "storytelling": 90,
                "clarity": 85,
                "originality": 80,
                "cta": 75,
            },
            "strengths": ["Clear opening"],
            "weaknesses": [],
            "factual_claims_to_verify": [],
            "repetition_issues": [],
            "retention_improvements": [],
            "recommended_changes": [],
            "summary": "The script is clear and engaging.",
        }

    def _make_upstream_record(self, root, relative_path="state/input.txt"):
        artifact = root / relative_path
        artifact.parent.mkdir(parents=True, exist_ok=True)
        content = b"Verified upstream content."
        artifact.write_bytes(content)

        payload = {
            "schema_version": 1,
            "kind": "youtube_production_stage",
            "workflow": "youtube_production",
            "workflow_id": WORKFLOW_ID,
            "task_id": "upstream-task",
            "stage": "script",
            "status": "artifact_created",
            "publishing_performed": False,
            "external_actions_performed": [],
            "artifact": {
                "path": relative_path,
                "size_bytes": len(content),
                "sha256": production.hashlib.sha256(content).hexdigest(),
            },
        }
        return {
            "task_id": "upstream-task",
            "checkpoint_number": 1,
            "payload": payload,
            "created_at": "test",
        }

    def test_analysis_report_accepts_valid_report(self):
        report = production._validate_analysis_report(
            self._make_analysis_report()
        )
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["overall_score"], 85)

    def test_analysis_report_rejects_invalid_score_and_schema(self):
        report = self._make_analysis_report()
        report["overall_score"] = True
        with self.assertRaises(YouTubeProductionError):
            production._validate_analysis_report(report)

        report = self._make_analysis_report()
        report["category_scores"]["hook"] = 101
        with self.assertRaises(YouTubeProductionError):
            production._validate_analysis_report(report)

        report = self._make_analysis_report()
        report["recommended_changes"] = "not a list"
        with self.assertRaises(YouTubeProductionError):
            production._validate_analysis_report(report)

    def test_upstream_artifact_integrity_is_verified(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            record = self._make_upstream_record(root)
            context = SimpleNamespace(
                workflow_stage_checkpoint=lambda stage: record
            )

            with patch.object(production, "PROJECT_ROOT", root):
                payload, content = production._load_upstream_artifact(
                    context, "script", WORKFLOW_ID
                )

            self.assertEqual(payload["task_id"], "upstream-task")
            self.assertEqual(content, b"Verified upstream content.")

    def test_upstream_artifact_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            record = self._make_upstream_record(root)
            (root / "state" / "input.txt").write_bytes(b"Tampered content")
            context = SimpleNamespace(
                workflow_stage_checkpoint=lambda stage: record
            )

            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(YouTubeProductionError):
                    production._load_upstream_artifact(
                        context, "script", WORKFLOW_ID
                    )

    def test_upstream_artifact_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            record = self._make_upstream_record(root)
            record["payload"]["artifact"]["path"] = "../outside.txt"
            context = SimpleNamespace(
                workflow_stage_checkpoint=lambda stage: record
            )

            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(YouTubeProductionError):
                    production._load_upstream_artifact(
                        context, "script", WORKFLOW_ID
                    )

    def test_missing_upstream_checkpoint_is_rejected(self):
        context = SimpleNamespace(
            workflow_stage_checkpoint=lambda stage: None
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                production, "PROJECT_ROOT", Path(temp_dir)
            ):
                with self.assertRaises(YouTubeProductionError):
                    production._load_upstream_artifact(
                        context, "script", WORKFLOW_ID
                    )

    def test_legacy_model_adapter_uses_maker_client(self):
        client = FakeModelClient(response="Analysis response.")
        adapter = production._LegacyModelAdapter(client)

        result = adapter.generate(
            "Analyze this script.",
            system="You are a script analyst.",
            temperature=0.2,
            max_tokens=3000,
        )

        self.assertEqual(result, "Analysis response.")
        self.assertEqual(client.calls, 1)



    def _make_script_upstream_record(self, root):
        content = valid_script().encode("utf-8")
        relative_path = "state/upstream-script.txt"
        artifact = root / relative_path
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(content)
        payload = {
            "schema_version": 1,
            "kind": "youtube_production_stage",
            "workflow": "youtube_production",
            "workflow_id": WORKFLOW_ID,
            "task_id": "upstream-script-task",
            "stage": "script",
            "status": "artifact_created",
            "topic": "A test topic",
            "target_duration_minutes": 1,
            "output_language": "English",
            "research_source_workflow_id": "research-workflow",
            "research_source_task_id": "research-task",
            "word_count": production._word_count(valid_script()),
            "publishing_performed": False,
            "external_actions_performed": [],
            "artifact": {
                "path": relative_path,
                "size_bytes": len(content),
                "sha256": production.hashlib.sha256(content).hexdigest(),
            },
        }
        return {
            "task_id": "upstream-script-task",
            "checkpoint_number": 1,
            "payload": payload,
            "created_at": "test",
        }


    def _make_revision_inputs(self, root, context):
        script_record = self._make_script_upstream_record(root)
        report = self._make_analysis_report()
        report_bytes = (
            production.json.dumps(
                report, ensure_ascii=False, indent=2, allow_nan=False
            ) + "\n"
        ).encode("utf-8")
        report_path = root / "state" / "upstream-analysis.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_bytes(report_bytes)

        script_payload = script_record["payload"]
        analysis_payload = {
            "schema_version": 1,
            "kind": "youtube_production_stage",
            "workflow": "youtube_production",
            "workflow_id": WORKFLOW_ID,
            "task_id": "upstream-analysis-task",
            "stage": "script_analysis",
            "status": "artifact_created",
            "input_script_task_id": script_payload["task_id"],
            "input_script_sha256": script_payload["artifact"]["sha256"],
            "topic": "A test topic",
            "target_duration_minutes": 1,
            "output_language": "English",
            "evidence_status": "ai_generated_unverified",
            "external_actions_performed": [],
            "publishing_performed": False,
            "artifact": {
                "path": "state/upstream-analysis.json",
                "size_bytes": len(report_bytes),
                "sha256": production.hashlib.sha256(report_bytes).hexdigest(),
            },
        }
        analysis_record = {
            "task_id": "upstream-analysis-task",
            "checkpoint_number": 1,
            "payload": analysis_payload,
            "created_at": "test",
        }
        context.workflow_stage_checkpoints["script"] = script_record
        context.workflow_stage_checkpoints["script_analysis"] = analysis_record
        return script_record, analysis_record, report

    def test_handler_routes_script_revision_to_revision_executor(self):
        context = FakeContext(
            binding={"workflow_id": WORKFLOW_ID, "stage": "script_revision"},
            request=valid_request(),
            handoff=valid_handoff(),
        )
        factory = lambda: None
        handler = build_youtube_production_handler(
            WORKFLOW_ID, model_client_factory=factory
        )
        expected = {"status": "revision_dispatched"}
        with patch.object(
            production, "_execute_script_revision_stage", return_value=expected
        ) as executor:
            result = handler(self.task, context)
        self.assertEqual(result, expected)
        executor.assert_called_once_with(
            self.task, context, WORKFLOW_ID, factory
        )

    def test_script_revision_creates_separate_verified_artifact(self):
        context = self.context
        context.binding = {
            "workflow_id": WORKFLOW_ID, "stage": "script_revision"
        }
        client = FakeModelClient(response=valid_script())
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._make_revision_inputs(root, context)
            with patch.object(production, "PROJECT_ROOT", root):
                result = production._execute_script_revision_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: client,
                    reviser_factory=lambda client: SimpleNamespace(
                        revise=lambda script, analysis, research_context=None:
                            valid_script()
                    ),
                )
            payload = context.checkpoint_payload
            artifact = root / payload["artifact"]["path"]
            self.assertTrue(context.checkpoint_called)
            self.assertEqual(payload["stage"], "script_revision")
            self.assertEqual(payload["input_script_task_id"], "upstream-script-task")
            self.assertEqual(payload["input_analysis_task_id"], "upstream-analysis-task")
            self.assertTrue(artifact.is_file())
            self.assertEqual(
                production.hashlib.sha256(artifact.read_bytes()).hexdigest(),
                payload["artifact"]["sha256"],
            )
            self.assertIn('"stage": "script_revision"', result)
            self.assertFalse(payload["publishing_performed"])
            self.assertEqual(payload["external_actions_performed"], [])
            self.assertEqual(client.calls, 0)

    def test_script_revision_reuses_verified_checkpoint_without_revision(self):
        context = self.context
        context.binding = {
            "workflow_id": WORKFLOW_ID, "stage": "script_revision"
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._make_revision_inputs(root, context)
            with patch.object(production, "PROJECT_ROOT", root):
                production._execute_script_revision_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: None,
                    reviser_factory=lambda client: SimpleNamespace(
                        revise=lambda script, analysis, research_context=None:
                            valid_script()
                    ),
                )
                first_payload = context.checkpoint_payload
                context.checkpoint_called = False
                result = production._execute_script_revision_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: self.fail(
                        "Model client must not be created on reuse"
                    ),
                    reviser_factory=lambda client: self.fail(
                        "Reviser must not run on reuse"
                    ),
                )
            self.assertEqual(context.latest_checkpoint()["payload"], first_payload)
            self.assertFalse(context.checkpoint_called)
            self.assertIn('"stage": "script_revision"', result)

    def test_script_revision_rejects_tampered_saved_revision(self):
        context = self.context
        context.binding = {
            "workflow_id": WORKFLOW_ID, "stage": "script_revision"
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._make_revision_inputs(root, context)
            with patch.object(production, "PROJECT_ROOT", root):
                production._execute_script_revision_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: None,
                    reviser_factory=lambda client: SimpleNamespace(
                        revise=lambda script, analysis, research_context=None:
                            valid_script()
                    ),
                )
                artifact = root / context.checkpoint_payload["artifact"]["path"]
                artifact.write_text("tampered", encoding="utf-8")
                context.checkpoint_called = False
                with self.assertRaises(YouTubeProductionError):
                    production._execute_script_revision_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: self.fail(
                            "Model client must not run after tampering"
                        ),
                        reviser_factory=lambda client: self.fail(
                            "Reviser must not run after tampering"
                        ),
                    )
            self.assertFalse(context.checkpoint_called)

    def test_script_revision_rejects_analysis_link_mismatch(self):
        context = self.context
        context.binding = {
            "workflow_id": WORKFLOW_ID, "stage": "script_revision"
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            _, analysis_record, _ = self._make_revision_inputs(root, context)
            analysis_record["payload"]["input_script_task_id"] = "different-script"
            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(YouTubeProductionError):
                    production._execute_script_revision_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: self.fail(
                            "Model client must not run for mismatched inputs"
                        ),
                        reviser_factory=lambda client: self.fail(
                            "Reviser must not run for mismatched inputs"
                        ),
                    )
            self.assertFalse(context.checkpoint_called)

    def test_script_revision_rejects_invalid_output_without_checkpoint(self):
        context = self.context
        context.binding = {
            "workflow_id": WORKFLOW_ID, "stage": "script_revision"
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._make_revision_inputs(root, context)
            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(YouTubeProductionError):
                    production._execute_script_revision_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: None,
                        reviser_factory=lambda client: SimpleNamespace(
                            revise=lambda script, analysis, research_context=None:
                                "Too short."
                        ),
                    )
            self.assertFalse(context.checkpoint_called)
            self.assertIsNone(context.checkpoint_payload)

    def test_script_revision_checkpoint_failure_does_not_report_success(self):
        context = self.context
        context.binding = {
            "workflow_id": WORKFLOW_ID, "stage": "script_revision"
        }
        context.fail_checkpoint = True
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._make_revision_inputs(root, context)
            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(RuntimeError):
                    production._execute_script_revision_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: None,
                        reviser_factory=lambda client: SimpleNamespace(
                            revise=lambda script, analysis, research_context=None:
                                valid_script()
                        ),
                    )
            self.assertFalse(context.checkpoint_called)
            self.assertIsNone(context.latest_checkpoint())


    def test_script_analysis_stage_creates_and_checkpoints_report(self):
        client = FakeModelClient(response="unused")
        context = self.context
        context.binding = {"workflow_id": WORKFLOW_ID, "stage": "script_analysis"}

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context.workflow_stage_checkpoints["script"] = (
                self._make_script_upstream_record(root)
            )
            analyst_factory = lambda client: SimpleNamespace(
                analyze=lambda script, research_context=None:
                    self._make_analysis_report()
            )

            with patch.object(production, "PROJECT_ROOT", root):
                result = production._execute_script_analysis_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: client,
                    analyst_factory=analyst_factory,
                )

            payload = context.checkpoint_payload
            self.assertTrue(context.checkpoint_called)
            self.assertEqual(payload["stage"], "script_analysis")
            self.assertEqual(payload["input_script_task_id"], "upstream-script-task")
            self.assertEqual(payload["status"], "artifact_created")
            self.assertFalse(payload["publishing_performed"])
            self.assertEqual(payload["external_actions_performed"], [])
            artifact_path = root / payload["artifact"]["path"]
            self.assertTrue(artifact_path.is_file())
            self.assertEqual(
                production.hashlib.sha256(artifact_path.read_bytes()).hexdigest(),
                payload["artifact"]["sha256"],
            )
            self.assertIn('"verdict": "PASS"', artifact_path.read_text(encoding="utf-8"))
            self.assertIn('"stage": "script_analysis"', result)
            self.assertEqual(client.calls, 0)

    def test_script_analysis_reuses_verified_checkpoint_without_reanalysis(self):
        client = FakeModelClient(response="unused")
        context = self.context
        context.binding = {"workflow_id": WORKFLOW_ID, "stage": "script_analysis"}

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context.workflow_stage_checkpoints["script"] = (
                self._make_script_upstream_record(root)
            )
            analyst_factory = lambda client: SimpleNamespace(
                analyze=lambda script, research_context=None:
                    self._make_analysis_report()
            )

            with patch.object(production, "PROJECT_ROOT", root):
                first_result = production._execute_script_analysis_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: client,
                    analyst_factory=analyst_factory,
                )
                context.checkpoint_called = False
                second_result = production._execute_script_analysis_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: self.fail(
                        "Model client must not be created on reuse"
                    ),
                    analyst_factory=lambda client: self.fail(
                        "Analyst must not run on reuse"
                    ),
                )

            self.assertEqual(first_result, second_result)
            self.assertFalse(context.checkpoint_called)
            self.assertEqual(client.calls, 0)

    def test_script_analysis_rejects_tampered_checkpointed_report(self):
        client = FakeModelClient(response="unused")
        context = self.context
        context.binding = {"workflow_id": WORKFLOW_ID, "stage": "script_analysis"}

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context.workflow_stage_checkpoints["script"] = (
                self._make_script_upstream_record(root)
            )
            analyst_factory = lambda client: SimpleNamespace(
                analyze=lambda script, research_context=None:
                    self._make_analysis_report()
            )

            with patch.object(production, "PROJECT_ROOT", root):
                production._execute_script_analysis_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: client,
                    analyst_factory=analyst_factory,
                )
                artifact_path = root / context.checkpoint_payload["artifact"]["path"]
                artifact_path.write_text("tampered", encoding="utf-8")
                context.checkpoint_called = False
                with self.assertRaises(YouTubeProductionError):
                    production._execute_script_analysis_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: self.fail(
                            "Model client must not run"
                        ),
                        analyst_factory=lambda client: self.fail(
                            "Analyst must not run"
                        ),
                    )

            self.assertFalse(context.checkpoint_called)
            self.assertEqual(client.calls, 0)

    def test_script_analysis_rejects_invalid_report_without_checkpoint(self):
        client = FakeModelClient(response="unused")
        context = self.context
        context.binding = {"workflow_id": WORKFLOW_ID, "stage": "script_analysis"}

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context.workflow_stage_checkpoints["script"] = (
                self._make_script_upstream_record(root)
            )
            invalid_report = self._make_analysis_report()
            invalid_report["overall_score"] = True
            analyst_factory = lambda client: SimpleNamespace(
                analyze=lambda script, research_context=None: invalid_report
            )

            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(YouTubeProductionError):
                    production._execute_script_analysis_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: client,
                        analyst_factory=analyst_factory,
                    )

            self.assertFalse(context.checkpoint_called)
            self.assertIsNone(context.checkpoint_payload)

    def test_script_analysis_rejects_missing_upstream_script(self):
        client = FakeModelClient(response="unused")
        context = self.context
        context.binding = {"workflow_id": WORKFLOW_ID, "stage": "script_analysis"}

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(production, "PROJECT_ROOT", Path(temp_dir)):
                with self.assertRaises(YouTubeProductionError):
                    production._execute_script_analysis_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: client,
                        analyst_factory=lambda client: SimpleNamespace(
                            analyze=lambda script, research_context=None:
                                self._make_analysis_report()
                        ),
                    )

            self.assertEqual(client.calls, 0)
            self.assertFalse(context.checkpoint_called)

    def test_script_analysis_checkpoint_failure_does_not_report_success(self):
        client = FakeModelClient(response="unused")
        context = self.context
        context.binding = {"workflow_id": WORKFLOW_ID, "stage": "script_analysis"}
        context.fail_checkpoint = True

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context.workflow_stage_checkpoints["script"] = (
                self._make_script_upstream_record(root)
            )
            analyst_factory = lambda client: SimpleNamespace(
                analyze=lambda script, research_context=None:
                    self._make_analysis_report()
            )

            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(RuntimeError):
                    production._execute_script_analysis_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: client,
                        analyst_factory=analyst_factory,
                    )

            self.assertFalse(context.checkpoint_called)
            self.assertIsNone(context.latest_checkpoint())


    def _make_reanalysis_inputs(self, root, context):
        self._make_revision_inputs(root, context)

        script_record = context.workflow_stage_checkpoints["script"]
        analysis_record = context.workflow_stage_checkpoints["script_analysis"]
        script_payload = script_record["payload"]
        analysis_payload = analysis_record["payload"]

        revision_text = valid_script()
        revision_path = root / "state" / "upstream-revision.txt"
        revision_path.parent.mkdir(parents=True, exist_ok=True)
        revision_bytes = revision_text.encode("utf-8")
        revision_path.write_bytes(revision_bytes)

        payload = {
            "schema_version": 1,
            "kind": "youtube_production_stage",
            "workflow": "youtube_production",
            "workflow_id": WORKFLOW_ID,
            "task_id": "upstream-revision-task",
            "assigned_agent": "youtube_producer",
            "stage": "script_revision",
            "status": "artifact_created",
            "artifact": {
                "path": "state/upstream-revision.txt",
                "size_bytes": len(revision_bytes),
                "sha256": hashlib.sha256(revision_bytes).hexdigest(),
            },
            "input_script_task_id": script_record["task_id"],
            "input_script_sha256": script_payload["artifact"]["sha256"],
            "input_analysis_task_id": analysis_record["task_id"],
            "input_analysis_sha256": analysis_payload["artifact"]["sha256"],
            "topic": "A test topic",
            "target_duration_minutes": 1,
            "output_language": "English",
            "word_count": production._word_count(revision_text),
            "evidence_status": "ai_generated_unverified",
            "external_actions_performed": [],
            "publishing_performed": False,
        }
        record = {
            "task_id": "upstream-revision-task",
            "checkpoint_number": 1,
            "payload": payload,
            "created_at": "test",
        }
        context.workflow_stage_checkpoints["script_revision"] = record
        return record

    def test_script_reanalysis_creates_and_checkpoints_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context = FakeContext(
                binding={"workflow_id": WORKFLOW_ID, "stage": "script_reanalysis"},
                request=valid_request(),
                handoff=valid_handoff(),
            )
            revision_record = self._make_reanalysis_inputs(root, context)
            client = FakeModelClient(response="unused")
            received = {}

            def analyst_factory(model_client):
                def analyze(script, research_context=None):
                    received["script"] = script
                    return self._make_analysis_report()
                return SimpleNamespace(analyze=analyze)

            with patch.object(production, "PROJECT_ROOT", root):
                result = production._execute_script_reanalysis_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: client,
                    analyst_factory=analyst_factory,
                )

            checkpoint = context.checkpoint_payload
            self.assertTrue(context.checkpoint_called)
            self.assertEqual(received["script"], valid_script())
            self.assertEqual(checkpoint["stage"], "script_reanalysis")
            self.assertEqual(
                checkpoint["input_revision_task_id"],
                revision_record["task_id"],
            )
            self.assertEqual(
                checkpoint["input_revision_sha256"],
                revision_record["payload"]["artifact"]["sha256"],
            )
            self.assertEqual(checkpoint["evidence_status"], "ai_generated_unverified")
            self.assertEqual(checkpoint["external_actions_performed"], [])
            self.assertFalse(checkpoint["publishing_performed"])
            self.assertEqual(json.loads(result)["status"], "artifact_created")
            self.assertEqual(client.calls, 0)

    def test_script_reanalysis_reuses_verified_checkpoint_without_reanalysis(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context = FakeContext(
                binding={"workflow_id": WORKFLOW_ID, "stage": "script_reanalysis"},
                request=valid_request(),
                handoff=valid_handoff(),
            )
            self._make_reanalysis_inputs(root, context)

            with patch.object(production, "PROJECT_ROOT", root):
                first = production._execute_script_reanalysis_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: FakeModelClient(),
                    analyst_factory=lambda client: SimpleNamespace(
                        analyze=lambda script, research_context=None:
                            self._make_analysis_report()
                    ),
                )
                context.checkpoint_called = False
                second = production._execute_script_reanalysis_stage(
                    self.task, context, WORKFLOW_ID,
                    model_client_factory=lambda: self.fail("Model must not be created"),
                    analyst_factory=lambda client: self.fail("Analyst must not be created"),
                )

            self.assertEqual(first, second)
            self.assertFalse(context.checkpoint_called)

    def test_script_reanalysis_rejects_tampered_revision_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context = FakeContext(
                binding={"workflow_id": WORKFLOW_ID, "stage": "script_reanalysis"},
                request=valid_request(),
                handoff=valid_handoff(),
            )
            self._make_reanalysis_inputs(root, context)
            (root / "state" / "upstream-revision.txt").write_text(
                "tampered", encoding="utf-8"
            )

            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(production.YouTubeProductionError):
                    production._execute_script_reanalysis_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: FakeModelClient(),
                        analyst_factory=lambda client: self.fail(
                            "Tampered revision must not be analyzed"
                        ),
                    )

            self.assertFalse(context.checkpoint_called)

    def test_script_reanalysis_rejects_invalid_report_without_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context = FakeContext(
                binding={"workflow_id": WORKFLOW_ID, "stage": "script_reanalysis"},
                request=valid_request(),
                handoff=valid_handoff(),
            )
            self._make_reanalysis_inputs(root, context)

            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(production.YouTubeProductionError):
                    production._execute_script_reanalysis_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: FakeModelClient(),
                        analyst_factory=lambda client: SimpleNamespace(
                            analyze=lambda script, research_context=None: {}
                        ),
                    )

            self.assertFalse(context.checkpoint_called)

    def test_script_reanalysis_checkpoint_failure_does_not_report_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context = FakeContext(
                binding={"workflow_id": WORKFLOW_ID, "stage": "script_reanalysis"},
                request=valid_request(),
                handoff=valid_handoff(),
            )
            self._make_reanalysis_inputs(root, context)
            context.fail_checkpoint = True

            with patch.object(production, "PROJECT_ROOT", root):
                with self.assertRaises(RuntimeError):
                    production._execute_script_reanalysis_stage(
                        self.task, context, WORKFLOW_ID,
                        model_client_factory=lambda: FakeModelClient(),
                        analyst_factory=lambda client: SimpleNamespace(
                            analyze=lambda script, research_context=None:
                                self._make_analysis_report()
                        ),
                    )

            self.assertFalse(context.checkpoint_called)
            self.assertIsNone(context.latest_checkpoint())


    def _make_seo_test_inputs(self):
        class Context:
            def __init__(self):
                self.checkpoint_record = None
                self.checkpoint_called = False
                self.fail_checkpoint = False

            def latest_checkpoint(self):
                return self.checkpoint_record

            def checkpoint(self, payload):
                self.checkpoint_called = True
                if self.fail_checkpoint:
                    raise RuntimeError("Simulated checkpoint failure.")
                self.checkpoint_record = {
                    "task_id": "seo-test-task",
                    "checkpoint_number": 1,
                    "payload": payload,
                }

        task = SimpleNamespace(
            task_id="seo-test-task",
            assigned_agent="seo-test-agent",
        )
        revision = {
            "task_id": "revision-test-task",
            "topic": "A test topic",
            "target_duration_minutes": 1,
            "output_language": "English",
            "artifact": {"sha256": "a" * 64},
        }
        reanalysis = {
            "task_id": "reanalysis-test-task",
            "topic": "A test topic",
            "target_duration_minutes": 1,
            "output_language": "English",
            "input_revision_task_id": revision["task_id"],
            "input_revision_sha256": revision["artifact"]["sha256"],
            "artifact": {"sha256": "b" * 64},
        }
        request = {
            "topic": "A test topic",
            "niche": "Technology",
            "duration": 1,
            "language": "English",
        }
        result = {
            "titles": [{"title": "A useful test title"}],
            "best_title": "A useful test title",
            "ranked_titles": [{"title": "A useful test title"}],
            "description": "A test description.",
            "tags": ["technology", "AI"],
            "tags_data": {"tags": ["technology", "AI"]},
            "keywords": [{"keyword": "technology"}],
            "scores": {"title_score": 80},
            "export_path": None,
        }
        return Context(), task, revision, reanalysis, request, result

    def test_seo_stage_creates_and_checkpoints_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context, task, revision, reanalysis, request, result = (
                self._make_seo_test_inputs()
            )

            class FakeOptimizer:
                def __init__(self, ai_client=None):
                    self.ai_client = ai_client

                def optimize_seo(self, **kwargs):
                    self_test.assertFalse(kwargs["export"])
                    return result

            self_test = self
            with (
                patch.object(production, "PROJECT_ROOT", root),
                patch.object(production, "_load_production_request", return_value=request),
                patch.object(
                    production, "_load_upstream_artifact",
                    side_effect=[
                        (revision, b"revision"),
                        (reanalysis, b"report"),
                    ],
                ),
                patch.object(production, "_load_legacy_class", return_value=FakeOptimizer),
            ):
                output = production._execute_seo_stage(
                    task, context, WORKFLOW_ID, lambda: FakeModelClient()
                )

            self.assertTrue(context.checkpoint_called)
            self.assertIn('"stage": "seo"', output)
            checkpoint = context.checkpoint_record["payload"]
            artifact = checkpoint["artifact"]
            saved = root / artifact["path"]
            self.assertTrue(saved.is_file())
            content = saved.read_bytes()
            self.assertEqual(len(content), artifact["size_bytes"])
            self.assertEqual(hashlib.sha256(content).hexdigest(), artifact["sha256"])
            self.assertFalse(checkpoint["publishing_performed"])
            self.assertEqual(checkpoint["external_actions_performed"], [])

    def test_seo_stage_reuses_verified_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context, task, revision, reanalysis, request, result = (
                self._make_seo_test_inputs()
            )

            class FakeOptimizer:
                def __init__(self, ai_client=None):
                    pass

                def optimize_seo(self, **kwargs):
                    return result

            with (
                patch.object(production, "PROJECT_ROOT", root),
                patch.object(production, "_load_production_request", return_value=request),
                patch.object(
                    production, "_load_upstream_artifact",
                    side_effect=[
                        (revision, b"revision"),
                        (reanalysis, b"report"),
                    ] * 2,
                ),
                patch.object(production, "_load_legacy_class", return_value=FakeOptimizer),
            ):
                first = production._execute_seo_stage(
                    task, context, WORKFLOW_ID, lambda: FakeModelClient()
                )
                with patch.object(
                    FakeOptimizer, "optimize_seo",
                    side_effect=AssertionError("SEO must not run again."),
                ):
                    second = production._execute_seo_stage(
                        task, context, WORKFLOW_ID, lambda: FakeModelClient()
                    )

            self.assertEqual(first, second)

    def test_seo_stage_rejects_revision_reanalysis_link_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context, task, revision, reanalysis, request, result = (
                self._make_seo_test_inputs()
            )
            reanalysis["input_revision_sha256"] = "c" * 64

            with (
                patch.object(production, "PROJECT_ROOT", root),
                patch.object(production, "_load_production_request", return_value=request),
                patch.object(
                    production, "_load_upstream_artifact",
                    side_effect=[
                        (revision, b"revision"),
                        (reanalysis, b"report"),
                    ],
                ),
            ):
                with self.assertRaises(YouTubeProductionError):
                    production._execute_seo_stage(
                        task, context, WORKFLOW_ID, lambda: FakeModelClient()
                    )

            self.assertFalse(context.checkpoint_called)

    def test_seo_stage_rejects_invalid_result_without_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context, task, revision, reanalysis, request, result = (
                self._make_seo_test_inputs()
            )
            result["best_title"] = ""

            class FakeOptimizer:
                def __init__(self, ai_client=None):
                    pass

                def optimize_seo(self, **kwargs):
                    return result

            with (
                patch.object(production, "PROJECT_ROOT", root),
                patch.object(production, "_load_production_request", return_value=request),
                patch.object(
                    production, "_load_upstream_artifact",
                    side_effect=[
                        (revision, b"revision"),
                        (reanalysis, b"report"),
                    ],
                ),
                patch.object(production, "_load_legacy_class", return_value=FakeOptimizer),
            ):
                with self.assertRaises(YouTubeProductionError):
                    production._execute_seo_stage(
                        task, context, WORKFLOW_ID, lambda: FakeModelClient()
                    )

            self.assertFalse(context.checkpoint_called)

    def test_seo_stage_checkpoint_failure_does_not_report_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            context, task, revision, reanalysis, request, result = (
                self._make_seo_test_inputs()
            )
            context.fail_checkpoint = True

            class FakeOptimizer:
                def __init__(self, ai_client=None):
                    pass

                def optimize_seo(self, **kwargs):
                    return result

            with (
                patch.object(production, "PROJECT_ROOT", root),
                patch.object(production, "_load_production_request", return_value=request),
                patch.object(
                    production, "_load_upstream_artifact",
                    side_effect=[
                        (revision, b"revision"),
                        (reanalysis, b"report"),
                    ],
                ),
                patch.object(production, "_load_legacy_class", return_value=FakeOptimizer),
            ):
                with self.assertRaises(RuntimeError):
                    production._execute_seo_stage(
                        task, context, WORKFLOW_ID, lambda: FakeModelClient()
                    )

            self.assertTrue(context.checkpoint_called)
            self.assertIsNone(context.latest_checkpoint())


    def _run_source_video_test(self, directory, source_path, ffprobe_stdout):
        home = Path(directory)
        project = home / "HermesResearch" / "youtube-viral-bot"
        footage = project / "raw_footage"
        footage.mkdir(parents=True, exist_ok=True)
        video_file = footage / "sample.mp4"
        video_file.write_bytes(b"fake-video-content")

        request = valid_request()
        request["source_video_path"] = source_path
        context = FakeContext(request=request)
        context.binding = {
            "workflow_id": WORKFLOW_ID,
            "stage": "source_video_validation",
        }
        task = SimpleNamespace(
            task_id="source-video-test",
            assigned_agent="youtube_producer",
            required_capabilities=("youtube:production",),
        )
        probe_result = SimpleNamespace(
            returncode=0, stdout=ffprobe_stdout, stderr=""
        )

        with (
            patch.object(Path, "home", return_value=home),
            patch("shutil.which", return_value="C:/ffprobe.exe"),
            patch("subprocess.run", return_value=probe_result),
        ):
            result = production._execute_source_video_validation_stage(
                task, context, WORKFLOW_ID
            )
        return result, context, video_file

    def test_source_video_validation_checkpoints_verified_metadata(self):
        metadata = json.dumps({
            "format": {"duration": "120.5"},
            "streams": [{
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "30/1",
            }],
        })
        with tempfile.TemporaryDirectory() as directory:
            result, context, video_file = self._run_source_video_test(
                directory, "raw_footage/sample.mp4", metadata
            )

            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["width"], 1920)
            self.assertEqual(result["height"], 1080)
            self.assertEqual(result["fps"], 30)
            self.assertTrue(context.checkpoint_called)
            self.assertEqual(
                context.checkpoint_payload["kind"],
                "youtube_source_video_validation",
            )
            self.assertEqual(
                context.checkpoint_payload["source_video_sha256"],
                hashlib.sha256(video_file.read_bytes()).hexdigest(),
            )
            self.assertFalse(result["publishing_performed"])

    def test_source_video_validation_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(YouTubeProductionError):
                self._run_source_video_test(
                    directory,
                    "raw_footage/../../outside.mp4",
                    "{}",
                )

    def test_source_video_validation_rejects_invalid_probe_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(YouTubeProductionError):
                self._run_source_video_test(
                    directory,
                    "raw_footage/sample.mp4",
                    '{"format":{"duration":"0"},"streams":[]}',
                )

            # The helper's context is not returned when validation raises;
            # the exception itself confirms the invalid metadata was rejected.


    def _run_highlight_test(self, home, rms_output, expected_hash=None):
        project = home / "HermesResearch" / "youtube-viral-bot"
        footage = project / "raw_footage"
        footage.mkdir(parents=True, exist_ok=True)
        video_file = footage / "sample.mp4"
        video_file.write_bytes(b"fake-video-content")
        actual_hash = hashlib.sha256(video_file.read_bytes()).hexdigest()

        payload = {
            "schema_version": 1,
            "kind": "youtube_source_video_validation",
            "workflow": "youtube_production",
            "workflow_id": WORKFLOW_ID,
            "task_id": "source-validation-task",
            "stage": "source_video_validation",
            "status": "completed",
            "source_video_path": "raw_footage/sample.mp4",
            "source_video_size_bytes": video_file.stat().st_size,
            "source_video_sha256": expected_hash or actual_hash,
            "duration_seconds": 10.0,
            "external_actions_performed": [],
            "publishing_performed": False,
        }
        context = FakeContext(
            binding={
                "workflow_id": WORKFLOW_ID,
                "stage": "highlight_analysis",
            },
            request=valid_request(),
        )
        context.workflow_stage_checkpoints["source_video_validation"] = {
            "task_id": "source-validation-task",
            "checkpoint_number": 1,
            "payload": payload,
        }
        task = SimpleNamespace(
            task_id="highlight-test-task",
            assigned_agent="youtube_highlight_analyst",
        )
        ffmpeg_result = SimpleNamespace(
            returncode=0, stdout="", stderr=rms_output
        )

        with (
            patch.object(Path, "home", return_value=home),
            patch.object(production, "PROJECT_ROOT", project),
            patch("shutil.which", return_value="C:/ffmpeg.exe"),
            patch("subprocess.run", return_value=ffmpeg_result) as run,
        ):
            result = production._execute_highlight_analysis_stage(
                task, context, WORKFLOW_ID
            )

        return result, context, video_file, run

    def test_highlight_analysis_uses_measured_rms_windows(self):
        output = (
            "frame:0 pts:0 pts_time:0.0\n"
            "lavfi.astats.Overall.RMS_level=-20.0\n"
            "frame:1 pts:1 pts_time:1.0\n"
            "lavfi.astats.Overall.RMS_level=-10.0\n"
            "frame:2 pts:2 pts_time:5.0\n"
            "lavfi.astats.Overall.RMS_level=-30.0\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            result, context, video_file, run = self._run_highlight_test(
                Path(directory), output
            )

            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["measurement_count"], 3)
            self.assertEqual(len(result["candidate_highlights"]), 2)
            self.assertEqual(
                result["candidate_highlights"][0]["average_rms_db"],
                -15.0,
            )
            self.assertEqual(
                result["candidate_highlights"][0]["peak_rms_db"],
                -10.0,
            )
            self.assertTrue(context.checkpoint_called)
            self.assertEqual(
                context.checkpoint_payload["kind"],
                "youtube_highlight_analysis",
            )
            self.assertEqual(
                context.checkpoint_payload["source_video_sha256"],
                hashlib.sha256(video_file.read_bytes()).hexdigest(),
            )
            self.assertEqual(run.call_args.args[0][3], "-v")
            self.assertEqual(run.call_args.args[0][4], "info")
            self.assertFalse(result["publishing_performed"])

    def test_highlight_analysis_rejects_missing_rms_measurements(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(YouTubeProductionError):
                self._run_highlight_test(
                    Path(directory),
                    "FFmpeg completed but emitted no RMS metadata.",
                )

    def test_highlight_analysis_rejects_changed_source_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(YouTubeProductionError):
                self._run_highlight_test(
                    Path(directory),
                    "frame:0 pts:0 pts_time:0.0\n"
                    "lavfi.astats.Overall.RMS_level=-20.0\n",
                    expected_hash="a" * 64,
                )

if __name__ == "__main__":
    unittest.main()
