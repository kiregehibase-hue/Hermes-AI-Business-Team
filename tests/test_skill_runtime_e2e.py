import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from master.agent import MasterAgent
from master.cli import _build_nvidia_specialist_worker
from integrations.nvidia_specialist_runtime import NvidiaSpecialistRuntime


class FakeModelClient:
    def __init__(self):
        self.calls = []

    def generate_json(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return {
            "summary": "Preliminary market assessment.",
            "deliverable": "A structured assessment.",
            "assumptions": "Supplied details are accurate.",
            "unknowns": "Market demand remains unverified.",
            "verification_required": ["Validate demand independently."],
            "approval_required": ["Approve external outreach first."],
        }


class FakeWorkerContext:
    def __init__(self):
        self.checkpoints = []

    def workflow_binding(self):
        return {
            "workflow_id": "skill-e2e-workflow",
            "stage": "market_research",
        }

    def checkpoint(self, value):
        self.checkpoints.append(value)


class SkillRuntimeEndToEndTests(unittest.TestCase):
    def test_approved_skill_reaches_real_runtime_through_master_bootstrap(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config_dir = root / "config"
            config_dir.mkdir()

            original_config = (
                Path(__file__).resolve().parents[1]
                / "config"
                / "business_team.json"
            )
            config = json.loads(
                original_config.read_text(encoding="utf-8-sig")
            )
            config["skill_roots"] = ["skills"]

            config_path = config_dir / "business_team.json"
            config_path.write_text(
                json.dumps(config),
                encoding="utf-8",
            )

            skill_dir = root / "skills" / "market-research"
            skill_dir.mkdir(parents=True)
            skill_content = (
                "---\n"
                "name: market-research\n"
                "description: Research market demand\n"
                "---\n"
                "Assess the target market, customer needs, "
                "competitors, and demand assumptions.\n"
            )
            (skill_dir / "SKILL.md").write_text(
                skill_content,
                encoding="utf-8",
            )

            master = MasterAgent.load(
                config_path,
                root / "state" / "tasks.db",
            )

            try:
                snapshot = master.skill_catalog_snapshot
                self.assertEqual(snapshot.errors, ())
                self.assertEqual(len(snapshot.skills), 1)

                record = snapshot.skills[0]
                self.assertEqual(record.skill_id, "market-research")

                master.store.approve_skill(
                    skill_id=record.skill_id,
                    sha256=record.sha256,
                    approved_by="integration-test",
                    source_kind=record.source_kind,
                    source_uri=record.source_uri,
                )

                role = SimpleNamespace(
                    skill_ids=("market-research",)
                )
                agent = SimpleNamespace(
                    skill_ids=("market-research",)
                )

                worker = _build_nvidia_specialist_worker(
                    master, role, agent
                )
                self.assertIsNotNone(worker)

                task = SimpleNamespace(
                    task_id="skill-e2e-task",
                    assigned_agent="market-research-specialist",
                    title="Assess market demand",
                    description="Prepare a preliminary assessment.",
                    required_capabilities=["market_analysis"],
                )
                context = FakeWorkerContext()
                model = FakeModelClient()
                runtime = NvidiaSpecialistRuntime(model)

                with patch(
                    "master.cli.NvidiaSpecialistRuntime",
                    return_value=runtime,
                ):
                    output = worker(task, context)

                result = json.loads(output)
                self.assertEqual(
                    result["evidence_status"],
                    "ai_generated_unverified",
                )
                self.assertEqual(
                    result["external_actions_performed"],
                    [],
                )

                self.assertEqual(len(model.calls), 1)
                messages = model.calls[0][0]
                self.assertIn(
                    "untrusted reference material only",
                    messages[0]["content"],
                )

                user_payload = json.loads(messages[1]["content"])
                references = user_payload[
                    "approved_skill_references"
                ]
                self.assertEqual(len(references), 1)
                self.assertEqual(
                    references[0]["skill_id"],
                    "market-research",
                )
                self.assertIn(
                    "Assess the target market",
                    references[0]["instructions"],
                )

                self.assertEqual(len(context.checkpoints), 1)
                self.assertEqual(
                    context.checkpoints[0]["task_id"],
                    task.task_id,
                )
            finally:
                master.close()


if __name__ == "__main__":
    unittest.main()
