import json
import unittest

from integrations.youtube_research_runtime import (
    build_youtube_research_adapter,
)


class FakeResponse:
    def __init__(self, url, text, content_type):
        self.status_code = 200
        self.url = url
        self.text = text
        self.content = text.encode("utf-8")
        self.headers = {"content-type": content_type}


class FakeTransport:
    def __init__(self):
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))

        if "api.crossref.org/works" in url:
            payload = {
                "message": {
                    "items": [{
                        "DOI": "10.1234/example",
                        "title": ["Research article"],
                    }]
                }
            }
            return FakeResponse(
                url, json.dumps(payload), "application/json"
            )

        if "duckduckgo.com/html/" in url:
            html = (
                '<a class="result__a" '
                'href="https://example.com/article">Research article</a>'
            )
            return FakeResponse(url, html, "text/html")

        article = "Research source text is not independently verified. " * 12
        html = (
            "<html><head><title>Research</title></head>"
            f"<body><article><p>{article}</p></article></body></html>"
        )
        return FakeResponse(url, html, "text/html")


class FalseValuedFakeTransport(FakeTransport):
    def __bool__(self):
        return False


class YouTubeResearchRuntimeTests(unittest.TestCase):

    def test_construction_does_not_make_network_requests(self):
        transport = FakeTransport()

        adapter = build_youtube_research_adapter(
            request_transport=transport
        )

        self.assertIsNotNone(adapter)
        self.assertEqual(transport.calls, [])

    def test_crossref_discovery_and_extraction_share_transport(self):
        transport = FakeTransport()
        adapter = build_youtube_research_adapter(
            request_transport=transport
        )

        result = adapter.research("Example research topic")

        self.assertEqual(len(transport.calls), 2)
        self.assertIn("api.crossref.org/works", transport.calls[0][0])
        self.assertEqual(result["status"], "research_collected")
        self.assertEqual(result["discovered_count"], 1)
        self.assertEqual(result["extraction_attempt_count"], 1)
        self.assertEqual(result["extracted_count"], 1)
        self.assertEqual(result["verification_status"], "not_performed")

        for _, kwargs in transport.calls:
            self.assertIs(kwargs["allow_redirects"], False)
            self.assertEqual(kwargs["timeout"], 10)

    def test_duckduckgo_remains_available_as_explicit_fallback(self):
        transport = FakeTransport()
        adapter = build_youtube_research_adapter(
            request_transport=transport,
            discovery_provider="duckduckgo_html",
        )

        result = adapter.research("Example topic")

        self.assertEqual(result["discovered_count"], 1)
        self.assertIn("duckduckgo.com/html/", transport.calls[0][0])

    def test_false_valued_callable_transport_is_preserved(self):
        transport = FalseValuedFakeTransport()

        adapter = build_youtube_research_adapter(
            request_transport=transport
        )
        result = adapter.research("Example topic")

        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(result["discovered_count"], 1)

    def test_non_callable_transport_is_rejected(self):
        with self.assertRaises(ValueError):
            build_youtube_research_adapter(
                request_transport=object()
            )

    def test_unsupported_discovery_provider_is_rejected(self):
        with self.assertRaises(ValueError):
            build_youtube_research_adapter(
                request_transport=FakeTransport(),
                discovery_provider="unknown",
            )

    def test_invalid_adapter_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            build_youtube_research_adapter(max_sources=0)

        with self.assertRaises(ValueError):
            build_youtube_research_adapter(max_extractions=4)


if __name__ == "__main__":
    unittest.main()
