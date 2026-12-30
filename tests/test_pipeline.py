from __future__ import annotations

import pytest

from hermes.agents.base import AgentResult, BaseAgent
from hermes.pipeline import Pipeline


class PassingAgent(BaseAgent):
    async def run(self, input_data):
        return AgentResult(success=True, data={"passed_by": self.name}, agent_name=self.name)


class FailingAgent(BaseAgent):
    async def run(self, input_data):
        return AgentResult(success=False, error="boom", agent_name=self.name)


@pytest.mark.asyncio
async def test_pipeline_runs_agents_sequentially():
    pipeline = Pipeline()
    pipeline.add_agent(PassingAgent(name="agent_a"))
    pipeline.add_agent(PassingAgent(name="agent_b"))

    results = await pipeline.run({"seed": 1})

    assert len(results) == 2
    assert all(r.success for r in results)
    assert results[1].data["passed_by"] == "agent_b"


@pytest.mark.asyncio
async def test_pipeline_stops_on_failure():
    pipeline = Pipeline(stop_on_failure=True)
    pipeline.add_agent(FailingAgent(name="fails"))
    pipeline.add_agent(PassingAgent(name="never_runs"))

    results = await pipeline.run({})

    assert len(results) == 1
    assert not results[0].success


@pytest.mark.asyncio
async def test_pipeline_continues_on_failure_when_configured():
    pipeline = Pipeline(stop_on_failure=False)
    pipeline.add_agent(FailingAgent(name="fails"))
    pipeline.add_agent(PassingAgent(name="still_runs"))

    results = await pipeline.run({})

    assert len(results) == 2
    assert not results[0].success
    assert results[1].success
