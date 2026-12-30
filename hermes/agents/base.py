from __future__ import annotations

import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


logger = logging.getLogger(__name__)


@dataclass
class AgentResult:
    success: bool
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    agent_name: str = ""
    execution_id: str = field(default_factory=lambda: str(uuid.uuid4()))


class BaseAgent(ABC):
    """Abstract base class for all Hermes autonomous agents."""

    agent_type: str = "base"

    def __init__(self, name: str, config: Optional[Dict[str, Any]] = None) -> None:
        self.name = name
        self.config = config or {}
        self.logger = logging.getLogger(f"{__name__}.{name}")
        self.metadata: Dict[str, Any] = {}

    @abstractmethod
    async def run(self, input_data: Dict[str, Any]) -> AgentResult:
        """Execute the agent's primary task."""

    def validate_required_keys(
        self, input_data: Dict[str, Any], required_keys: List[str]
    ) -> None:
        missing = [key for key in required_keys if key not in input_data]
        if missing:
            raise ValueError(
                f"Agent '{self.name}' missing required input keys: {missing}"
            )

    def validate_key_types(
        self, input_data: Dict[str, Any], type_map: Dict[str, type]
    ) -> None:
        for key, expected_type in type_map.items():
            if key in input_data and not isinstance(input_data[key], expected_type):
                raise TypeError(
                    f"Agent '{self.name}' expected key '{key}' to be {expected_type.__name__}, "
                    f"got {type(input_data[key]).__name__}"
                )
