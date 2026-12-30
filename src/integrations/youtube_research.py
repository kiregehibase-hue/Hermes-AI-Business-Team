"""Isolated, dependency-injected YouTube research adapter."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any


class ResearchAdapterError(ValueError):
    """Raised when research dependencies or results are invalid."""


class YouTubeResearchAdapter:
    """Coordinate bounded research without owning network or storage access."""

    VALID_FETCH_STATUSES = frozenset({
        "not_attempted",
        "content_extracted",
        "insufficient_content",
        "invalid_url",
        "request_failed",
        "extraction_error",
    })

    def __init__(
        self,
        discover_sources: Callable[..., list[dict[str, Any]]],
        extract_source: Callable[..., dict[str, Any]],
        *,
        max_sources: int = 5,
        max_extractions: int = 3,
    ) -> None:
        if not callable(discover_sources) or not callable(extract_source):
            raise ResearchAdapterError(
                "Explicit discovery and extraction functions are required."
            )

        if (
            isinstance(max_sources, bool)
            or not isinstance(max_sources, int)
            or not 1 <= max_sources <= 5
        ):
            raise ResearchAdapterError("max_sources must be from 1 to 5.")

        if (
            isinstance(max_extractions, bool)
            or not isinstance(max_extractions, int)
            or not 1 <= max_extractions <= 3
        ):
            raise ResearchAdapterError(
                "max_extractions must be from 1 to 3."
            )

        self._discover_sources = discover_sources
        self._extract_source = extract_source
        self._max_sources = max_sources
        self._max_extractions = max_extractions

    @classmethod
    def _validate_extraction(
        cls, result: Mapping[str, Any]
    ) -> dict[str, Any]:
        item = dict(result)

        status = item.get("fetch_status")
        if status not in cls.VALID_FETCH_STATUSES:
            raise ResearchAdapterError(
                "Extraction result has an unsupported fetch_status."
            )

        extracted_text = item.get("extracted_text", "")
        if not isinstance(extracted_text, str):
            raise ResearchAdapterError(
                "extracted_text must be a string."
            )

        content_length = item.get("content_length")
        if (
            isinstance(content_length, bool)
            or not isinstance(content_length, int)
            or content_length < 0
        ):
            raise ResearchAdapterError(
                "content_length must be a non-negative integer."
            )

        if content_length != len(extracted_text):
            raise ResearchAdapterError(
                "content_length does not match extracted_text."
            )

        if status == "content_extracted":
            if content_length < 200:
                raise ResearchAdapterError(
                    "content_extracted requires at least 200 characters."
                )
            item["evidence_status"] = "extracted_unverified"
        else:
            if status == "insufficient_content":
                if content_length >= 200:
                    raise ResearchAdapterError(
                        "insufficient_content must contain fewer than "
                        "200 characters."
                    )
            elif status in {
                "not_attempted",
                "invalid_url",
                "request_failed",
            } and extracted_text:
                raise ResearchAdapterError(
                    "This extraction status must contain no extracted text."
                )

            item["evidence_status"] = "not_usable"

        return item

    def research(self, topic: str) -> dict[str, Any]:
        """Discover sources and extract a bounded number of results."""
        if not isinstance(topic, str) or not topic.strip():
            raise ResearchAdapterError(
                "topic must be a non-empty string."
            )

        normalized_topic = topic.strip()
        discovered = self._discover_sources(
            normalized_topic,
            max_results=self._max_sources,
        )

        if not isinstance(discovered, list):
            raise ResearchAdapterError(
                "Discovery function must return a list."
            )
        if not discovered:
            raise ResearchAdapterError(
                "Research incomplete: source discovery returned zero sources."
            )

        sources = []
        for source in discovered[:self._max_sources]:
            if not isinstance(source, Mapping):
                raise ResearchAdapterError(
                    "Every discovered source must be a mapping."
                )
            sources.append(dict(source))

        extracted = []
        for source in sources[:self._max_extractions]:
            result = self._extract_source(source)

            if not isinstance(result, Mapping):
                raise ResearchAdapterError(
                    "Extraction function must return a mapping."
                )

            extracted.append(self._validate_extraction(result))

        usable_count = sum(
            item["fetch_status"] == "content_extracted"
            for item in extracted
        )
        if usable_count == 0:
            raise ResearchAdapterError(
                "Research incomplete: "
                f"{len(sources)} sources discovered, "
                f"{len(extracted)} extraction attempts, "
                "zero usable extractions (minimum 200 characters required)."
            )

        return {
            "topic": normalized_topic,
            "status": "research_collected",
            "discovered_count": len(sources),
            "extraction_attempt_count": len(extracted),
            "extracted_count": usable_count,
            "sources": sources,
            "extracted_sources": extracted,
            "verification_status": "not_performed",
        }
