"""Bounded HTTPS transport with public-IP DNS validation."""

from __future__ import annotations

import http.client
import json
import math
import socket
import ssl
from collections.abc import Mapping
from email.message import Message
from ipaddress import ip_address
from urllib.parse import urlencode, urlsplit, urlunsplit


DEFAULT_TIMEOUT = 10.0
MAX_TIMEOUT = 30.0
DEFAULT_MAX_RESPONSE_BYTES = 2_000_000


class SecureTransportError(RuntimeError):
    """Raised when a secure HTTP request cannot be completed."""


class SecureHTTPResponse:
    """Small response object compatible with the research source factories."""

    def __init__(self, status_code, headers, content, url):
        self.status_code = status_code
        self.headers = {str(key).title(): value for key, value in headers.items()}
        self.content = content
        self.url = url

        message = Message()
        message["content-type"] = self.headers.get("Content-Type", "")
        charset = message.get_content_charset() or "utf-8"

        try:
            self.text = content.decode(charset, errors="replace")
        except LookupError:
            self.text = content.decode("utf-8", errors="replace")


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection that dials a previously validated IP address."""

    def __init__(self, hostname, address, port, timeout, context):
        super().__init__(
            hostname,
            port=port,
            timeout=timeout,
            context=context,
        )
        self._validated_address = address

    def connect(self):
        family, socktype, protocol, sockaddr = self._validated_address
        raw_socket = socket.socket(family, socktype, protocol)

        try:
            raw_socket.settimeout(self.timeout)
            raw_socket.connect(sockaddr)

            # Keep the original hostname for TLS SNI and certificate checks.
            self.sock = self._context.wrap_socket(
                raw_socket,
                server_hostname=self.host,
            )
        except Exception:
            raw_socket.close()
            raise


class SecureHTTPTransport:
    """Callable HTTPS GET transport with DNS pinning and bounded responses."""

    def __init__(
        self,
        *,
        max_response_bytes=DEFAULT_MAX_RESPONSE_BYTES,
        ssl_context=None,
        max_request_bytes=65_536,
    ):
        if (
            isinstance(max_response_bytes, bool)
            or not isinstance(max_response_bytes, int)
            or max_response_bytes < 1
        ):
            raise ValueError("max_response_bytes must be a positive integer.")

        self.max_response_bytes = max_response_bytes

        if (
            isinstance(max_request_bytes, bool)
            or not isinstance(max_request_bytes, int)
            or max_request_bytes < 1
        ):
            raise ValueError("max_request_bytes must be a positive integer.")
        self.max_request_bytes = max_request_bytes

        if ssl_context is not None and not isinstance(
            ssl_context, ssl.SSLContext
        ):
            raise ValueError("ssl_context must be an SSLContext.")

        self._ssl_context = ssl_context or ssl.create_default_context()

        # Never permit certificate or hostname verification to be disabled.
        if self._ssl_context.verify_mode != ssl.CERT_REQUIRED:
            self._ssl_context.verify_mode = ssl.CERT_REQUIRED

        if not self._ssl_context.check_hostname:
            self._ssl_context.check_hostname = True

    @staticmethod
    def _validate_url(url):
        if not isinstance(url, str) or not url.strip():
            raise SecureTransportError("A valid HTTPS URL is required.")

        try:
            parsed = urlsplit(url.strip())
            port = parsed.port
        except ValueError as exc:
            raise SecureTransportError("Invalid HTTPS URL.") from exc

        hostname = parsed.hostname

        if (
            parsed.scheme.lower() != "https"
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or port not in (None, 443)
            or hostname.endswith(".")
            or hostname.lower() == "localhost"
            or hostname.lower().endswith((".localhost", ".local", ".internal"))
        ):
            raise SecureTransportError("Only standard HTTPS URLs are accepted.")

        return parsed, hostname, port or 443

    @staticmethod
    def _resolve_public_addresses(hostname, port):
        try:
            answers = socket.getaddrinfo(
                hostname,
                port,
                type=socket.SOCK_STREAM,
            )
        except OSError as exc:
            raise SecureTransportError("DNS resolution failed.") from exc

        validated = []
        seen = set()

        if not answers:
            raise SecureTransportError("DNS returned no addresses.")

        for family, socktype, protocol, _, sockaddr in answers:
            try:
                address = ip_address(sockaddr[0].split("%")[0])
            except ValueError as exc:
                raise SecureTransportError(
                    "DNS returned an invalid address."
                ) from exc

            # Reject the entire hostname if even one answer is unsafe.
            if not address.is_global:
                raise SecureTransportError(
                    "DNS returned a non-public address."
                )

            key = (family, sockaddr)
            if key not in seen:
                seen.add(key)
                validated.append((family, socktype, protocol, sockaddr))

        if not validated:
            raise SecureTransportError("No usable public address was found.")

        return validated

    def __call__(
        self,
        url,
        *,
        params=None,
        timeout=DEFAULT_TIMEOUT,
        allow_redirects=False,
    ):
        if allow_redirects is not False:
            raise SecureTransportError(
                "Automatic redirects are disabled."
            )

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or not 0 < timeout <= MAX_TIMEOUT
        ):
            raise SecureTransportError("Invalid request timeout.")

        parsed, hostname, port = self._validate_url(url)

        if params is not None:
            if not isinstance(params, Mapping):
                raise SecureTransportError("Query parameters must be a mapping.")

            encoded = urlencode(params, doseq=True)
            if encoded:
                query = parsed.query + ("&" if parsed.query else "") + encoded
                parsed = parsed._replace(query=query)

        request_url = urlunsplit(parsed)
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query

        addresses = self._resolve_public_addresses(hostname, port)
        connection = None
        last_error = None

        for address in addresses:
            try:
                connection = _PinnedHTTPSConnection(
                    hostname,
                    address,
                    port,
                    float(timeout),
                    self._ssl_context,
                )
                connection.connect()
                break
            except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
                last_error = exc
                if connection is not None:
                    connection.close()
                    connection = None

        if connection is None:
            raise SecureTransportError(
                "Could not connect to a validated public address."
            ) from last_error

        try:
            connection.request(
                "GET",
                target,
                headers={
                    "User-Agent": "HermesResearch/1.0",
                    "Accept": "text/html,application/xhtml+xml,*/*;q=0.5",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )

            response = connection.getresponse()
            headers = dict(response.getheaders())

            content_length = response.getheader("Content-Length")
            if content_length is not None:
                try:
                    declared_length = int(content_length)
                except ValueError as exc:
                    raise SecureTransportError(
                        "Invalid response content length."
                    ) from exc

                if declared_length < 0 or declared_length > self.max_response_bytes:
                    raise SecureTransportError(
                        "Response exceeds the configured size limit."
                    )

            content = response.read(self.max_response_bytes + 1)

            if len(content) > self.max_response_bytes:
                raise SecureTransportError(
                    "Response exceeds the configured size limit."
                )

            return SecureHTTPResponse(
                response.status,
                headers,
                content,
                request_url,
            )
        except (OSError, http.client.HTTPException) as exc:
            raise SecureTransportError(
                "HTTPS request failed."
            ) from exc
        finally:
            connection.close()


    def post_json(
        self,
        url,
        payload,
        *,
        headers=None,
        timeout=DEFAULT_TIMEOUT,
        allow_redirects=False,
    ):
        """Send bounded JSON using the existing pinned HTTPS security."""
        if allow_redirects is not False:
            raise SecureTransportError("Automatic redirects are disabled.")

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or not 0 < timeout <= MAX_TIMEOUT
        ):
            raise SecureTransportError("Invalid request timeout.")

        if not isinstance(payload, Mapping):
            raise SecureTransportError("JSON payload must be a mapping.")

        try:
            body = json.dumps(
                payload, ensure_ascii=False, allow_nan=False
            ).encode("utf-8")
        except (TypeError, ValueError, OverflowError) as exc:
            raise SecureTransportError("Invalid JSON payload.") from exc

        if len(body) > self.max_request_bytes:
            raise SecureTransportError("Request exceeds the configured size limit.")

        authorization = None
        if headers is not None:
            if not isinstance(headers, Mapping):
                raise SecureTransportError("Request headers must be a mapping.")
            if set(headers) - {"Authorization"}:
                raise SecureTransportError("Unsupported request header.")
            authorization = headers.get("Authorization")
            if (
                not isinstance(authorization, str)
                or not authorization
                or len(authorization) > 8192
                or "\r" in authorization
                or "\n" in authorization
            ):
                raise SecureTransportError("Invalid authorization header.")

        parsed, hostname, port = self._validate_url(url)
        request_url = urlunsplit(parsed)
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query

        addresses = self._resolve_public_addresses(hostname, port)
        connection = None
        last_error = None

        for address in addresses:
            try:
                connection = _PinnedHTTPSConnection(
                    hostname, address, port, float(timeout), self._ssl_context
                )
                connection.connect()
                break
            except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
                last_error = exc
                if connection is not None:
                    connection.close()
                    connection = None

        if connection is None:
            raise SecureTransportError(
                "Could not connect to a validated public address."
            ) from last_error

        request_headers = {
            "User-Agent": "HermesResearch/1.0",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
            "Connection": "close",
        }
        if authorization is not None:
            request_headers["Authorization"] = authorization

        try:
            connection.request(
                "POST", target, body=body, headers=request_headers
            )
            response = connection.getresponse()
            response_headers = dict(response.getheaders())
            content_length = response.getheader("Content-Length")

            if content_length is not None:
                try:
                    declared_length = int(content_length)
                except ValueError as exc:
                    raise SecureTransportError(
                        "Invalid response content length."
                    ) from exc
                if declared_length < 0 or declared_length > self.max_response_bytes:
                    raise SecureTransportError(
                        "Response exceeds the configured size limit."
                    )

            content = response.read(self.max_response_bytes + 1)
            if len(content) > self.max_response_bytes:
                raise SecureTransportError(
                    "Response exceeds the configured size limit."
                )

            return SecureHTTPResponse(
                response.status, response_headers, content, request_url
            )
        except (OSError, http.client.HTTPException) as exc:
            raise SecureTransportError("HTTPS POST request failed.") from exc
        finally:
            connection.close()
