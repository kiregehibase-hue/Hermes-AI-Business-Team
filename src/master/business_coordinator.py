import json
import hashlib
from dataclasses import fields

from business.team_blueprint import TeamBlueprint, validate_stage_specs
from orchestration.task_engine import Task, TaskStatus
from orchestration.worker_runner import WorkerRunner, WorkerOutcomeStatus
from orchestration.stage_contracts import StageContractRegistry
from teams.business_research_contracts import (
    CAPABILITY as BUSINESS_RESEARCH_CAPABILITY,
    STAGE as MARKET_DEFINITION_STAGE,
    validate_market_definition_deliverable,
    PLANNING_STAGE,
    validate_planning_deliverable,
)
from teams.youtube_content import (
    YouTubeRequestError,
    parse_request as youtube_parse_request,
    validate_research_result as youtube_validate_research,
)


class BusinessCoordinator:
    """Coordinates business-team creation and persistent workflow tracking."""

    def __init__(self, master):
        if master is None:
            raise ValueError("MasterAgent is required.")
        self.master = master
        self.stage_contracts = StageContractRegistry()
        self.stage_contracts.register(
            BUSINESS_RESEARCH_CAPABILITY,
            MARKET_DEFINITION_STAGE,
            validate_market_definition_deliverable,
        )
        self.stage_contracts.register(
            BUSINESS_RESEARCH_CAPABILITY,
            PLANNING_STAGE,
            validate_planning_deliverable,
        )
        self.stage_contracts.register(
            "team:youtube_content",
            "research_brief",
            self._validate_youtube_research,
        )
    def _validate_youtube_research(self, result, task, workflow_id):
        """Bound validator for YouTube research_brief stage."""
        workflow = self.master.store.get_business_workflow(workflow_id)
        if workflow is None:
            raise ValueError("Workflow does not exist.")
        
        if workflow.get("team_id") != "youtube_content":
            raise ValueError("Workflow is not for youtube_content team.")
        
        request_payload = workflow.get("request_payload")
        if not isinstance(request_payload, dict):
            raise ValueError("Persisted request payload must be a dictionary.")
        
        schema_version = request_payload.get("schema_version")
        if schema_version != 1 or isinstance(schema_version, bool):
            raise ValueError("schema_version must be exactly integer 1.")
        
        if request_payload.get("workflow") != "youtube_content":
            raise ValueError("Persisted workflow must be 'youtube_content'.")
        
        topic = request_payload.get("topic")
        if not isinstance(topic, str) or not topic.strip():
            raise ValueError("Topic must be a non-empty string.")
        
        try:
            parsed_result = json.loads(result)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Research result must be valid JSON.") from exc

        if isinstance(parsed_result, dict) and parsed_result.get("status") == "plan_created":
            if (parsed_result.get("workflow") != "youtube_content"
                    or parsed_result.get("topic") != topic
                    or "research_brief" not in parsed_result.get("completed_stages", [])):
                raise ValueError("YouTube research plan identity is invalid.")
            parsed_result = parsed_result.get("research_brief")
        return youtube_validate_research(parsed_result, topic)


    def create_business(
        self, blueprint, workflow_id, objective, stages, stage_specs=None,
        request_payload=None
    ):
        if not isinstance(blueprint, TeamBlueprint):
            raise TypeError("blueprint must be a TeamBlueprint")

        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise ValueError("A workflow ID is required.")

        if not isinstance(objective, str) or not objective.strip():
            raise ValueError("A business objective is required.")

        if not isinstance(stages, (list, tuple)) or not stages:
            raise ValueError("At least one workflow stage is required.")

        if any(not isinstance(stage, str) or not stage.strip()
               for stage in stages):
            raise ValueError("Every stage must be a non-empty string.")

        normalized_stages = [stage.strip() for stage in stages]
        if len(set(normalized_stages)) != len(normalized_stages):
            raise ValueError("Workflow stages must have unique names.")

        workflow_id = workflow_id.strip()
        normalized_specs = validate_stage_specs(
            blueprint, normalized_stages, stage_specs
        )

        if self.master.store.get_business_workflow(workflow_id) is not None:
            raise ValueError(f"Workflow already exists: {workflow_id}")

        existing = self.master.store.get_team_blueprint(blueprint.team_id)
        if existing is not None:
            if existing != blueprint:
                raise ValueError("Existing team blueprint differs; refusing replacement.")
            agents = blueprint.to_agent_definitions()
            registered = {agent.agent_id: agent for agent in self.master.registry.all()}
            for expected in agents:
                actual = registered.get(expected.agent_id)
                if actual != expected or not actual.enabled:
                    raise ValueError("Existing specialist differs or is disabled: " + expected.agent_id)
            progress = self.master.store.create_business_workflow(
                workflow_id, blueprint.team_id, objective, normalized_stages,
                normalized_specs, request_payload,
            )
        else:
            agents, progress = self.master.create_business_from_blueprint(
                blueprint=blueprint,
                workflow_id=workflow_id,
                objective=objective,
                stages=normalized_stages,
                stage_specs=normalized_specs,
                request_payload=request_payload,
            )

        return {
            "team_id": blueprint.team_id,
            "workflow": progress,
            "agents": agents,
        }

    def get_progress(self, workflow_id):
        return self.master.store.get_business_workflow(workflow_id)

    def complete_stage_from_task(
        self, workflow_id, stage, task_id, expected_agent_id
    ):
        """Validate registered specialist contracts before stage completion."""
        workflow = self.master.store.get_business_workflow(workflow_id)
        if workflow is None:
            raise ValueError("Workflow does not exist.")

        specs = workflow.get("stage_specs")
        spec = specs.get(stage) if isinstance(specs, dict) else None
        spec_capabilities = (
            spec.get("required_capabilities")
            if isinstance(spec, dict) else None
        )

        try:
            task = self.master.store.get(task_id)
        except KeyError as exc:
            raise ValueError("Task does not exist.") from exc

        task_capabilities = getattr(task, "required_capabilities", None)

        registered = []
        for capabilities in (spec_capabilities, task_capabilities):
            if isinstance(capabilities, (list, tuple)):
                for capability in capabilities:
                    if (
                        isinstance(capability, str)
                        and capability not in registered
                        and self.stage_contracts.has_contract(
                            capability, stage
                        )
                    ):
                        registered.append(capability)

        if registered:
            if (
                not isinstance(spec_capabilities, (list, tuple))
                or not isinstance(task_capabilities, (list, tuple))
                or len(spec_capabilities) != 1
                or len(task_capabilities) != 1
                or tuple(spec_capabilities) != tuple(task_capabilities)
                or spec_capabilities[0] not in registered
            ):
                raise ValueError(
                    "Contract-backed task capabilities must exactly match "
                    "the stage specification."
                )

            mappings = workflow.get("stage_task_ids")
            mapped_task_id = (
                mappings.get(stage) if isinstance(mappings, dict) else None
            )
            if mapped_task_id != task_id:
                raise ValueError(
                    "Task is not the persisted task for this stage."
                )

            if getattr(task, "assigned_agent", None) != expected_agent_id:
                raise ValueError(
                    "Task is not assigned to the expected specialist."
                )

            self.stage_contracts.validate(
                spec_capabilities[0],
                stage,
                task.result,
                task,
                workflow_id,
            )

        return self.master.store.complete_business_workflow_stage_from_task(
            workflow_id, stage, task_id, expected_agent_id
        )

    def update_stage(self, workflow_id, stage, new_status):
        return self.master.store.update_business_workflow_stage(
            workflow_id, stage, new_status
        )

    def execute_workflow_stage(self, workflow_id):
        """Execute at most one assigned stage using its exact specialist handler."""
        planned = self.advance_workflow(workflow_id)

        if planned["status"] != "awaiting_execution":
            return {
                "status": planned["status"],
                "workflow": planned,
            }

        task_id = planned.get("task_id")
        agent_id = planned.get("agent_id")

        if not task_id or not agent_id:
            return {
                "status": "invalid_execution_target",
                "workflow": planned,
            }

        handlers = self.master.handler_registry.agent_handlers
        if agent_id not in handlers:
            return {
                "status": "no_handler",
                "workflow": planned,
            }

        worker_id = "workflow-" + hashlib.sha256(
            workflow_id.encode("utf-8")
        ).hexdigest()[:24]

        runner = WorkerRunner(
            store=self.master.store,
            agent_handlers=handlers,
            worker_id=worker_id,
        )

        outcome = runner.run_task(task_id)

        if outcome.task is not None:
            cached = self.master.task_engine._tasks.get(task_id)
            if cached is None:
                self.master.task_engine._tasks[task_id] = outcome.task
            else:
                for item in fields(Task):
                    setattr(
                        cached,
                        item.name,
                        getattr(outcome.task, item.name),
                    )

        if outcome.status == WorkerOutcomeStatus.COMPLETED:
            verified = self.advance_workflow(workflow_id)
            return {
                "status": (
                    "stage_completed"
                    if verified["status"] == "stage_completed"
                    else "completion_verification_failed"
                ),
                "worker_status": outcome.status.value,
                "workflow": verified,
            }

        if outcome.status == WorkerOutcomeStatus.FAILED:
            latest = self.advance_workflow(workflow_id)
            return {
                "status": "worker_failed",
                "worker_status": outcome.status.value,
                "workflow": latest,
                **(
                    {"worker_error": str(outcome.error)}
                    if outcome.error is not None else {}
                ),
            }

        return {
            "status": outcome.status.value,
            "worker_status": outcome.status.value,
            "workflow": self.get_progress(workflow_id),
            **(
                {"worker_error": str(outcome.error)}
                if outcome.error is not None else {}
            ),
        }

    def _build_task_description(self, workflow, spec):
        """Build the persisted task request for the workflow's team."""
        if workflow.get("team_id") != "youtube_content":
            return spec["instructions"]

        if spec.get("required_capabilities") == ["youtube:production"]:
            payload = workflow.get("request_payload")
            if (not isinstance(payload, dict) or type(payload.get("schema_version")) is not int
                    or payload.get("schema_version") != 1 or payload.get("workflow") != "youtube_production"
                    or not isinstance(payload.get("topic"), str) or not payload["topic"].strip()):
                raise YouTubeRequestError("Invalid YouTube production request.")
            return spec["instructions"]

        payload = workflow.get("request_payload")
        if not isinstance(payload, dict):
            raise YouTubeRequestError(
                "YouTube workflow request_payload must be an object."
            )

        request = youtube_parse_request(
            json.dumps(payload, ensure_ascii=False)
        )
        return json.dumps(
            {
                **request,
                "stage_instructions": spec["instructions"],
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    def advance_workflow(self, workflow_id):
        """Reconcile at most one stage without starting or executing workers."""
        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise ValueError("A workflow ID is required.")

        workflow_id = workflow_id.strip()
        workflow = self.master.store.get_business_workflow(workflow_id)

        if workflow is None:
            return {
                "status": "unknown_workflow",
                "workflow_id": workflow_id,
            }

        def result(status, stage=None, task_id=None, agent_id=None, **extra):
            value = {
                "status": status,
                "workflow_id": workflow_id,
            }
            if stage is not None:
                value["stage"] = stage
            if task_id is not None:
                value["task_id"] = task_id
            if agent_id is not None:
                value["agent_id"] = agent_id
            value.update(extra)
            return value

        stages = workflow.get("stages")
        progress = workflow.get("stage_progress")
        mappings = workflow.get("stage_task_ids")
        specs = workflow.get("stage_specs")

        if not isinstance(stages, list) or not stages:
            return result("invalid_workflow")

        if not isinstance(progress, dict) or not isinstance(mappings, dict):
            return result("invalid_workflow")

        # Legacy workflows are deliberately not auto-driven.
        if not isinstance(specs, dict) or not specs:
            return result("missing_stage_specs")

        blueprint = self.master.store.get_team_blueprint(workflow["team_id"])
        if blueprint is None or blueprint.team_id != workflow["team_id"]:
            return result("blueprint_unavailable")

        try:
            normalized_specs = validate_stage_specs(
                blueprint, stages, specs
            )
        except (TypeError, ValueError):
            return result("invalid_stage_specs")

        stage = next(
            (name for name in stages
             if progress.get(name, "pending") != "completed"),
            None,
        )

        if stage is None:
            return result("workflow_completed")

        stage_status = progress.get(stage, "pending")
        if stage_status == "failed":
            return result("stage_failed", stage)

        if stage_status not in ("pending", "running"):
            return result("invalid_stage_status", stage)

        spec = normalized_specs[stage]
        try:
            task_description = self._build_task_description(
                workflow, spec
            )
        except YouTubeRequestError as exc:
            return result(
                "invalid_request_payload", stage, reason=str(exc)
            )
        role = next(
            (item for item in blueprint.roles
             if item.role_id == spec["role_id"]),
            None,
        )
        if role is None:
            return result("specialist_role_missing", stage)

        agent_id = blueprint.agent_id_for(role)

        try:
            agent = self.master.registry.get(agent_id)
        except (KeyError, TypeError):
            return result("specialist_unregistered", stage, agent_id=agent_id)

        required = set(spec["required_capabilities"])
        if (
            agent.team != workflow["team_id"]
            or not agent.enabled
            or not required.issubset(set(agent.capabilities))
        ):
            return result("specialist_unavailable", stage, agent_id=agent_id)

        handlers = self.master.handler_registry.agent_handlers
        if agent_id not in handlers:
            return result("no_handler", stage, agent_id=agent_id)

        task_id = mappings.get(stage)

        if task_id is None:
            if stage_status != "pending":
                return result("mapping_missing", stage, agent_id=agent_id)

            # Stable across repeated calls and process restarts.
            digest = hashlib.sha256(
                f"{workflow_id}\0{stage}".encode("utf-8")
            ).hexdigest()[:48]
            task_id = f"wf-{digest}"

            task = Task(
                task_id=task_id,
                title=spec["title"],
                description=task_description,
                required_capabilities=tuple(
                    spec["required_capabilities"]
                ),
                max_retries=spec["max_retries"],
            )

            try:
                created, _ = (
                    self.master.task_engine.create_and_assign_for_workflow_stage(
                        workflow_id, stage, task, agent_id
                    )
                )
            except (TypeError, ValueError, RuntimeError) as exc:
                latest = self.master.store.get_business_workflow(workflow_id)
                if latest is not None:
                    existing_id = latest.get("stage_task_ids", {}).get(stage)
                    if existing_id == task_id:
                        return result(
                            "awaiting_execution",
                            stage,
                            task_id,
                            agent_id,
                            detail="Task was already created by a concurrent call.",
                        )
                return result(
                    "task_creation_rejected",
                    stage,
                    task_id,
                    agent_id,
                    reason=str(exc),
                )

            return result(
                "awaiting_execution",
                stage,
                created.task_id,
                agent_id,
            )

        if not isinstance(task_id, str) or not task_id.strip():
            return result("invalid_task_mapping", stage)

        try:
            task = self.master.store.get(task_id)
        except KeyError:
            return result("mapped_task_missing", stage, task_id, agent_id)

        if task is None:
            return result("mapped_task_missing", stage, task_id, agent_id)

        if stage_status != "running":
            return result(
                "task_workflow_state_mismatch",
                stage,
                task_id,
                agent_id,
            )

        # Pending tasks from retryable failures have no assigned agent.
        # Their persisted stage specification is validated before reassignment.
        if (
            task.title != spec["title"]
            or task.description != task_description
            or tuple(task.required_capabilities)
            != tuple(spec["required_capabilities"])
            or task.max_retries != spec["max_retries"]
        ):
            return result("mapped_task_mismatch", stage, task_id, agent_id)

        try:
            task_status = TaskStatus(task.status)
        except (TypeError, ValueError):
            return result("invalid_task_status", stage, task_id, agent_id)

        if task_status == TaskStatus.PENDING:
            if task.assigned_agent is not None:
                return result(
                    "assignment_mismatch", stage, task_id, agent_id
                )

            if task.attempts > task.max_retries:
                return result(
                    "task_failed",
                    stage,
                    task_id,
                    agent_id,
                    attempts=task.attempts,
                    max_retries=task.max_retries,
                    retry_automatic=False,
                )

            try:
                self.master.task_engine.assign(task_id, agent_id)
            except (KeyError, TypeError, ValueError, RuntimeError) as exc:
                return result(
                    "retry_assignment_failed",
                    stage,
                    task_id,
                    agent_id,
                    reason=str(exc),
                )

            return result("awaiting_execution", stage, task_id, agent_id)

        if task_status == TaskStatus.COMPLETED:
            if task.assigned_agent != agent_id:
                return result(
                    "completed_by_wrong_specialist",
                    stage,
                    task_id,
                    agent_id,
                )

            if not isinstance(task.result, str) or not task.result.strip():
                return result(
                    "completed_task_missing_result",
                    stage,
                    task_id,
                    agent_id,
                )

            try:
                self.complete_stage_from_task(
                    workflow_id, stage, task_id, agent_id
                )
            except (TypeError, ValueError, RuntimeError) as exc:
                return result(
                    "completion_verification_failed",
                    stage,
                    task_id,
                    agent_id,
                    reason=str(exc),
                )

            return result("stage_completed", stage, task_id, agent_id)

        if task_status == TaskStatus.RUNNING:
            if stage_status != "running":
                return result(
                    "task_workflow_state_mismatch",
                    stage,
                    task_id,
                    agent_id,
                )

            recovered, recovery_status = (
                self.master.task_engine.recover_business_workflow_stage_task(
                    workflow_id, stage, task_id
                )
            )

            if recovery_status == "retry_exhausted":
                return result("stage_failed", stage, task_id, agent_id)

            if recovery_status in ("reassigned", "already_assigned"):
                return result(
                    "awaiting_execution", stage, task_id, agent_id
                )

            if recovery_status == "active_lease":
                return result(
                    "active_lease", stage, task_id, agent_id
                )

            return result(
                "recovery_blocked",
                stage,
                task_id,
                agent_id,
                recovery_status=recovery_status,
            )

        if task_status == TaskStatus.ASSIGNED:
            if (
                stage_status != "running"
                or task.assigned_agent != agent_id
            ):
                return result(
                    "assignment_mismatch", stage, task_id, agent_id
                )
            return result("awaiting_execution", stage, task_id, agent_id)

        if task_status == TaskStatus.FAILED:
            return result(
                "task_failed",
                stage,
                task_id,
                agent_id,
                attempts=task.attempts,
                max_retries=task.max_retries,
                retry_automatic=False,
            )

        return result(
            "task_not_ready",
            stage,
            task_id,
            agent_id,
            task_status=task_status.value,
        )

    def execute_workflow(self, workflow_id):
        """Execute a persisted workflow with a finite retry-based budget."""
        workflow = self.get_progress(workflow_id)

        if workflow is None:
            return {
                "status": "unknown_workflow",
                "workflow_id": workflow_id,
                "completed_stages": [],
                "stage_executions": 0,
            }

        specs = workflow.get("stage_specs")
        if not isinstance(specs, dict) or not specs:
            return {
                "status": "missing_stage_specs",
                "workflow_id": workflow_id,
                "completed_stages": [],
                "stage_executions": 0,
            }

        budget = 0
        for spec in specs.values():
            if not isinstance(spec, dict):
                return {
                    "status": "invalid_stage_specs",
                    "workflow_id": workflow_id,
                    "completed_stages": [],
                    "stage_executions": 0,
                }

            retries = spec.get("max_retries")
            if (
                isinstance(retries, bool)
                or not isinstance(retries, int)
                or retries < 0
            ):
                return {
                    "status": "invalid_stage_specs",
                    "workflow_id": workflow_id,
                    "completed_stages": [],
                    "stage_executions": 0,
                }

            budget += retries + 1

        completed_stages = []
        stage_executions = 0
        last_result = None

        while stage_executions < budget:
            last_result = self.execute_workflow_stage(workflow_id)
            stage_executions += 1
            status = last_result.get("status")

            if status == "stage_completed":
                stage = last_result.get("workflow", {}).get("stage")
                if stage and stage not in completed_stages:
                    completed_stages.append(stage)
                continue

            if status == "workflow_completed":
                return {
                    "status": "workflow_completed",
                    "workflow_id": workflow_id,
                    "completed_stages": completed_stages,
                    "stage_executions": stage_executions,
                    "last_result": last_result,
                    "workflow": self.get_progress(workflow_id),
                }

            if status == "worker_failed":
                latest = last_result.get("workflow", {})
                if latest.get("status") == "awaiting_execution":
                    continue

            return {
                "status": status,
                "workflow_id": workflow_id,
                "completed_stages": completed_stages,
                "stage_executions": stage_executions,
                "last_result": last_result,
                "workflow": self.get_progress(workflow_id),
            }

        latest = self.advance_workflow(workflow_id)
        if latest.get("status") == "workflow_completed":
            return {
                "status": "workflow_completed",
                "workflow_id": workflow_id,
                "completed_stages": completed_stages,
                "stage_executions": stage_executions,
                "last_result": last_result,
                "workflow": self.get_progress(workflow_id),
            }

        return {
            "status": "execution_budget_exhausted",
            "workflow_id": workflow_id,
            "completed_stages": completed_stages,
            "stage_executions": stage_executions,
            "last_result": last_result,
            "workflow": self.get_progress(workflow_id),
        }

