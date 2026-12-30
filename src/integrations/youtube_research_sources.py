"""Controlled HTML-only source discovery and extraction.

No network or storage access is performed by this module itself.
The injected transport must enforce public-IP checks on every connection.
"""

from __future__ import annotations

from collections.abc import Callable
from html.parser import HTMLParser
from ipaddress import ip_address
from urllib.parse import parse_qs, urljoin, urlparse


SEARCH_URL = "https://html.duckduckgo.com/html/"
REQUEST_TIMEOUT = 10
MAX_REDIRECTS = 3
MAX_RESPONSE_BYTES = 2_000_000
MAX_EXTRACTED_CHARS = 8000


class SourceIntegrationError(ValueError):
    """Raised when a source or transport response is invalid."""


def validate_https_url(url: str) -> str:
    """Accept HTTPS URLs with standard port and no embedded credentials."""
    if not isinstance(url, str) or not url.strip():
        raise SourceIntegrationError("URL must be a non-empty string.")

    parsed = urlparse(url.strip())
    host = parsed.hostname

    if (
        parsed.scheme.lower() != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise SourceIntegrationError("Only valid HTTPS URLs are accepted.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise SourceIntegrationError("Invalid URL port.") from exc

    if port not in (None, 443):
        raise SourceIntegrationError("Only HTTPS port 443 is accepted.")

    host = host.rstrip(".").lower()

    if host in {"localhost", "localhost.localdomain"}:
        raise SourceIntegrationError("Local destinations are not accepted.")

    if host.endswith((".local", ".internal", ".localhost", ".test")):
        raise SourceIntegrationError("Private hostnames are not accepted.")

    try:
        address = ip_address(host)
    except ValueError:
        address = None

    if address is not None and not address.is_global:
        raise SourceIntegrationError("Non-public IP destinations are rejected.")

    return url.strip()


def _request(
    request_fn: Callable,
    url: str,
    *,
    params: dict | None = None,
):
    """Make one bounded request and validate each manually followed redirect."""
    current = validate_https_url(url)

    for redirect_count in range(MAX_REDIRECTS + 1):
        kwargs = {
            "timeout": REQUEST_TIMEOUT,
            "allow_redirects": False,
        }
        if params is not None:
            kwargs["params"] = params

        response = request_fn(current, **kwargs)

        if response is None:
            return None

        status = getattr(response, "status_code", None)

        if status in {301, 302, 303, 307, 308}:
            if redirect_count == MAX_REDIRECTS:
                raise SourceIntegrationError("Redirect limit exceeded.")

            location = getattr(response, "headers", {}).get("Location")
            if not location:
                raise SourceIntegrationError("Redirect has no Location.")

            current = validate_https_url(urljoin(current, location))
            params = None
            continue

        if not isinstance(status, int) or status < 200 or status >= 300:
            return None

        # Reject a transport that silently followed redirects.
        final_url = getattr(response, "url", None)
        if final_url:
            validate_https_url(final_url)
            if urlparse(final_url).netloc.lower() != urlparse(current).netloc.lower():
                raise SourceIntegrationError(
                    "Transport changed destination without explicit redirect handling."
                )

        content = getattr(response, "content", b"")
        if isinstance(content, bytes) and len(content) > MAX_RESPONSE_BYTES:
            raise SourceIntegrationError("Response exceeds the size limit.")

        return response

    raise SourceIntegrationError("Request could not be completed.")


class _SearchParser(HTMLParser):
    """Collect DuckDuckGo result links without third-party HTML libraries."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._active = False
        self._href = ""
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return

        attributes = dict(attrs)
        classes = attributes.get("class", "").split()

        if "result__a" in classes:
            self._active = True
            self._href = attributes.get("href", "")
            self._text = []

    def handle_data(self, data):
        if self._active:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._active:
            self.links.append((self._href, " ".join(self._text).strip()))
            self._active = False


class _ArticleParser(HTMLParser):
    """Extract readable paragraph and heading text from HTML."""

    CONTENT_TAGS = {"p", "li", "blockquote", "h1", "h2", "h3"}
    SKIP_TAGS = {
        "script", "style", "noscript", "svg", "nav",
        "footer", "aside", "form", "header",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip_depth = 0
        self._capture_tag = None
        self._capture = []
        self._title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)

        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
            return

        if self._skip_depth:
            return

        if tag == "title":
            self._in_title = True

        if tag in self.CONTENT_TAGS:
            self._capture_tag = tag
            self._capture = []

        if tag == "meta":
            key = attributes.get("property") or attributes.get("name")
            if key in {
                "article:published_time", "date",
                "pubdate", "datePublished",
            }:
                self.published_date = attributes.get("content", "")

    def handle_data(self, data):
        if self._skip_depth:
            return

        if self._in_title:
            self._title += data

        if self._capture_tag:
            self._capture.append(data)

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return

        if tag == "title":
            self._in_title = False

        if tag == self._capture_tag:
            value = " ".join(" ".join(self._capture).split())
            if len(value) >= 40:
                self.parts.append(value)
            self._capture_tag = None
            self._capture = []


def make_discover_sources(
    request_fn: Callable,
    *,
    max_results: int = 5,
) -> Callable:
    """Build an injected HTML-search discovery function."""
    if not callable(request_fn):
        raise SourceIntegrationError("An HTTP transport is required.")

    if isinstance(max_results, bool) or not isinstance(max_results, int):
        raise SourceIntegrationError("max_results must be an integer.")

    limit = max(1, min(max_results, 5))

    def discover(topic: str, max_results: int = limit) -> list[dict]:
        if not isinstance(topic, str) or not topic.strip():
            return []

        count = max(1, min(max_results, limit, 5))
        response = _request(
            request_fn,
            SEARCH_URL,
            params={
                "q": f"{topic.strip()} facts research latest",
                "kl": "us-en",
            },
        )

        if response is None:
            raise SourceIntegrationError(
                "Discovery failed: request_failed_or_http_error."
            )

        html = getattr(response, "text", "")
        if not isinstance(html, str) or len(html) > MAX_RESPONSE_BYTES:
            raise SourceIntegrationError(
                "Discovery failed: invalid_response."
            )

        if not html.strip():
            raise SourceIntegrationError(
                "Discovery failed: empty_response."
            )

        parser = _SearchParser()
        parser.feed(html)
        if not parser.links:
            raise SourceIntegrationError(
                "Discovery failed: parser_no_results."
            )

        results = []
        seen = set()
        domain_counts = {}

        for raw_url, title in parser.links:
            if not raw_url or not title:
                continue

            # Resolve DuckDuckGo redirect links without following them.
            parsed_raw = urlparse(raw_url)
            query = parse_qs(parsed_raw.query)
            candidate = query.get("uddg", [raw_url])[0]
            candidate = urljoin(SEARCH_URL, candidate)

            try:
                candidate = validate_https_url(candidate)
            except SourceIntegrationError:
                continue

            parsed = urlparse(candidate)
            domain = (parsed.hostname or "").lower()

            if candidate in seen or domain_counts.get(domain, 0) >= 2:
                continue

            results.append({
                "title": title[:300],
                "url": candidate,
                "domain": domain,
                "snippet": "",
                "published_date": None,
                "evidence_status": "unverified",
                "search_provider": "duckduckgo_html",
            })
            seen.add(candidate)
            domain_counts[domain] = domain_counts.get(domain, 0) + 1

            if len(results) >= count:
                break

        if not results:
            raise SourceIntegrationError(
                "Discovery failed: no_usable_results."
            )

        return results

    return discover


def make_extract_source(
    request_fn: Callable,
    *,
    max_chars: int = MAX_EXTRACTED_CHARS,
) -> Callable:
    """Build an injected, bounded HTML extraction function."""
    if not callable(request_fn):
        raise SourceIntegrationError("An HTTP transport is required.")

    if isinstance(max_chars, bool) or not isinstance(max_chars, int):
        raise SourceIntegrationError("max_chars must be an integer.")

    limit = max(200, min(max_chars, MAX_EXTRACTED_CHARS))

    def extract(source: dict) -> dict:
        url = source.get("url", "") if isinstance(source, dict) else ""
        result = {
            "source_url": url,
            "page_title": "",
            "published_date": None,
            "extracted_text": "",
            "content_length": 0,
            "fetch_status": "not_attempted",
            "evidence_status": "not_usable",
        }

        try:
            url = validate_https_url(url)
            result["source_url"] = url
        except SourceIntegrationError:
            result["fetch_status"] = "invalid_url"
            return result

        try:
            response = _request(request_fn, url)
            if response is None:
                result["fetch_status"] = "request_failed"
                return result

            content = getattr(response, "content", b"")
            if isinstance(content, bytes) and content.startswith(b"%PDF-"):
                result["fetch_status"] = "extraction_error"
                result["error_reason"] = "pdf_unsupported"
                return result

            content_type = getattr(response, "headers", {}).get(
                "Content-Type", ""
            ).lower()

            if "application/pdf" in content_type:
                result["fetch_status"] = "extraction_error"
                result["error_reason"] = "pdf_unsupported"
                return result

            html = getattr(response, "text", "")
            if not isinstance(html, str) or len(html) > MAX_RESPONSE_BYTES:
                result["fetch_status"] = "extraction_error"
                return result

            parser = _ArticleParser()
            parser.published_date = None
            parser.feed(html)

            extracted_text = "\n\n".join(dict.fromkeys(parser.parts))
            extracted_text = extracted_text[:limit]

            result["page_title"] = parser._title.strip()[:300]
            result["published_date"] = parser.published_date
            result["extracted_text"] = extracted_text
            result["content_length"] = len(extracted_text)
            result["fetch_status"] = (
                "content_extracted"
                if len(extracted_text) >= 200
                else "insufficient_content"
            )
            result["evidence_status"] = (
                "extracted_unverified"
                if result["fetch_status"] == "content_extracted"
                else "not_usable"
            )
            return result

        except Exception:
            result["fetch_status"] = "extraction_error"
            return result

    return extract
