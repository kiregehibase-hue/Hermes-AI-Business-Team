import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone

from business.team_blueprint import SpecialistRole, TeamBlueprint
from agents.registry import AgentDefinition, AgentRegistry
from orchestration.task_engine import Task, TaskEngine, TaskStatus
from orchestration.task_store import TaskStore


class BlueprintPersistenceTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "blueprints.db"
        self.store = TaskStore(self.database)

        self.blueprint = TeamBlueprint(
            team_id="ocean_ai",
            display_name="Ocean AI Team",
            industry="marine_biology",
            mission="Build a profitable ocean research business",
            description="Commercialize useful ocean insights",
            roles=(
                SpecialistRole(
                    "research", "Research Specialist",
                    ("Study markets", "Validate evidence"),
                    ("research",),
                    ("market_research",),
                ),
                SpecialistRole(
                    "sales", "Sales Specialist",
                    ("Find customers",),
                    ("sales",),
                    (),
                ),
            ),
            workflows=("research_to_product",),
            revenue_streams=("research_contracts", "data_products"),
            kpis=("monthly_revenue", "customer_retention"),
        )

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_blueprint_and_agents_persist_after_reopen(self):
        self.store.create_team_from_blueprint(self.blueprint)

        self.store.close()
        self.store = TaskStore(self.database)

        loaded = self.store.get_team_blueprint("ocean_ai")
        self.assertEqual(loaded, self.blueprint)

        agents = self.store.all_agent_definitions()
        team_agents = tuple(a for a in agents if a.team == "ocean_ai")

        self.assertEqual(len(team_agents), 2)
        self.assertEqual(
            {a.agent_id for a in team_agents},
            {"ocean_ai_research", "ocean_ai_sales"},
        )

    def test_blueprint_table_exists_after_reopen(self):
        self.store.close()
        self.store = TaskStore(self.database)

        row = self.store._connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='team_blueprints'"
        ).fetchone()

        self.assertIsNotNone(row)

    def test_duplicate_team_rolls_back_new_blueprint(self):
        self.store.create_team_from_blueprint(self.blueprint)

        with self.assertRaises(Exception):
            self.store.create_team_from_blueprint(self.blueprint)

        count = self.store._connection.execute(
            "SELECT COUNT(*) FROM team_blueprints WHERE team_id = ?",
            ("ocean_ai",),
        ).fetchone()[0]

        self.assertEqual(count, 1)
        self.assertEqual(len(self.store.all_agent_definitions()), 2)

    def test_missing_blueprint_returns_none(self):
        self.assertIsNone(self.store.get_team_blueprint("missing_team"))


    def test_task_store_accepts_and_persists_valid_stage_specs(self):
        self.store.create_team_from_blueprint(self.blueprint)

        specs = {
            "research": {
                "role_id": "research",
                "title": "Research ocean markets",
                "instructions": "Analyze demand and validate opportunities.",
                "required_capabilities": ["research"],
                "max_retries": 2,
            },
            "delivery": {
                "role_id": "sales",
                "title": "Deliver customer proposals",
                "instructions": "Prepare and validate customer proposals.",
                "required_capabilities": ["sales"],
                "max_retries": 1,
            },
        }

        workflow = self.store.create_business_workflow(
            "ocean-spec-valid",
            "ocean_ai",
            "Validate ocean business opportunities",
            ["research", "delivery"],
            stage_specs=specs,
        )

        self.assertEqual(workflow["stage_specs"], specs)
        self.assertEqual(
            self.store.get_business_workflow("ocean-spec-valid")["stage_specs"],
            specs,
        )

    def test_request_payload_persists_after_database_reopen(self):
        self.store.create_team_from_blueprint(self.blueprint)

        payload = {
            "workflow": "youtube_production",
            "topic": "AI education",
            "target_audience": "US viewers",
            "target_duration_minutes": 10,
            "options": {"language": "English", "shorts": True},
        }

        workflow = self.store.create_business_workflow(
            "request-payload-reopen",
            "ocean_ai",
            "Create a YouTube production workflow",
            ["research", "delivery"],
            request_payload=payload,
        )

        self.assertEqual(workflow["request_payload"], payload)

        self.store.close()
        self.store = TaskStore(self.database)

        loaded = self.store.get_business_workflow("request-payload-reopen")
        self.assertEqual(loaded["request_payload"], payload)

    def test_blueprint_creation_persists_request_payload(self):
        payload = {"workflow": "youtube_production", "topic": "Technology"}

        workflow = self.store.create_business_with_blueprint(
            self.blueprint,
            "request-payload-blueprint",
            "Create a YouTube workflow",
            ["research", "delivery"],
            request_payload=payload,
        )

        self.assertEqual(workflow["request_payload"], payload)

    def test_request_payload_rejects_invalid_values(self):
        self.store.create_team_from_blueprint(self.blueprint)

        invalid_payloads = (
            [],
            "not-an-object",
            {"unsupported": object()},
            {"not_finite": float("nan")},
            {"not_finite": float("inf")},
        )

        for index, payload in enumerate(invalid_payloads):
            with self.subTest(payload_type=type(payload).__name__, index=index):
                with self.assertRaises(ValueError):
                    self.store.create_business_workflow(
                        f"invalid-request-payload-{index}",
                        "ocean_ai",
                        "Reject invalid request payload",
                        ["research", "delivery"],
                        request_payload=payload,
                    )

    def test_invalid_request_payload_does_not_insert_workflow(self):
        self.store.create_team_from_blueprint(self.blueprint)

        with self.assertRaises(ValueError):
            self.store.create_business_workflow(
                "invalid-request-no-insert",
                "ocean_ai",
                "Reject invalid request payload",
                ["research", "delivery"],
                request_payload={"bad": object()},
            )

        self.assertIsNone(
            self.store.get_business_workflow("invalid-request-no-insert")
        )

    def test_task_store_rejects_unknown_stage_spec_role(self):
        self.store.create_team_from_blueprint(self.blueprint)

        specs = {
            "research": {
                "role_id": "unregistered",
                "title": "Research",
                "instructions": "Research the market.",
                "required_capabilities": ["research"],
                "max_retries": 1,
            },
            "delivery": {
                "role_id": "sales",
                "title": "Delivery",
                "instructions": "Prepare proposals.",
                "required_capabilities": ["sales"],
                "max_retries": 1,
            },
        }

        with self.assertRaises(ValueError):
            self.store.create_business_workflow(
                "ocean-spec-bad-role",
                "ocean_ai",
                "Test invalid role",
                ["research", "delivery"],
                stage_specs=specs,
            )

    def test_task_store_rejects_unsupported_stage_capability(self):
        self.store.create_team_from_blueprint(self.blueprint)

        specs = {
            "research": {
                "role_id": "research",
                "title": "Research",
                "instructions": "Research the market.",
                "required_capabilities": ["sales"],
                "max_retries": 1,
            },
            "delivery": {
                "role_id": "sales",
                "title": "Delivery",
                "instructions": "Prepare proposals.",
                "required_capabilities": ["sales"],
                "max_retries": 1,
            },
        }

        with self.assertRaises(ValueError):
            self.store.create_business_workflow(
                "ocean-spec-bad-capability",
                "ocean_ai",
                "Test invalid capability",
                ["research", "delivery"],
                stage_specs=specs,
            )

    def test_task_store_preserves_legacy_workflow_without_stage_specs(self):
        self.store.create_team_from_blueprint(self.blueprint)

        workflow = self.store.create_business_workflow(
            "ocean-spec-legacy",
            "ocean_ai",
            "Legacy workflow compatibility",
            ["research", "delivery"],
        )

        self.assertEqual(workflow["stage_specs"], {})
        self.assertEqual(workflow["request_payload"], {})
        loaded = self.store.get_business_workflow("ocean-spec-legacy")
        self.assertEqual(loaded["stage_specs"], {})
        self.assertEqual(loaded["request_payload"], {})


    def _create_recoverable_stage_task(self, task_id="recovery-research"):
        self.store.create_team_from_blueprint(self.blueprint)

        specs = {
            "research": {
                "role_id": "research",
                "title": "Research ocean markets",
                "instructions": "Analyze demand and validate opportunities.",
                "required_capabilities": ["research"],
                "max_retries": 2,
            },
            "delivery": {
                "role_id": "sales",
                "title": "Deliver customer proposals",
                "instructions": "Prepare and validate customer proposals.",
                "required_capabilities": ["sales"],
                "max_retries": 1,
            },
        }

        self.store.create_business_workflow(
            "recovery-flow",
            "ocean_ai",
            "Recover a mapped research stage",
            ["research", "delivery"],
            stage_specs=specs,
        )

        task = Task(
            task_id=task_id,
            title="Research ocean markets",
            description="Analyze demand and validate opportunities.",
            required_capabilities=("research",),
            max_retries=2,
        )

        self.store.create_and_bind_business_workflow_stage_task(
            "recovery-flow",
            "research",
            task,
            "ocean_ai_research",
        )

        self.store.claim_assigned_task(
            task_id,
            lease_owner="recovery-test-worker",
        )

        now = datetime.now(timezone.utc)
        expired = (now - timedelta(seconds=30)).isoformat()
        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (expired, task_id),
        )
        self.store._connection.commit()
        return now

    def test_targeted_recovery_reassigns_same_expired_task(self):
        now = self._create_recoverable_stage_task()

        before = self.store.get("recovery-research")
        workflow_before = self.store.get_business_workflow("recovery-flow")

        recovered, status = self.store.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        workflow_after = self.store.get_business_workflow("recovery-flow")

        self.assertEqual(status, "reassigned")
        self.assertEqual(recovered.task_id, before.task_id)
        self.assertEqual(recovered.status, TaskStatus.ASSIGNED)
        self.assertEqual(recovered.assigned_agent, "ocean_ai_research")
        self.assertEqual(recovered.attempts, before.attempts)
        self.assertEqual(recovered.lease_generation, before.lease_generation)
        self.assertIsNone(recovered.lease_owner)
        self.assertIsNone(recovered.lease_expires_at)
        self.assertEqual(
            workflow_after["stage_task_ids"],
            workflow_before["stage_task_ids"],
        )
        self.assertEqual(
            workflow_after["stage_progress"]["research"], "running"
        )

    def test_targeted_recovery_does_not_take_over_active_lease(self):
        now = self._create_recoverable_stage_task()
        future = (now + timedelta(minutes=5)).isoformat()

        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (future, "recovery-research"),
        )
        self.store._connection.commit()

        before = self.store.get("recovery-research")
        recovered, status = self.store.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertEqual(status, "active_lease")
        self.assertEqual(recovered.status, before.status)
        self.assertEqual(recovered.assigned_agent, before.assigned_agent)
        self.assertEqual(recovered.lease_owner, before.lease_owner)
        self.assertEqual(
            recovered.lease_expires_at, before.lease_expires_at
        )
        self.assertEqual(recovered.attempts, before.attempts)

    def test_targeted_recovery_marks_retry_exhaustion_failed(self):
        now = self._create_recoverable_stage_task()

        self.store._connection.execute(
            "UPDATE tasks SET attempts = 3 WHERE task_id = ?",
            ("recovery-research",),
        )
        self.store._connection.commit()

        recovered, status = self.store.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )
        workflow = self.store.get_business_workflow("recovery-flow")

        self.assertEqual(status, "retry_exhausted")
        self.assertEqual(recovered.status, TaskStatus.FAILED)
        self.assertIsNone(recovered.assigned_agent)
        self.assertIsNone(recovered.lease_owner)
        self.assertEqual(workflow["stage_progress"]["research"], "failed")
        self.assertEqual(workflow["status"], "failed")
        self.assertEqual(
            workflow["stage_task_ids"]["research"], "recovery-research"
        )

    def test_targeted_recovery_rejects_mapping_mismatch(self):
        now = self._create_recoverable_stage_task()

        before = self.store.get("recovery-research")
        recovered, status = self.store.recover_business_workflow_stage_task(
            "recovery-flow", "research", "different-task-id", now=now
        )

        after = self.store.get("recovery-research")

        self.assertEqual(status, "mapping_mismatch")
        self.assertIsNone(recovered)
        self.assertEqual(after.status, before.status)
        self.assertEqual(after.assigned_agent, before.assigned_agent)
        self.assertEqual(after.attempts, before.attempts)
        self.assertEqual(after.lease_owner, before.lease_owner)

    def test_targeted_recovery_leaves_unrelated_expired_task_untouched(self):
        now = self._create_recoverable_stage_task()

        unrelated = Task(
            task_id="unrelated-expired",
            title="Unrelated task",
            description="Must not be globally recovered.",
            required_capabilities=("other",),
            max_retries=2,
        )
        self.store.save(unrelated)

        expired = (now - timedelta(minutes=2)).isoformat()
        self.store._connection.execute(
            """
            UPDATE tasks
            SET status = ?, assigned_agent = ?, attempts = 1,
                lease_owner = ?, lease_generation = 4,
                lease_expires_at = ?
            WHERE task_id = ?
            """,
            (
                TaskStatus.RUNNING.value,
                "unrelated-agent",
                "unrelated-worker",
                expired,
                "unrelated-expired",
            ),
        )
        self.store._connection.commit()

        self.store.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        untouched = self.store.get("unrelated-expired")
        self.assertEqual(untouched.status, TaskStatus.RUNNING)
        self.assertEqual(untouched.assigned_agent, "unrelated-agent")
        self.assertEqual(untouched.lease_owner, "unrelated-worker")
        self.assertEqual(untouched.lease_generation, 4)
        self.assertEqual(untouched.lease_expires_at, expired)


    def test_targeted_recovery_preserves_checkpoints_and_approvals(self):
        now = self._create_recoverable_stage_task()
        task_id = "recovery-research"

        self.store._connection.execute(
            """
            INSERT INTO task_checkpoints
                (task_id, checkpoint_number, payload, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (task_id, 1, '{"progress": "research started"}',
             "2026-12-20T10:00:00+00:00"),
        )
        self.store._connection.execute(
            """
            INSERT INTO action_approvals (
                approval_id, task_id, action_type, target,
                payload_sha256, approved_by, approved_at,
                expires_at, consumed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "recovery-approval-1", task_id, "publish",
                "customer-report", "a" * 64, "owner",
                "2026-12-20T10:01:00+00:00",
                "2026-12-21T10:01:00+00:00", None,
            ),
        )
        self.store._connection.execute(
            """
            INSERT INTO action_approval_events (
                approval_id, task_id, action_type, decision,
                reason, occurred_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "recovery-approval-1", task_id, "publish",
                "approved", "Owner approval recorded",
                "2026-12-20T10:01:00+00:00",
            ),
        )
        self.store._connection.commit()

        def records(table):
            return self.store._connection.execute(
                f"SELECT * FROM {table} WHERE task_id = ? ORDER BY 1",
                (task_id,),
            ).fetchall()

        before = {
            table: records(table)
            for table in (
                "task_checkpoints",
                "action_approvals",
                "action_approval_events",
            )
        }

        recovered, status = self.store.recover_business_workflow_stage_task(
            "recovery-flow", "research", task_id, now=now
        )

        after = {
            table: records(table)
            for table in (
                "task_checkpoints",
                "action_approvals",
                "action_approval_events",
            )
        }

        self.assertEqual(status, "reassigned")
        self.assertEqual(recovered.task_id, task_id)
        self.assertEqual(recovered.status, TaskStatus.ASSIGNED)
        self.assertEqual(after, before)



    def _create_recovery_engine(self, agent_override=None):
        registry = AgentRegistry()
        definitions = self.store.all_agent_definitions()

        for agent in definitions:
            if agent.agent_id == "ocean_ai_research" and agent_override:
                agent = agent_override
            registry.register(agent)

        return TaskEngine(store=self.store, registry=registry)

    def test_task_engine_recovers_and_preserves_cached_task(self):
        now = self._create_recoverable_stage_task()
        engine = self._create_recovery_engine()
        cached = engine.get("recovery-research")
        original_attempts = cached.attempts
        original_generation = cached.lease_generation

        recovered, status = engine.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertEqual(status, "reassigned")
        self.assertIs(recovered, cached)
        self.assertIs(engine.get("recovery-research"), cached)
        self.assertEqual(cached.status, TaskStatus.ASSIGNED)
        self.assertEqual(cached.assigned_agent, "ocean_ai_research")
        self.assertEqual(cached.attempts, original_attempts)
        self.assertEqual(cached.lease_generation, original_generation)

    def test_task_engine_does_not_take_over_active_lease(self):
        now = self._create_recoverable_stage_task()
        future = (now + timedelta(minutes=5)).isoformat()
        self.store._connection.execute(
            "UPDATE tasks SET lease_expires_at = ? WHERE task_id = ?",
            (future, "recovery-research"),
        )
        self.store._connection.commit()

        engine = self._create_recovery_engine()
        cached = engine.get("recovery-research")

        recovered, status = engine.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertEqual(status, "active_lease")
        self.assertIs(recovered, cached)
        self.assertEqual(cached.status, TaskStatus.RUNNING)
        self.assertEqual(self.store.get("recovery-research").status,
                         TaskStatus.RUNNING)

    def test_task_engine_syncs_retry_exhaustion(self):
        now = self._create_recoverable_stage_task()
        self.store._connection.execute(
            "UPDATE tasks SET attempts = 3 WHERE task_id = ?",
            ("recovery-research",),
        )
        self.store._connection.commit()

        engine = self._create_recovery_engine()
        cached = engine.get("recovery-research")

        recovered, status = engine.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertEqual(status, "retry_exhausted")
        self.assertIs(recovered, cached)
        self.assertEqual(cached.status, TaskStatus.FAILED)
        self.assertEqual(
            self.store.get("recovery-research").status,
            TaskStatus.FAILED,
        )

    def test_task_engine_refuses_recovery_without_registry(self):
        now = self._create_recoverable_stage_task()
        engine = TaskEngine(store=self.store)

        recovered, status = engine.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertIsNone(recovered)
        self.assertEqual(status, "registry_unavailable")
        self.assertEqual(
            self.store.get("recovery-research").status,
            TaskStatus.RUNNING,
        )

    def test_task_engine_refuses_unregistered_specialist(self):
        now = self._create_recoverable_stage_task()
        engine = TaskEngine(store=self.store, registry=AgentRegistry())

        recovered, status = engine.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertIsNone(recovered)
        self.assertEqual(status, "specialist_unregistered")
        self.assertEqual(
            self.store.get("recovery-research").status,
            TaskStatus.RUNNING,
        )

    def test_task_engine_refuses_disabled_specialist(self):
        now = self._create_recoverable_stage_task()
        agent = AgentDefinition(
            agent_id="ocean_ai_research",
            name="Research Specialist",
            team="ocean_ai",
            capabilities=("research", "team:ocean_ai"),
            enabled=False,
        )
        engine = self._create_recovery_engine(agent_override=agent)

        recovered, status = engine.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertIsNone(recovered)
        self.assertEqual(status, "specialist_disabled")
        self.assertEqual(
            self.store.get("recovery-research").status,
            TaskStatus.RUNNING,
        )

    def test_task_engine_refuses_specialist_missing_capabilities(self):
        now = self._create_recoverable_stage_task()
        agent = AgentDefinition(
            agent_id="ocean_ai_research",
            name="Research Specialist",
            team="ocean_ai",
            capabilities=("market_analysis",),
        )
        engine = self._create_recovery_engine(agent_override=agent)

        recovered, status = engine.recover_business_workflow_stage_task(
            "recovery-flow", "research", "recovery-research", now=now
        )

        self.assertIsNone(recovered)
        self.assertEqual(status, "specialist_missing_capabilities")
        self.assertEqual(
            self.store.get("recovery-research").status,
            TaskStatus.RUNNING,
        )
if __name__ == "__main__":
    unittest.main()
