"""Reusable validation registry for workflow-stage deliverables."""

from dataclasses import dataclass
from typing import Any, Callable


class StageContractError(ValueError):
    """Raised when a stage deliverable violates its registered contract."""


StageValidator = Callable[[str, Any, str], dict]


@dataclass(frozen=True)
class StageContract:
    capability: str
    stage: str
    validator: StageValidator


class StageContractRegistry:
    """Resolve deliverable validators by exact capability and stage."""

    def __init__(self):
        self._contracts: dict[tuple[str, str], StageContract] = {}

    def register(self, capability: str, stage: str, validator):
        if not isinstance(capability, str) or not capability.strip():
            raise ValueError("capability must be a non-empty string")

        if not isinstance(stage, str) or not stage.strip():
            raise ValueError("stage must be a non-empty string")

        if not callable(validator):
            raise TypeError("validator must be callable")

        key = (capability.strip(), stage.strip())

        if key in self._contracts:
            raise ValueError(f"Stage contract already registered: {key}")

        self._contracts[key] = StageContract(
            capability=key[0],
            stage=key[1],
            validator=validator,
        )

    def get(self, capability: str, stage: str):
        """Return an exact contract, or None when none is registered."""
        return self._contracts.get((capability, stage))

    def has_contract(self, capability: str, stage: str) -> bool:
        return self.get(capability, stage) is not None

    def validate(
        self,
        capability: str,
        stage: str,
        result: str,
        task: Any,
        workflow_id: str,
    ) -> dict:
        contract = self.get(capability, stage)

        if contract is None:
            raise StageContractError(
                f"No contract registered for {capability}:{stage}"
            )

        validated = contract.validator(result, task, workflow_id)

        if not isinstance(validated, dict):
            raise StageContractError(
                "Stage validator must return a dictionary"
            )

        return validated
