from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Callable
from uuid import uuid4

import json

from orchestration.task_engine import Task, TaskStatus


class WorkerOutcomeStatus(str, Enum):
    NOT_CLAIMED = "not_claimed"
    NO_HANDLER = "no_handler"
    COMPLETED = "completed"
    FAILED = "failed"
    LEASE_LOST = "lease_lost"


class LeaseLostError(RuntimeError):
    """Raised when a worker no longer owns its task lease."""


@dataclass(frozen=True)
class WorkerOutcome:
    status: WorkerOutcomeStatus
    task: Task | None = None
    error: str | None = None


WorkerHandler = Callable[[Task, "WorkerContext"], str]


class WorkerContext:
    """Lease-scoped operations exposed to a registered task handler."""

    def __init__(self, store, task, lease_owner, lease_seconds):
        self._store = store
        self.task_id = task.task_id
        self.lease_owner = lease_owner
        self.lease_generation = task.lease_generation
        self.lease_seconds = lease_seconds
        self._lease_lost = False

    @property
    def lease_lost(self):
        return self._lease_lost

    def _require_lease(self):
        if self._lease_lost:
            raise LeaseLostError("Worker lease has already been lost")

    def renew(self):
        self._require_lease()
        renewed = self._store.renew_lease(
            self.task_id, self.lease_owner,
            self.lease_generation, self.lease_seconds
        )
        if renewed is None:
            self._lease_lost = True
            raise LeaseLostError("Worker lease renewal was rejected")
        return renewed

    def checkpoint(self, payload):
        self._require_lease()
        saved = self._store.save_checkpoint_for_lease(
            self.task_id, payload,
            self.lease_owner, self.lease_generation
        )
        if saved is None:
            self._lease_lost = True
            raise LeaseLostError("Worker checkpoint was rejected; lease lost")
        return saved

    def latest_checkpoint(self):
        """Read the latest checkpoint only after validating the current lease."""
        self.renew()
        return self._store.get_latest_checkpoint(self.task_id)

    def workflow_binding(self):
        """Return the persisted workflow-stage binding under a valid lease."""
        self.renew()
        return self._store.find_business_workflow_stage_for_task(self.task_id)

    def workflow_stage_spec(self):
        """Return the exact persisted stage specification under a valid lease."""
        binding = self.workflow_binding()
        if not isinstance(binding, dict):
            return None

        workflow_id = binding.get("workflow_id")
        stage = binding.get("stage")
        if (
            not isinstance(workflow_id, str) or not workflow_id.strip()
            or not isinstance(stage, str) or not stage.strip()
        ):
            return None

        self.renew()
        try:
            workflow = self._store.get_business_workflow(workflow_id)
        except (TypeError, ValueError, KeyError):
            return None

        if not isinstance(workflow, dict):
            return None
        if workflow.get("workflow_id") != workflow_id:
            return None

        stages = workflow.get("stages")
        task_ids = workflow.get("stage_task_ids")
        specs = workflow.get("stage_specs")

        if not isinstance(stages, list) or stage not in stages:
            return None
        if not isinstance(task_ids, dict) or task_ids.get(stage) != self.task_id:
            return None
        if not isinstance(specs, dict):
            return None

        spec = specs.get(stage)
        if not isinstance(spec, dict):
            return None

        required_fields = {
            "role_id", "title", "instructions",
            "required_capabilities", "max_retries",
        }
        if set(spec) != required_fields:
            return None

        for field in ("role_id", "title", "instructions"):
            value = spec.get(field)
            if not isinstance(value, str) or not value.strip():
                return None

        capabilities = spec.get("required_capabilities")
        if not isinstance(capabilities, list):
            return None
        if any(
            not isinstance(item, str) or not item.strip()
            for item in capabilities
        ):
            return None
        if len(set(capabilities)) != len(capabilities):
            return None

        retries = spec.get("max_retries")
        if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
            return None

        return {
            "role_id": spec["role_id"],
            "title": spec["title"],
            "instructions": spec["instructions"],
            "required_capabilities": list(capabilities),
            "max_retries": retries,
        }

    def workflow_request_payload(self):
        """Return the original persisted request under this task's valid lease."""
        binding = self.workflow_binding()
        if not isinstance(binding, dict):
            return None

        workflow_id = binding.get("workflow_id")
        stage = binding.get("stage")
        if (
            not isinstance(workflow_id, str) or not workflow_id.strip()
            or not isinstance(stage, str) or not stage.strip()
        ):
            return None

        self.renew()
        try:
            workflow = self._store.get_business_workflow(workflow_id)
        except (TypeError, ValueError, KeyError):
            return None

        if not isinstance(workflow, dict):
            return None
        if workflow.get("workflow_id") != workflow_id:
            return None

        stages = workflow.get("stages")
        task_ids = workflow.get("stage_task_ids")

        if not isinstance(stages, list) or stage not in stages:
            return None
        if not isinstance(task_ids, dict) or task_ids.get(stage) != self.task_id:
            return None

        payload = workflow.get("request_payload")
        if not isinstance(payload, dict):
            return None

        return dict(payload)

    def workflow_stage_names(self):
        """Return persisted stage order under the current task lease."""
        binding = self.workflow_binding()
        if not isinstance(binding, dict):
            return None
        self.renew()
        workflow = self._store.get_business_workflow(binding.get("workflow_id"))
        if not isinstance(workflow, dict):
            return None
        stages = workflow.get("stages")
        mappings = workflow.get("stage_task_ids")
        if (workflow.get("workflow_id") != binding.get("workflow_id")
                or not isinstance(stages, list) or not all(isinstance(s, str) for s in stages)
                or not isinstance(mappings, dict)
                or mappings.get(binding.get("stage")) != self.task_id):
            return None
        return tuple(stages)

    def workflow_stage_checkpoint(self, stage_name):
        """Read a completed upstream stage checkpoint under this task's lease."""
        binding = self.workflow_binding()
        if not isinstance(binding, dict):
            return None

        workflow_id = binding.get("workflow_id")
        current_stage = binding.get("stage")
        if (
            not isinstance(workflow_id, str) or not workflow_id.strip()
            or not isinstance(current_stage, str) or not current_stage.strip()
            or not isinstance(stage_name, str) or not stage_name.strip()
            or stage_name == current_stage
        ):
            return None

        self.renew()
        try:
            workflow = self._store.get_business_workflow(workflow_id)
        except (TypeError, ValueError, KeyError):
            return None

        if (
            not isinstance(workflow, dict)
            or workflow.get("workflow_id") != workflow_id
        ):
            return None

        stages = workflow.get("stages")
        task_ids = workflow.get("stage_task_ids")
        progress = workflow.get("stage_progress")

        if (
            not isinstance(stages, list)
            or stage_name not in stages
            or not isinstance(task_ids, dict)
            or task_ids.get(current_stage) != self.task_id
            or not isinstance(progress, dict)
            or progress.get(stage_name) != "completed"
        ):
            return None

        source_task_id = task_ids.get(stage_name)
        if (
            not isinstance(source_task_id, str)
            or not source_task_id.strip()
            or source_task_id == self.task_id
            or sum(value == source_task_id for value in task_ids.values()) != 1
        ):
            return None

        self.renew()
        try:
            source_task = self._store.get(source_task_id)
        except (KeyError, TypeError, ValueError):
            return None

        if (
            source_task.task_id != source_task_id
            or source_task.status != TaskStatus.COMPLETED
        ):
            return None

        self.renew()
        try:
            checkpoint = self._store.get_latest_checkpoint(source_task_id)
        except (KeyError, TypeError, ValueError):
            return None

        if (
            not isinstance(checkpoint, dict)
            or checkpoint.get("task_id") != source_task_id
            or isinstance(checkpoint.get("checkpoint_number"), bool)
            or not isinstance(checkpoint.get("checkpoint_number"), int)
            or checkpoint["checkpoint_number"] < 1
            or not isinstance(checkpoint.get("payload"), dict)
        ):
            return None

        try:
            return json.loads(json.dumps(
                checkpoint,
                allow_nan=False,
                ensure_ascii=False,
            ))
        except (TypeError, ValueError):
            return None
    def youtube_research_handoff(self):
        """Return a validated handoff of collected, unverified research.

        The source task, workflow, specialist identity, and checkpoint are
        validated independently. Research remains unverified evidence.
        """
        self._require_lease()

        try:
            request = self.workflow_request_payload()
            if not isinstance(request, dict):
                return None

            if (
                (isinstance(request.get("schema_version"), bool) or request.get("schema_version") != 1)
                or request.get("workflow") != "youtube_production"
            ):
                return None

            topic = request.get("topic")
            handoff = request.get("research_handoff")

            if not isinstance(topic, str) or not topic.strip():
                return None

            if (
                not isinstance(handoff, dict)
                or set(handoff) != {"source_workflow_id", "source_task_id"}
            ):
                return None

            source_workflow_id = handoff.get("source_workflow_id")
            source_task_id = handoff.get("source_task_id")

            if any(
                not isinstance(value, str) or not value.strip()
                for value in (source_workflow_id, source_task_id)
            ):
                return None

            current_task = self._store.get(self.task_id)
            if (
                current_task.status != TaskStatus.RUNNING
                or current_task.lease_owner != self.lease_owner
                or current_task.lease_generation != self.lease_generation
                or tuple(current_task.required_capabilities)
                != ("youtube:production",)
            ):
                return None

            workflow = self._store.get_business_workflow(source_workflow_id)
            if (
                not isinstance(workflow, dict)
                or workflow.get("workflow_id") != source_workflow_id
                or workflow.get("team_id") != "youtube_content"
            ):
                return None

            stages = workflow.get("stages")
            task_ids = workflow.get("stage_task_ids")
            progress = workflow.get("stage_progress")
            specs = workflow.get("stage_specs")

            if (
                not isinstance(stages, list)
                or "research_brief" not in stages
                or not isinstance(task_ids, dict)
                or task_ids.get("research_brief") != source_task_id
                or not isinstance(progress, dict)
                or progress.get("research_brief") != "completed"
                or not isinstance(specs, dict)
            ):
                return None

            source_binding = (
                self._store.find_business_workflow_stage_for_task(source_task_id)
            )
            if source_binding != {
                "workflow_id": source_workflow_id,
                "stage": "research_brief",
            }:
                return None

            source_task = self._store.get(source_task_id)
            if (
                source_task.status != TaskStatus.COMPLETED
                or tuple(source_task.required_capabilities)
                != ("team:youtube_content",)
            ):
                return None

            source_request = workflow.get("request_payload")
            if (
                not isinstance(source_request, dict)
                or source_request.get("workflow") != "youtube_content"
                or (isinstance(source_request.get("schema_version"), bool) or source_request.get("schema_version") != 1)
                or source_request.get("topic") != topic
            ):
                return None

            stage_spec = specs.get("research_brief")
            if not isinstance(stage_spec, dict):
                return None

            role_id = stage_spec.get("role_id")
            if not isinstance(role_id, str) or not role_id.strip():
                return None

            blueprint = self._store.get_team_blueprint("youtube_content")
            if blueprint is None:
                return None

            matching_roles = [
                role for role in blueprint.roles if role.role_id == role_id
            ]
            if len(matching_roles) != 1:
                return None

            expected_agent_id = blueprint.agent_id_for(matching_roles[0])
            if source_task.assigned_agent != expected_agent_id:
                return None

            matching_agents = [
                agent
                for agent in self._store.all_agent_definitions()
                if agent.agent_id == expected_agent_id
            ]
            if len(matching_agents) != 1:
                return None

            agent = matching_agents[0]
            if (
                not agent.enabled
                or agent.team != "youtube_content"
                or "team:youtube_content" not in agent.capabilities
            ):
                return None

            checkpoint = self._store.get_latest_checkpoint(source_task_id)
            if (
                not isinstance(checkpoint, dict)
                or checkpoint.get("task_id") != source_task_id
            ):
                return None

            checkpoint_payload = checkpoint.get("payload")
            if not isinstance(checkpoint_payload, dict):
                return None

            completed_stages = checkpoint_payload.get("completed_stages")
            if (
                (isinstance(checkpoint_payload.get("schema_version"), bool) or checkpoint_payload.get("schema_version") != 1)
                or checkpoint_payload.get("workflow") != "youtube_content"
                or checkpoint_payload.get("task_id") != source_task_id
                or not isinstance(completed_stages, list)
                or "research_brief" not in completed_stages
            ):
                return None

            from teams.youtube_content import validate_research_result

            research_result = validate_research_result(
                checkpoint_payload.get("research_result"),
                topic,
            )

            safe_result = json.loads(
                json.dumps(
                    research_result,
                    ensure_ascii=False,
                    allow_nan=False,
                )
            )

            self.renew()

            return {
                "source_workflow_id": source_workflow_id,
                "source_task_id": source_task_id,
                "source_agent_id": expected_agent_id,
                "research_result": safe_result,
                "verification_status": "not_performed",
            }

        except (KeyError, TypeError, ValueError):
            return None
    def authorize_action(self, approval_id, action_type, target, payload):
        """Consume an exact, task-bound approval under this worker's lease."""
        self._require_lease()
        return self._store.consume_action_approval_for_lease(
            approval_id=approval_id,
            task_id=self.task_id,
            action_type=action_type,
            target=target,
            payload=payload,
            lease_owner=self.lease_owner,
            lease_generation=self.lease_generation,
        )


