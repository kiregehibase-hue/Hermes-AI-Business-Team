"""NVIDIA NIM adapter for objective-driven business plan generation."""

import json
import os
from collections.abc import Mapping

from integrations.model_client import ModelClient, ModelClientError


class NVIDIAPlanGeneratorError(RuntimeError):
    """Raised when NVIDIA plan generation cannot complete safely."""


class NVIDIAPlanGenerator:
    BASE_URL = "https://integrate.api.nvidia.com/v1"
    DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

    def __init__(
        self,
        api_key=None,
        model=DEFAULT_MODEL,
        client=None,
        timeout=90.0,
    ):
        key = api_key or os.getenv("NVIDIA_API_KEY")
        if not key:
            raise NVIDIAPlanGeneratorError(
                "NVIDIA_API_KEY is not available in the environment."
            )
        if not isinstance(model, str) or not model.strip():
            raise NVIDIAPlanGeneratorError("A valid model name is required.")

        self.model = model.strip()

        try:
            self._model_client = ModelClient(
                api_key=key,
                base_url=self.BASE_URL,
                model=self.model,
                client=client,
                timeout=timeout,
            )
        except ModelClientError as exc:
            raise NVIDIAPlanGeneratorError(
                "NVIDIA model client configuration is invalid."
            ) from exc

        # Preserve access for existing integrations and tests.
        self.client = self._model_client.client

    @staticmethod
    def _prompt(objective, constraints):
        schema = {
            "workflow_id": "lowercase-hyphenated-id",
            "objective": objective,
            "team": {
                "team_id": "lowercase-hyphenated-id",
                "display_name": "Team name",
                "industry": "Industry",
                "mission": "Mission",
                "description": "Description",
                "roles": [{
                    "role_id": "lowercase_role_id",
                    "name": "Role name",
                    "responsibilities": ["Responsibility"],
                    "capabilities": ["capability_id"],
                    "skill_ids": [],
                    "max_concurrency": 1,
                }],
                "workflows": ["workflow_name"],
                "revenue_streams": ["revenue stream"],
                "kpis": ["measurable KPI"],
            },
            "stages": ["stage_name"],
            "stage_specs": {
                "stage_name": {
                    "role_id": "role_id_from_team",
                    "title": "Stage title",
                    "instructions": "Specific instructions",
                    "required_capabilities": ["capability_id"],
                    "max_retries": 2,
                }
            },
        }
        return (
            "Create a practical business team and executable workflow for "
            "the objective below. Optimize for legitimate revenue and profit. "
            "Respect the supplied constraints. Include realistic roles, "
            "measurable KPIs, revenue streams, and a complete stage "
            "assignment. Every stage role_id must exist in team.roles. "
            "Every required capability must belong to that role. "
            "Return only one valid JSON object matching this structure; "
            "do not include markdown or commentary.\n\n"
            f"OBJECTIVE:\n{objective}\n\n"
            f"CONSTRAINTS:\n{json.dumps(dict(constraints), ensure_ascii=False)}"
            f"\n\nREQUIRED JSON STRUCTURE:\n"
            f"{json.dumps(schema, ensure_ascii=False)}"
        )

    def __call__(self, objective, constraints, attempt):
        if not isinstance(objective, str) or not objective.strip():
            raise NVIDIAPlanGeneratorError("Objective must be non-empty.")
        if not isinstance(constraints, Mapping):
            raise NVIDIAPlanGeneratorError("Constraints must be an object.")
        if attempt not in (1, 2):
            raise NVIDIAPlanGeneratorError("Invalid bounded attempt number.")

        messages = [
            {
                "role": "system",
                "content": (
                    "You are a rigorous business architect. "
                    "Return valid JSON only."
                ),
            },
            {
                "role": "user",
                "content": self._prompt(objective, constraints),
            },
        ]

        try:
            result = self._model_client.generate_json(
                messages,
                temperature=0.2,
                max_tokens=12000,
            )
        except ModelClientError as exc:
            if "empty response" in str(exc):
                raise NVIDIAPlanGeneratorError(
                    "NVIDIA returned an empty plan."
                ) from exc

            cause = exc.__cause__
            if cause is not None and not isinstance(
                cause, (ValueError, TypeError, IndexError, AttributeError)
            ):
                raise NVIDIAPlanGeneratorError(
                    f"NVIDIA plan generation failed: {type(cause).__name__}"
                ) from exc

            raise NVIDIAPlanGeneratorError(
                "NVIDIA returned an unreadable plan response."
            ) from exc

        if not isinstance(result, dict):
            raise NVIDIAPlanGeneratorError(
                "NVIDIA response was not a JSON object."
            )

        return result
