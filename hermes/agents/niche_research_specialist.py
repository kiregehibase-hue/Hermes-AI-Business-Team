from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional


@dataclass
class RecommendedExperimentsResult:
    """Outcome of a recommended experiments and validation operation."""

    topic: str
    recommended_experiments: List[str] = field(default_factory=list)
    validation_steps: List[str] = field(default_factory=list)
    verified_external_evidence: List[str] = field(default_factory=list)
    ai_generated_hypotheses: List[str] = field(default_factory=list)
    estimates: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    recommended_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    retrieved_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    data_source: Optional[str] = None
    source_url: Optional[str] = None
    published_at: Optional[str] = None
