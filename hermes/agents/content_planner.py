from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from hermes.agents.base import AgentResult, BaseAgent

logger = logging.getLogger(__name__)


class ContentPlanner(BaseAgent):
    """
    Downstream agent that converts a Niche Research report into a content plan.

    Consumes the research report produced by NicheResearchSpecialist and emits
    a prioritized list of video concepts with titles, angles, and target niches.
    """

    agent_type = "planning"

    def __init__(
        self,
        name: str = "ContentPlanner",
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(name, config)
        self.max_videos_per_niche: int = self.config.get("max_videos_per_niche", 3)

    async def run(self, input_data: Dict[str, Any]) -> AgentResult:
        try:
            self.validate_required_keys(input_data, ["niches"])
            niches = input_data["niches"]
            if not isinstance(niches, list) or not niches:
                return AgentResult(
                    success=False,
                    error="niches must be a non-empty list",
                    agent_name=self.name,
                )

            plan = self._build_plan(niches)
            return AgentResult(
                success=True,
                data={
                    "content_plan": plan,
                    "total_video_concepts": sum(len(p["video_concepts"]) for p in plan),
                    "summary": (
                        f"Generated content plan for {len(plan)} niche(s) "
                        f"with {sum(len(p['video_concepts']) for p in plan)} video concepts."
                    ),
                },
                agent_name=self.name,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Content planning failed")
            return AgentResult(
                success=False,
                error=str(exc),
                agent_name=self.name,
            )

    def _build_plan(self, niches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        plan: List[Dict[str, Any]] = []
        for niche in niches:
            niche_title = niche.get("title", "Untitled Niche")
            angles = niche.get("recommended_content_angles", []) or []
            score = niche.get("overall_score", 0.0)
            viability = niche.get("viability", "pending")

            video_concepts: List[Dict[str, Any]] = []
            for i, angle in enumerate(angles[: self.max_videos_per_niche]):
                video_concepts.append(
                    {
                        "concept_id": f"{niche.get('niche_id', 'unk')}-{i+1}",
                        "niche_title": niche_title,
                        "video_title": angle,
                        "angle": angle,
                        "niche_score": score,
                        "niche_viability": viability,
                        "priority": i + 1,
                    }
                )

            if not video_concepts:
                video_concepts.append(
                    {
                        "concept_id": f"{niche.get('niche_id', 'unk')}-1",
                        "niche_title": niche_title,
                        "video_title": f"Introduction to {niche_title}",
                        "angle": f"Introduction to {niche_title}",
                        "niche_score": score,
                        "niche_viability": viability,
                        "priority": 1,
                    }
                )

            plan.append(
                {
                    "niche_id": niche.get("niche_id"),
                    "niche_title": niche_title,
                    "overall_score": score,
                    "viability": viability,
                    "video_concepts": video_concepts,
                }
            )

        plan.sort(key=lambda p: p["overall_score"], reverse=True)
        return plan
