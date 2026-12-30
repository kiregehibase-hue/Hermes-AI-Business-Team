from __future__ import annotations

import logging
from typing import Any, Dict, List

from hermes.agents.base import AgentResult, BaseAgent

logger = logging.getLogger(__name__)


class Pipeline:
    """Linear execution pipeline for Hermes agents."""

    def __init__(self, name: str = "hermes_pipeline", stop_on_failure: bool = True) -> None:
        self.name = name
        self._agents: List[BaseAgent] = []
        self.stop_on_failure = stop_on_failure

    def add_agent(self, agent: BaseAgent) -> None:
        self._agents.append(agent)
        logger.info("Added agent %s (%s) to pipeline %s", agent.name, agent.agent_type, self.name)

    async def run(self, input_data: Dict[str, Any]) -> List[AgentResult]:
        results: List[AgentResult] = []
        current_input = dict(input_data)

        for agent in self._agents:
            logger.info("Pipeline %s running agent %s", self.name, agent.name)
            result = await agent.run(current_input)
            results.append(result)

            if result.success:
                logger.info("Agent %s completed successfully", agent.name)
                current_input.update(result.data)
            else:
                logger.error("Agent %s failed: %s", agent.name, result.error)
                if self.stop_on_failure:
                    break

        return results
