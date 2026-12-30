"""Secure runtime wiring for bounded YouTube research."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from integrations.secure_http_transport import SecureHTTPTransport
from integrations.youtube_research import YouTubeResearchAdapter
from integrations.youtube_research_wikipedia import make_wikipedia_research
from integrations.youtube_research_crossref import (
    make_crossref_discover_sources,
)
from integrations.youtube_research_sources import (
    make_discover_sources,
    make_extract_source,
)


def build_youtube_research_adapter(
    *,
    request_transport: Callable[..., Any] | None = None,
    max_sources: int = 5,
    max_extractions: int = 3,
    discovery_provider: str = "crossref",
    search_query: str | None = None,
) -> YouTubeResearchAdapter:
    """Build an adapter with one shared secure transport.

    Crossref is the default metadata discovery provider.
    DuckDuckGo HTML remains available as an explicit fallback.
    """
    transport = (
        SecureHTTPTransport()
        if request_transport is None
        else request_transport
    )

    if not callable(transport):
        raise ValueError("request_transport must be callable.")

    if discovery_provider == "wikipedia":
        discover_sources, extract_source = make_wikipedia_research(transport, search_query=search_query)
    elif discovery_provider == "crossref":
        discover_sources = make_crossref_discover_sources(transport)
    elif discovery_provider == "duckduckgo_html":
        discover_sources = make_discover_sources(transport)
    else:
        raise ValueError("Unsupported YouTube research discovery provider.")

    if discovery_provider != "wikipedia":
        extract_source = make_extract_source(transport)

    return YouTubeResearchAdapter(
        discover_sources,
        extract_source,
        max_sources=max_sources,
        max_extractions=max_extractions,
    )
