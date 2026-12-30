import unittest

from integrations.youtube_research_sources import (
    SourceIntegrationError,
    make_discover_sources,
    make_extract_source,
    validate_https_url,
)


class FakeResponse:
    def __init__(
        self,
        *,
        text="",
        content=None,
        status_code=200,
        headers=None,
        url="https://example.com/source",
    ):
        self.text = text
        self.content = content if content is not None else text.encode()
        self.status_code = status_code
        self.headers = headers or {"Content-Type": "text/html"}
        self.url = url


class YouTubeResearchSourcesTests(unittest.TestCase):

    def test_accepts_public_https_hostname(self):
        self.assertEqual(
            validate_https_url("https://example.com/article"),
            "https://example.com/article",
        )

    def test_rejects_non_https_url(self):
        for url in (
            "http://example.com",
            "ftp://example.com",
            "",
            "not-a-url",
        ):
            with self.subTest(url=url):
                with self.assertRaises(SourceIntegrationError):
                    validate_https_url(url)

    def test_rejects_credentials_and_nonstandard_ports(self):
        for url in (
            "https://user:pass@example.com/article",
            "https://example.com:8443/article",
        ):
            with self.subTest(url=url):
                with self.assertRaises(SourceIntegrationError):
                    validate_https_url(url)

    def test_rejects_private_and_local_ip_addresses(self):
        for url in (
            "https://127.0.0.1/article",
            "https://10.0.0.1/article",
            "https://192.168.1.1/article",
            "https://[::1]/article",
        ):
            with self.subTest(url=url):
                with self.assertRaises(SourceIntegrationError):
                    validate_https_url(url)

    def test_rejects_local_hostnames(self):
        for url in (
            "https://localhost/article",
            "https://service.internal/article",
            "https://machine.local/article",
        ):
            with self.subTest(url=url):
                with self.assertRaises(SourceIntegrationError):
                    validate_https_url(url)

    def test_discovery_uses_injected_transport(self):
        calls = []

        html = (
            '<a class="result__a" '
            'href="https://example.com/article">Research article</a>'
        )

        def request(url, **kwargs):
            calls.append((url, kwargs))
            return FakeResponse(
                text=html,
                url="https://html.duckduckgo.com/html/",
            )

        discover = make_discover_sources(request)
        results = discover("Example topic")

        self.assertEqual(len(calls), 1)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://example.com/article")
        self.assertEqual(results[0]["evidence_status"], "unverified")
        self.assertFalse(calls[0][1]["allow_redirects"])

    def test_discovery_deduplicates_urls(self):
        html = (
            '<a class="result__a" href="https://example.com/a">First article</a>'
            '<a class="result__a" href="https://example.com/a">Duplicate article</a>'
        )

        discover = make_discover_sources(
            lambda *args, **kwargs: FakeResponse(
                text=html,
                url="https://html.duckduckgo.com/html/",
            )
        )

        self.assertEqual(len(discover("Example")), 1)

    def test_discovery_rejects_unsafe_result_urls(self):
        html = (
            '<a class="result__a" href="http://example.com/a">HTTP article</a>'
            '<a class="result__a" href="https://127.0.0.1/a">Local article</a>'
            '<a class="result__a" href="https://example.com/good">Good article</a>'
        )

        discover = make_discover_sources(
            lambda *args, **kwargs: FakeResponse(
                text=html,
                url="https://html.duckduckgo.com/html/",
            )
        )

        results = discover("Example")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://example.com/good")

    def test_discovery_is_bounded(self):
        links = "".join(
            f'<a class="result__a" href="https://site{i}.example/article">Article {i}</a>'
            for i in range(8)
        )

        discover = make_discover_sources(
            lambda *args, **kwargs: FakeResponse(
                text=links,
                url="https://html.duckduckgo.com/html/",
            ),
            max_results=2,
        )

        self.assertEqual(len(discover("Example", max_results=5)), 2)

    def test_discovery_uses_timeout_and_disables_automatic_redirects(self):
        calls = []

        def request(url, **kwargs):
            calls.append(kwargs)
            return FakeResponse(
                text="",
                url="https://html.duckduckgo.com/html/",
            )

        with self.assertRaisesRegex(
            SourceIntegrationError, "empty_response"
        ):
            make_discover_sources(request)("Example")

        self.assertEqual(calls[0]["timeout"], 10)
        self.assertIs(calls[0]["allow_redirects"], False)

    def test_redirect_to_http_is_rejected(self):
        def request(url, **kwargs):
            return FakeResponse(
                status_code=302,
                headers={"Location": "http://example.com/unsafe"},
                url=url,
            )

        extract = make_extract_source(request)
        result = extract({"url": "https://example.com/start"})

        self.assertEqual(result["fetch_status"], "extraction_error")

    def test_redirect_limit_is_enforced(self):
        calls = []

        def request(url, **kwargs):
            calls.append(url)
            return FakeResponse(
                status_code=302,
                headers={"Location": "/next"},
                url=url,
            )

        extract = make_extract_source(request)
        result = extract({"url": "https://example.com/start"})

        self.assertEqual(result["fetch_status"], "extraction_error")
        self.assertEqual(len(calls), 4)

    def test_extracts_html_without_third_party_parser(self):
        article = "This is a sufficiently long research paragraph. " * 8
        html = (
            "<html><head><title>Research title</title></head>"
            f"<body><article><p>{article}</p></article></body></html>"
        )

        extract = make_extract_source(
            lambda url, **kwargs: FakeResponse(text=html, url=url)
        )

        result = extract({"url": "https://example.com/article"})

        self.assertEqual(result["fetch_status"], "content_extracted")
        self.assertEqual(result["page_title"], "Research title")
        self.assertGreaterEqual(result["content_length"], 200)
        self.assertEqual(
            result["evidence_status"],
            "extracted_unverified",
        )

    def test_extraction_preserves_published_date(self):
        html = (
            '<meta property="article:published_time" '
            'content="2026-12-19">'
            f"<article><p>{'Research paragraph. ' * 20}</p></article>"
        )

        extract = make_extract_source(
            lambda url, **kwargs: FakeResponse(text=html, url=url)
        )

        result = extract({"url": "https://example.com/article"})

        self.assertEqual(result["published_date"], "2026-12-19")

    def test_extraction_rejects_invalid_url(self):
        extract = make_extract_source(
            lambda *args, **kwargs: self.fail("Transport must not be called")
        )

        result = extract({"url": "http://example.com/article"})

        self.assertEqual(result["fetch_status"], "invalid_url")
        self.assertEqual(result["content_length"], 0)

    def test_extraction_reports_pdf_as_unsupported(self):
        extract = make_extract_source(
            lambda url, **kwargs: FakeResponse(
                content=b"%PDF-fake",
                text="",
                headers={"Content-Type": "application/pdf"},
                url=url,
            )
        )

        result = extract({"url": "https://example.com/report.pdf"})

        self.assertEqual(result["fetch_status"], "extraction_error")
        self.assertEqual(result["error_reason"], "pdf_unsupported")

    def test_extraction_handles_missing_response(self):
        extract = make_extract_source(lambda *args, **kwargs: None)
        result = extract({"url": "https://example.com/article"})

        self.assertEqual(result["fetch_status"], "request_failed")

    def test_extraction_handles_transport_exception(self):
        def request(*args, **kwargs):
            raise TimeoutError("simulated timeout")

        extract = make_extract_source(request)
        result = extract({"url": "https://example.com/article"})

        self.assertEqual(result["fetch_status"], "extraction_error")
        self.assertEqual(result["content_length"], 0)

    def test_extraction_enforces_text_limit(self):
        html = f"<article><p>{'Research text. ' * 1000}</p></article>"

        extract = make_extract_source(
            lambda url, **kwargs: FakeResponse(text=html, url=url),
            max_chars=500,
        )

        result = extract({"url": "https://example.com/article"})

        self.assertLessEqual(result["content_length"], 500)

    def test_module_initialization_does_not_call_transport(self):
        calls = []

        def request(*args, **kwargs):
            calls.append(args)
            return None

        make_discover_sources(request)
        make_extract_source(request)

        self.assertEqual(calls, [])

    def test_non_html_content_is_not_claimed_as_extracted(self):
        extract = make_extract_source(
            lambda url, **kwargs: FakeResponse(
                text="",
                headers={"Content-Type": "application/octet-stream"},
                url=url,
            )
        )

        result = extract({"url": "https://example.com/file.bin"})

        self.assertNotEqual(result["fetch_status"], "content_extracted")


if __name__ == "__main__":
    unittest.main()
