import socket
import ssl
import unittest
from unittest.mock import MagicMock, patch

from integrations import secure_http_transport as transport


class SecureHTTPTransportTests(unittest.TestCase):

    def setUp(self):
        self.transport = transport.SecureHTTPTransport(
            max_response_bytes=100
        )

    def test_constructor_rejects_invalid_response_limit(self):
        for value in (0, -1, True, 1.5, "100", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    transport.SecureHTTPTransport(
                        max_response_bytes=value
                    )

    def test_accepts_standard_https_url(self):
        parsed, hostname, port = (
            transport.SecureHTTPTransport._validate_url(
                "https://example.com/path"
            )
        )
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(hostname, "example.com")
        self.assertEqual(port, 443)

    def test_rejects_unsafe_url_variants(self):
        urls = (
            "http://example.com/",
            "https://user:pass@example.com/",
            "https://example.com:444/",
            "https://localhost/",
            "https:///missing-host",
            "https://example.com/#fragment",
            "https://example.com./",
            "https://example.com:invalid/",
        )
        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(transport.SecureTransportError):
                    transport.SecureHTTPTransport._validate_url(url)

    @patch.object(transport.socket, "getaddrinfo")
    def test_dns_accepts_public_address(self, getaddrinfo):
        getaddrinfo.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 443),
            )
        ]
        result = transport.SecureHTTPTransport._resolve_public_addresses(
            "example.com", 443
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][3][0], "8.8.8.8")

    @patch.object(transport.socket, "getaddrinfo")
    def test_dns_rejects_private_address(self, getaddrinfo):
        getaddrinfo.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("192.168.1.10", 443),
            )
        ]
        with self.assertRaises(transport.SecureTransportError):
            transport.SecureHTTPTransport._resolve_public_addresses(
                "example.com", 443
            )

    @patch.object(transport.socket, "getaddrinfo")
    def test_dns_rejects_loopback_address(self, getaddrinfo):
        getaddrinfo.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("127.0.0.1", 443),
            )
        ]
        with self.assertRaises(transport.SecureTransportError):
            transport.SecureHTTPTransport._resolve_public_addresses(
                "example.com", 443
            )

    @patch.object(transport.socket, "getaddrinfo")
    def test_dns_rejects_mixed_public_and_private_answers(self, getaddrinfo):
        getaddrinfo.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("8.8.8.8", 443),
            ),
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("10.0.0.5", 443),
            ),
        ]
        with self.assertRaises(transport.SecureTransportError):
            transport.SecureHTTPTransport._resolve_public_addresses(
                "example.com", 443
            )

    @patch.object(transport.socket, "getaddrinfo")
    def test_dns_rejects_empty_answers(self, getaddrinfo):
        getaddrinfo.return_value = []
        with self.assertRaises(transport.SecureTransportError):
            transport.SecureHTTPTransport._resolve_public_addresses(
                "example.com", 443
            )

    @patch.object(transport.socket, "getaddrinfo")
    def test_dns_failure_is_wrapped(self, getaddrinfo):
        getaddrinfo.side_effect = OSError("resolver failure")
        with self.assertRaises(transport.SecureTransportError):
            transport.SecureHTTPTransport._resolve_public_addresses(
                "example.com", 443
            )

    def test_automatic_redirects_are_rejected(self):
        with self.assertRaises(transport.SecureTransportError):
            self.transport(
                "https://example.com/",
                allow_redirects=True,
            )

    def test_invalid_timeout_is_rejected(self):
        for timeout in (0, -1, 31, True, float("inf"), "10"):
            with self.subTest(timeout=timeout):
                with self.assertRaises(transport.SecureTransportError):
                    self.transport(
                        "https://example.com/",
                        timeout=timeout,
                    )

    @patch.object(transport, "_PinnedHTTPSConnection")
    @patch.object(transport.SecureHTTPTransport, "_resolve_public_addresses")
    def test_successful_request_uses_validated_address(
        self, resolve, connection_class
    ):
        address = (
            socket.AF_INET,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            ("8.8.8.8", 443),
        )
        resolve.return_value = [address]

        response = MagicMock()
        response.status = 200
        response.getheaders.return_value = [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", "5"),
        ]
        response.getheader.return_value = "5"
        response.read.return_value = b"hello"

        connection = connection_class.return_value
        connection.getresponse.return_value = response

        result = self.transport("https://example.com/article")

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.text, "hello")
        connection_class.assert_called_once()
        self.assertEqual(
            connection_class.call_args.args[1],
            address,
        )
        connection.close.assert_called_once()

    @patch.object(transport, "_PinnedHTTPSConnection")
    @patch.object(transport.SecureHTTPTransport, "_resolve_public_addresses")
    def test_query_parameters_are_encoded(
        self, resolve, connection_class
    ):
        resolve.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                ("8.8.8.8", 443),
            )
        ]

        response = MagicMock()
        response.status = 200
        response.getheaders.return_value = []
        response.getheader.return_value = None
        response.read.return_value = b"ok"

        connection = connection_class.return_value
        connection.getresponse.return_value = response

        self.transport(
            "https://example.com/search",
            params={"q": "market research"},
        )

        args, kwargs = connection.request.call_args
        self.assertEqual(args[0], "GET")
        self.assertEqual(
            args[1],
            "/search?q=market+research",
        )
        self.assertEqual(kwargs["headers"]["Accept-Encoding"], "identity")

    @patch.object(transport, "_PinnedHTTPSConnection")
    @patch.object(transport.SecureHTTPTransport, "_resolve_public_addresses")
    def test_rejects_oversized_declared_content_length(
        self, resolve, connection_class
    ):
        resolve.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                ("8.8.8.8", 443),
            )
        ]

        response = MagicMock()
        response.status = 200
        response.getheaders.return_value = []
        response.getheader.return_value = "101"

        connection = connection_class.return_value
        connection.getresponse.return_value = response

        with self.assertRaises(transport.SecureTransportError):
            self.transport("https://example.com/large")

        connection.close.assert_called_once()
        response.read.assert_not_called()

    @patch.object(transport, "_PinnedHTTPSConnection")
    @patch.object(transport.SecureHTTPTransport, "_resolve_public_addresses")
    def test_rejects_oversized_actual_response(
        self, resolve, connection_class
    ):
        resolve.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                ("8.8.8.8", 443),
            )
        ]

        response = MagicMock()
        response.status = 200
        response.getheaders.return_value = []
        response.getheader.return_value = None
        response.read.return_value = b"x" * 101

        connection = connection_class.return_value
        connection.getresponse.return_value = response

        with self.assertRaises(transport.SecureTransportError):
            self.transport("https://example.com/large")

        connection.close.assert_called_once()

    @patch.object(transport.socket, "socket")
    def test_pinned_connection_connects_to_validated_ip_and_uses_tls_hostname(
        self, socket_factory
    ):
        raw_socket = MagicMock()
        wrapped_socket = MagicMock()
        socket_factory.return_value = raw_socket

        context = MagicMock()
        context.wrap_socket.return_value = wrapped_socket

        address = (
            socket.AF_INET,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            ("8.8.8.8", 443),
        )

        connection = transport._PinnedHTTPSConnection(
            "example.com",
            address,
            443,
            10.0,
            context,
        )
        connection.connect()

        raw_socket.connect.assert_called_once_with(("8.8.8.8", 443))
        context.wrap_socket.assert_called_once_with(
            raw_socket,
            server_hostname="example.com",
        )
        self.assertIs(connection.sock, wrapped_socket)

    def test_response_normalizes_header_casing(self):
        response = transport.SecureHTTPResponse(
            200,
            {
                "content-type": "text/html; charset=iso-8859-1",
                "location": "/next",
                "x-custom-header": "value",
            },
            b"\xe9",
            "https://example.com/",
        )

        self.assertEqual(
            response.headers["Content-Type"],
            "text/html; charset=iso-8859-1",
        )
        self.assertEqual(response.headers["Location"], "/next")
        self.assertEqual(response.headers["X-Custom-Header"], "value")
        self.assertEqual(response.text, "é")
    def test_response_decodes_unknown_charset_safely(self):
        response = transport.SecureHTTPResponse(
            200,
            {"Content-Type": "text/html; charset=unknown-charset"},
            b"hello",
            "https://example.com/",
        )
        self.assertEqual(response.text, "hello")


    def test_custom_ssl_context_cannot_disable_certificate_verification(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

        client = transport.SecureHTTPTransport(ssl_context=context)

        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertIs(client._ssl_context, context)

    def test_invalid_ssl_context_is_rejected(self):
        with self.assertRaises(ValueError):
            transport.SecureHTTPTransport(ssl_context=object())




    @patch.object(transport, "_PinnedHTTPSConnection")
    @patch.object(transport.SecureHTTPTransport, "_resolve_public_addresses")
    def test_post_json_uses_validated_address_and_json_headers(
        self, resolve, connection_class
    ):
        address = (
            socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP,
            ("8.8.8.8", 443),
        )
        resolve.return_value = [address]
        response = MagicMock()
        response.status = 200
        response.getheaders.return_value = [
            ("Content-Type", "application/json"),
            ("Content-Length", "13"),
        ]
        response.getheader.return_value = "13"
        response.read.return_value = b'{"success":1}'
        connection = connection_class.return_value
        connection.getresponse.return_value = response

        result = self.transport.post_json(
            "https://example.com/api",
            {"prompt": "test image"},
            headers={"Authorization": "Bearer test-token"},
        )

        self.assertEqual(result.status_code, 200)
        args, kwargs = connection.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "/api")
        self.assertEqual(kwargs["body"], b'{"prompt": "test image"}')
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(
            kwargs["headers"]["Authorization"], "Bearer test-token"
        )
        self.assertEqual(connection_class.call_args.args[1], address)
        connection.close.assert_called_once()

    def test_post_json_rejects_non_mapping_payload(self):
        for payload in (None, "text", [1, 2], b"bytes"):
            with self.subTest(payload=payload):
                with self.assertRaises(transport.SecureTransportError):
                    self.transport.post_json(
                        "https://example.com/api", payload
                    )

    def test_post_json_rejects_oversized_request(self):
        client = transport.SecureHTTPTransport(
            max_response_bytes=100, max_request_bytes=10
        )
        with self.assertRaises(transport.SecureTransportError):
            client.post_json(
                "https://example.com/api",
                {"prompt": "this is too long"},
            )

    def test_post_json_rejects_automatic_redirects(self):
        with self.assertRaises(transport.SecureTransportError):
            self.transport.post_json(
                "https://example.com/api",
                {"prompt": "test"},
                allow_redirects=True,
            )

    def test_post_json_rejects_invalid_timeout(self):
        with self.assertRaises(transport.SecureTransportError):
            self.transport.post_json(
                "https://example.com/api",
                {"prompt": "test"},
                timeout=31,
            )

if __name__ == "__main__":
    unittest.main()