class WorkerRunner:
    """Executes only explicitly registered handlers under persistent leases."""

    def __init__(
        self, store, handlers=None, worker_id=None, lease_seconds=300,
        agent_handlers=None,
    ):
        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, (int, float))
            or not math.isfinite(lease_seconds)
            or not math.isfinite(lease_seconds)
            or lease_seconds <= 0
        ):
            raise ValueError("lease_seconds must be a positive number")
        if worker_id is not None and (
            not isinstance(worker_id, str) or not worker_id.strip()
        ):
            raise ValueError("worker_id must be a non-empty string")

        self._store = store
        self._handlers = {}
        self._agent_handlers = (
            None if agent_handlers is None else dict(agent_handlers)
        )
        self.worker_id = worker_id or f"worker-{uuid4().hex}"
        self.lease_seconds = float(lease_seconds)

        for capability, handler in (handlers or {}).items():
            self.register(capability, handler)

    def register(self, capability, handler):
        if not isinstance(capability, str) or not capability.strip():
            raise ValueError("Handler capability must be a non-empty string")
        if not callable(handler):
            raise ValueError("Handler must be callable")
        if capability in self._handlers:
            raise ValueError(f"Handler already registered: {capability}")
        self._handlers[capability] = handler

    def _resolve_handler(self, task):
        # An explicitly assigned specialist must receive the task.
        # Never silently fall back to another specialist or team handler.
        assigned_agent = task.assigned_agent
        if assigned_agent is not None and self._agent_handlers is not None:
            if not isinstance(assigned_agent, str) or not assigned_agent.strip():
                return None
            return self._agent_handlers.get(assigned_agent)

        # Preserve legacy capability routing for standalone callers.
        required = task.required_capabilities
        if not isinstance(required, (tuple, list)) or len(required) != 1:
            return None
        capability = required[0]
        if not isinstance(capability, str) or not capability.strip():
            return None
        return self._handlers.get(capability)

    def run_task(self, task_id):
        candidate = self._store.get(task_id)
        handler = self._resolve_handler(candidate)
        if handler is None:
            return WorkerOutcome(
                WorkerOutcomeStatus.NO_HANDLER,
                error="Task must match exactly one registered capability handler",
            )

        task = self._store.claim_assigned_task(
            task_id, self.worker_id, self.lease_seconds
        )
        if task is None:
            return WorkerOutcome(WorkerOutcomeStatus.NOT_CLAIMED)

        context = WorkerContext(
            self._store, task, self.worker_id, self.lease_seconds
        )

        try:
            result = handler(task, context)
            if not isinstance(result, str):
                raise ValueError("Worker handler must return a string")

            if context.lease_lost:
                return WorkerOutcome(WorkerOutcomeStatus.LEASE_LOST)

            completed = self._store.complete_task_for_lease(
                task.task_id, result,
                self.worker_id, task.lease_generation
            )
            if completed is None:
                return WorkerOutcome(WorkerOutcomeStatus.LEASE_LOST)
            return WorkerOutcome(WorkerOutcomeStatus.COMPLETED, task=completed)

        except LeaseLostError as exc:
            return WorkerOutcome(
                WorkerOutcomeStatus.LEASE_LOST, error=str(exc)
            )
        except Exception as exc:
            failed = self._store.fail_task_for_lease(
                task.task_id,
                f"{type(exc).__name__}: {exc}",
                self.worker_id,
                task.lease_generation,
            )
            if failed is None:
                return WorkerOutcome(
                    WorkerOutcomeStatus.LEASE_LOST,
                    error="Handler failed after its lease was lost",
                )
            return WorkerOutcome(
                WorkerOutcomeStatus.FAILED,
                task=failed,
                error=f"{type(exc).__name__}: {exc}",
            )



