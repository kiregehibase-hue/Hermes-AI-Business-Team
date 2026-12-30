from __future__ import annotations

import pytest

from hermes.agents.base import AgentResult
from hermes.agents.content_planner import ContentPlanner


@pytest.mark.asyncio
async def test_planner_instantiation():
    planner = ContentPlanner()
    assert planner.name == "ContentPlanner"
    assert planner.max_videos_per_niche == 3


@pytest.mark.asyncio
async def test_planner_builds_plan_from_niches():
    planner = ContentPlanner()
    niches = [
        {
            "niche_id": "abc123",
            "title": "personal finance for beginners",
            "overall_score": 0.85,
            "viability": "viable",
            "recommended_content_angles": [
                "How to start with personal finance for beginners",
                "personal finance for beginners: complete guide for 2024",
            ],
        },
        {
            "niche_id": "def456",
            "title": "yoga mats tutorial",
            "overall_score": 0.45,
            "viability": "not_viable",
            "recommended_content_angles": [],
        },
    ]

    result = await planner.run({"niches": niches})

    assert isinstance(result, AgentResult)
    assert result.success is True
    assert result.data["total_video_concepts"] == 2
    plan = result.data["content_plan"]
    assert len(plan) == 2
    assert plan[0]["niche_title"] == "personal finance for beginners"
    assert len(plan[0]["video_concepts"]) == 2
    assert plan[0]["video_concepts"][0]["priority"] == 1


@pytest.mark.asyncio
async def test_planner_rejects_empty_niches():
    planner = ContentPlanner()
    result = await planner.run({"niches": []})
    assert result.success is False
    assert result.error is not None

    result2 = await planner.run({})
    assert result2.success is False
    assert result2.error is not None
