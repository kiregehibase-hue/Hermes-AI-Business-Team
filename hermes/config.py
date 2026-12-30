from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger(__name__)


def load_research_config(path: str) -> Dict[str, Any]:
    """Load research configuration from a JSON file.

    Expected JSON structure:
    {
        "weights": {"demand": 0.35, "competition": 0.25, "monetization": 0.25, "trend_velocity": 0.15},
        "viability_threshold": 0.6,
        "max_ideas": 10,
        "max_per_category": 3,
        "categories": {
            "gaming": ["minecraft", "roblox", "fortnite"],
            "cooking": ["recipe", "baking", "meal prep"]
        }
    }

    The ``categories`` map allows users to define arbitrary niche categories
    beyond the built-in defaults. Each category name maps to a list of keywords
    used to classify discovered niches.
    """
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    with config_path.open("r", encoding="utf-8") as f:
        config = json.load(f)

    logger.info("Loaded research config from %s", path)
    return config
