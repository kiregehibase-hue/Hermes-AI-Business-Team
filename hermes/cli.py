from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any, Dict, List, Optional

from hermes.agents.content_planner import ContentPlanner
from hermes.agents.niche_research_specialist import NicheResearchSpecialist
from hermes.config import load_research_config
from hermes.pipeline import Pipeline


async def run_research(
    seed_keywords: List[str],
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    specialist = NicheResearchSpecialist(config=config)
    planner = ContentPlanner(config=config)

    pipeline = Pipeline(name="hermes_youtube_pipeline", stop_on_failure=True)
    pipeline.add_agent(specialist)
    pipeline.add_agent(planner)

    results = await pipeline.run({"seed_keywords": seed_keywords})

    output: Dict[str, Any] = {
        "pipeline_results": [],
        "final_state": {},
    }

    for result in results:
        output["pipeline_results"].append(
            {
                "agent": result.agent_name,
                "success": result.success,
                "error": result.error,
                "data": result.data,
            }
        )
        if result.success:
            output["final_state"].update(result.data)

    return output


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Hermes YouTube Autonomous Content Creation Team"
    )
    parser.add_argument(
        "seed_keywords",
        nargs="*",
        help="Seed keywords for niche research",
    )
    parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to JSON research configuration file (custom categories, weights, thresholds, etc.)",
    )

    args = parser.parse_args(argv)

    if not args.seed_keywords:
        parser.print_help()
        return 1

    config: Optional[Dict[str, Any]] = None
    if args.config:
        config = load_research_config(args.config)

    result = asyncio.run(run_research(args.seed_keywords, config=config))
    print(json.dumps(result, indent=2, default=str))
    return 0 if all(r["success"] for r in result["pipeline_results"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
