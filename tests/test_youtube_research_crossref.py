import json
import unittest

from integrations.youtube_research_crossref import (
    CROSSREF_URL,
    make_crossref_discover_sources,
)
from integrations.youtube_research_sources import SourceIntegrationError


class FakeResponse:
    def __init__(self, payload, url=CROSSREF_URL):
        self.text = json.dumps(payload)
        self.content = self.text.encode()
        self.status_code = 200
        self.headers = {"Content-Type": "application/json"}
        self.url = url


class CrossrefDiscoveryTests(unittest.TestCase):

    def item(self, doi="10.1234/example", title="Research paper"):
        return {
            "DOI": doi,
            "title": [title],
            "published-print": {"date-parts": [[2025, 4, 12]]},
        }

    def test_discovers_doi_metadata_using_injected_transport(self):
        calls = []

        def request(url, **kwargs):
            calls.append((url, kwargs))
            return FakeResponse({
                "message": {"items": [self.item()]}
            })

        discover = make_crossref_discover_sources(request)
        results = discover("example research")

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], CROSSREF_URL)
        self.assertFalse(calls[0][1]["allow_redirects"])
        self.assertEqual(calls[0][1]["params"]["rows"], 5)
        self.assertEqual(results[0]["search_provider"], "crossref")
        self.assertEqual(results[0]["evidence_status"], "unverified")
        self.assertEqual(results[0]["published_date"], "2025-04-12")
        self.assertEqual(results[0]["doi"], "10.1234/example")

    def test_respects_result_limit(self):
        calls = []

        def request(url, **kwargs):
            calls.append(kwargs)
            return FakeResponse({
                "message": {
                    "items": [
                        self.item(f"10.1234/paper{i}", f"Paper {i}")
                        for i in range(5)
                    ]
                }
            })

        discover = make_crossref_discover_sources(request, max_results=2)
        results = discover("example")

        self.assertEqual(len(results), 2)
        self.assertEqual(calls[0]["params"]["rows"], 2)

    def test_deduplicates_dois(self):
        discover = make_crossref_discover_sources(
            lambda *args, **kwargs: FakeResponse({
                "message": {
                    "items": [
                        self.item(),
                        self.item("10.1234/EXAMPLE", "Duplicate"),
                    ]
                }
            })
        )

        self.assertEqual(len(discover("example")), 1)

    def test_rejects_invalid_json(self):
        class InvalidResponse(FakeResponse):
            def __init__(self):
                super().__init__({})
                self.text = "{invalid"

        discover = make_crossref_discover_sources(
            lambda *args, **kwargs: InvalidResponse()
        )

        with self.assertRaisesRegex(SourceIntegrationError, "invalid_json"):
            discover("example")

    def test_rejects_missing_items(self):
        discover = make_crossref_discover_sources(
            lambda *args, **kwargs: FakeResponse({"message": {}})
        )

        with self.assertRaises(SourceIntegrationError):
            discover("example")

    def test_rejects_empty_usable_results(self):
        discover = make_crossref_discover_sources(
            lambda *args, **kwargs: FakeResponse({
                "message": {"items": [{"title": ["No DOI"]}]}
            })
        )

        with self.assertRaisesRegex(SourceIntegrationError, "no_usable_results"):
            discover("example")

    def test_empty_topic_does_not_make_request(self):
        calls = []
        discover = make_crossref_discover_sources(
            lambda *args, **kwargs: calls.append(args)
        )

        self.assertEqual(discover(" "), [])
        self.assertEqual(calls, [])

    def test_invalid_transport_is_rejected(self):
        with self.assertRaises(SourceIntegrationError):
            make_crossref_discover_sources(None)


if __name__ == "__main__":
    unittest.main()
