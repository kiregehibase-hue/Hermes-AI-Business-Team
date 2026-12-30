import unittest

from integrations.youtube_research import (
    ResearchAdapterError,
    YouTubeResearchAdapter,
)


def valid_extraction(status="content_extracted", text=None):
    if text is None:
        text = "A" * 250 if status == "content_extracted" else "Short text"

    return {
        "source_url": "https://example.com/source",
        "extracted_text": text,
        "content_length": len(text),
        "fetch_status": status,
        "evidence_status": "verified",
    }


class YouTubeResearchAdapterTests(unittest.TestCase):

    def test_dependencies_are_injected_and_not_called_during_init(self):
        calls = []

        def discover(topic, max_results):
            calls.append(("discover", topic, max_results))
            return []

        def extract(source):
            calls.append(("extract", source))
            return valid_extraction()

        YouTubeResearchAdapter(discover, extract)
        self.assertEqual(calls, [])

    def test_research_uses_injected_functions(self):
        discovered = [{"url": "https://example.com/source"}]
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: discovered,
            lambda source: valid_extraction(),
        )

        result = adapter.research("Example topic")

        self.assertEqual(result["status"], "research_collected")
        self.assertEqual(result["discovered_count"], 1)
        self.assertEqual(result["extracted_count"], 1)
        self.assertEqual(result["extraction_attempt_count"], 1)

    def test_discovery_and_extraction_are_bounded(self):
        discovery_calls = []
        extraction_calls = []

        def discover(topic, max_results):
            discovery_calls.append(max_results)
            return [{"id": index} for index in range(10)]

        def extract(source):
            extraction_calls.append(source["id"])
            return valid_extraction()

        result = YouTubeResearchAdapter(discover, extract).research(
            "Bounded topic"
        )

        self.assertEqual(discovery_calls, [5])
        self.assertEqual(extraction_calls, [0, 1, 2])
        self.assertEqual(result["discovered_count"], 5)
        self.assertEqual(result["extracted_count"], 3)

    def test_extracted_content_is_never_marked_verified(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: valid_extraction(),
        )

        result = adapter.research("Evidence topic")

        self.assertEqual(
            result["extracted_sources"][0]["evidence_status"],
            "extracted_unverified",
        )
        self.assertEqual(result["verification_status"], "not_performed")


    def test_failed_extraction_is_rejected_as_incomplete_research(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: valid_extraction("request_failed", ""),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Failure topic")


    def test_insufficient_content_is_rejected(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: valid_extraction(
                "insufficient_content", "Short text"
            ),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Short topic")

    def test_empty_discovery_result_is_rejected(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [],
            lambda source: valid_extraction(),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("No sources topic")

    def test_empty_topic_is_rejected(self):
        adapter = YouTubeResearchAdapter(
            lambda *args, **kwargs: [],
            lambda source: valid_extraction(),
        )

        for topic in ("", "  ", None):
            with self.subTest(topic=topic):
                with self.assertRaises(ResearchAdapterError):
                    adapter.research(topic)

    def test_non_list_discovery_result_is_rejected(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: "not a list",
            lambda source: valid_extraction(),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Example topic")

    def test_invalid_extraction_result_is_rejected(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: "not a mapping",
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Example topic")

    def test_invalid_source_entry_is_rejected(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: ["not a mapping"],
            lambda source: valid_extraction(),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Example topic")

    def test_unknown_fetch_status_is_rejected(self):
        result = valid_extraction()
        result["fetch_status"] = "verified"

        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: result,
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Status topic")

    def test_content_extracted_requires_at_least_200_characters(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: valid_extraction(
                "content_extracted", "Too short"
            ),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Length topic")

    def test_content_length_must_match_text(self):
        result = valid_extraction()
        result["content_length"] = 999

        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: result,
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Length mismatch")

    def test_failed_status_cannot_claim_200_characters(self):
        result = valid_extraction("request_failed", "A" * 250)

        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [{"url": "https://example.com"}],
            lambda source: result,
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Contradictory result")


    def test_legacy_empty_failure_statuses_are_rejected(self):
        for status in ("not_attempted", "invalid_url", "request_failed"):
            with self.subTest(status=status):
                adapter = YouTubeResearchAdapter(
                    lambda topic, max_results: [
                        {"url": "https://example.com"}
                    ],
                    lambda source: valid_extraction(status, ""),
                )
                with self.assertRaises(ResearchAdapterError):
                    adapter.research("Legacy status topic")


    def test_extraction_error_with_partial_text_is_rejected(self):
        partial_text = "P" * 250
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [
                {"url": "https://example.com"}
            ],
            lambda source: valid_extraction("extraction_error", partial_text),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Partial extraction topic")


    def test_extraction_error_with_empty_text_is_rejected(self):
        adapter = YouTubeResearchAdapter(
            lambda topic, max_results: [
                {"url": "https://example.com"}
            ],
            lambda source: valid_extraction("extraction_error", ""),
        )

        with self.assertRaises(ResearchAdapterError):
            adapter.research("Extraction error topic")

    def test_invalid_limits_are_rejected(self):
        discover = lambda topic, max_results: []
        extract = lambda source: valid_extraction()

        for value in (0, 6, True, 1.5):
            with self.subTest(max_sources=value):
                with self.assertRaises(ResearchAdapterError):
                    YouTubeResearchAdapter(
                        discover, extract, max_sources=value
                    )

        for value in (0, 4, True, 1.5):
            with self.subTest(max_extractions=value):
                with self.assertRaises(ResearchAdapterError):
                    YouTubeResearchAdapter(
                        discover, extract, max_extractions=value
                    )

    def test_missing_dependencies_are_rejected(self):
        with self.assertRaises(ResearchAdapterError):
            YouTubeResearchAdapter(None, lambda source: valid_extraction())

        with self.assertRaises(ResearchAdapterError):
            YouTubeResearchAdapter(
                lambda *args, **kwargs: [], None
            )


if __name__ == "__main__":
    unittest.main()
