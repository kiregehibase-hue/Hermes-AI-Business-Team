"""Bounded Crossref metadata discovery using an injected HTTPS transport."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from urllib.parse import quote

from integrations.youtube_research_sources import (
    SourceIntegrationError,
    _request,
    validate_https_url,
)

CROSSREF_URL = "https://api.crossref.org/works"
DOI_BASE_URL = "https://doi.org/"


def make_crossref_discover_sources(
    request_fn: Callable,
    *,
    max_results: int = 5,
) -> Callable:
    """Build a bounded Crossref scholarly-metadata discovery function."""
    if not callable(request_fn):
        raise SourceIntegrationError("An HTTP transport is required.")

    if isinstance(max_results, bool) or not isinstance(max_results, int):
        raise SourceIntegrationError("max_results must be an integer.")

    limit = max(1, min(max_results, 5))

    def discover(topic: str, max_results: int = limit) -> list[dict]:
        if not isinstance(topic, str) or not topic.strip():
            return []

        if isinstance(max_results, bool) or not isinstance(max_results, int):
            raise SourceIntegrationError("max_results must be an integer.")

        count = max(1, min(max_results, limit, 5))
        response = _request(
            request_fn,
            CROSSREF_URL,
            params={
                "query.bibliographic": topic.strip(),
                "rows": count,
            },
        )

        if response is None:
            raise SourceIntegrationError(
                "Crossref discovery failed: request_failed_or_http_error."
            )

        payload = getattr(response, "text", "")
        if not isinstance(payload, str) or not payload.strip():
            raise SourceIntegrationError(
                "Crossref discovery failed: empty_response."
            )

        try:
            import json
            data = json.loads(payload)
        except (TypeError, ValueError) as exc:
            raise SourceIntegrationError(
                "Crossref discovery failed: invalid_json."
            ) from exc

        if not isinstance(data, dict):
            raise SourceIntegrationError("Crossref returned an invalid response.")

        message = data.get("message")
        items = message.get("items") if isinstance(message, dict) else None

        if not isinstance(items, list):
            raise SourceIntegrationError("Crossref response has no items list.")

        results = []
        seen = set()

        for item in items:
            if not isinstance(item, dict):
                continue

            doi = item.get("DOI")
            titles = item.get("title")

            if not isinstance(doi, str) or not doi.strip():
                continue
            if not isinstance(titles, list) or not titles:
                continue

            title = titles[0]
            if not isinstance(title, str) or not title.strip():
                continue

            doi = doi.strip()
            if doi.lower() in seen:
                continue

            try:
                url = validate_https_url(
                    DOI_BASE_URL + quote(doi, safe="/.-_();:")
                )
            except SourceIntegrationError:
                continue

            published_date = None
            for date_field in ("published-print", "published-online", "published"):
                date_info = item.get(date_field)
                date_parts = (
                    date_info.get("date-parts")
                    if isinstance(date_info, dict)
                    else None
                )
                if not isinstance(date_parts, list) or not date_parts:
                    continue

                parts = date_parts[0]
                if not isinstance(parts, list) or not parts:
                    continue

                try:
                    year = int(parts[0])
                    month = int(parts[1]) if len(parts) > 1 else 1
                    day = int(parts[2]) if len(parts) > 2 else 1
                    published_date = date(year, month, day).isoformat()
                    break
                except (TypeError, ValueError, OverflowError):
                    continue

            results.append({
                "title": title.strip()[:300],
                "url": url,
                "domain": "doi.org",
                "snippet": "",
                "published_date": published_date,
                "evidence_status": "unverified",
                "search_provider": "crossref",
                "doi": doi,
            })
            seen.add(doi.lower())

            if len(results) >= count:
                break

        if not results:
            raise SourceIntegrationError(
                "Crossref discovery failed: no_usable_results."
            )

        return results

    return discover
