import unittest

from agents.registry import AgentDefinition, AgentRegistry
from orchestration.task_engine import Task, TaskEngine, TaskStatus


class TaskAssignmentTests(unittest.TestCase):

    def setUp(self):
        self.registry = AgentRegistry()
        self.registry.register(
            AgentDefinition(
                agent_id="research-agent",
                name="Research Agent",
                team="business_research",
                capabilities=("market_analysis", "research"),
                max_concurrency=1,
            )
        )
        self.engine = TaskEngine(registry=self.registry)

    def create_task(self, task_id="task-001", capabilities=("market_analysis",)):
        return self.engine.create(
            Task(
                task_id,
                "Research market",
                "Analyze market demand",
                capabilities,
            )
        )

    def test_valid_agent_can_be_assigned(self):
        task = self.create_task()
        self.engine.assign(task.task_id, "research-agent")

        self.assertEqual(task.status, TaskStatus.ASSIGNED)
        self.assertEqual(task.assigned_agent, "research-agent")

    def test_unknown_agent_is_rejected(self):
        task = self.create_task()

        with self.assertRaisesRegex(ValueError, "Unknown agent"):
            self.engine.assign(task.task_id, "missing-agent")

        self.assertEqual(task.status, TaskStatus.PENDING)

    def test_disabled_agent_is_rejected(self):
        self.registry.register(
            AgentDefinition(
                agent_id="disabled-agent",
                name="Disabled Agent",
                team="research",
                capabilities=("market_analysis",),
                enabled=False,
            )
        )
        task = self.create_task()

        with self.assertRaisesRegex(ValueError, "disabled"):
            self.engine.assign(task.task_id, "disabled-agent")

        self.assertEqual(task.status, TaskStatus.PENDING)

    def test_missing_capability_is_rejected(self):
        task = self.create_task(capabilities=("market_analysis", "finance"))

        with self.assertRaisesRegex(ValueError, "lacks required capabilities"):
            self.engine.assign(task.task_id, "research-agent")

        self.assertEqual(task.status, TaskStatus.PENDING)

    def test_agent_concurrency_limit_is_enforced(self):
        first = self.create_task("task-001")
        second = self.create_task("task-002")

        self.engine.assign(first.task_id, "research-agent")

        with self.assertRaisesRegex(ValueError, "concurrency limit"):
            self.engine.assign(second.task_id, "research-agent")

        self.assertEqual(second.status, TaskStatus.PENDING)

    def test_completed_task_releases_concurrency_slot(self):
        first = self.create_task("task-001")
        second = self.create_task("task-002")

        self.engine.assign(first.task_id, "research-agent")
        self.engine.start(first.task_id)
        self.engine.complete(first.task_id, "Research complete")

        self.engine.assign(second.task_id, "research-agent")
        self.assertEqual(second.status, TaskStatus.ASSIGNED)


if __name__ == "__main__":
    unittest.main()
