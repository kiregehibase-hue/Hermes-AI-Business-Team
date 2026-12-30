"""Shared model execution client for OpenAI-compatible providers."""

import json
from collections.abc import Mapping, Sequence

from openai import OpenAI


class ModelClientError(RuntimeError):
    """Raised when a model request or response cannot be handled safely."""


class ModelClient:
    """Small provider-neutral interface for text and JSON model responses."""

    def __init__(
        self,
        api_key,
        base_url,
        model,
        client=None,
        timeout=90.0,
    ):
        if not isinstance(api_key, str) or not api_key.strip():
            raise ModelClientError("A valid API key is required.")
        if not isinstance(base_url, str) or not base_url.strip():
            raise ModelClientError("A valid provider base URL is required.")
        if not isinstance(model, str) or not model.strip():
            raise ModelClientError("A valid model name is required.")

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or timeout <= 0
        ):
            raise ModelClientError("Timeout must be a positive number.")

        self.model = model.strip()
        self.client = client or OpenAI(
            api_key=api_key,
            base_url=base_url.strip(),
            timeout=timeout,
            max_retries=0,
        )

    @staticmethod
    def _validate_request(messages, temperature, max_tokens):
        if (
            not isinstance(messages, Sequence)
            or isinstance(messages, (str, bytes))
            or not messages
        ):
            raise ModelClientError("Messages must be a non-empty sequence.")

        if not all(isinstance(message, Mapping) for message in messages):
            raise ModelClientError("Every message must be an object.")

        if (
            isinstance(temperature, bool)
            or not isinstance(temperature, (int, float))
            or not 0 <= temperature <= 2
        ):
            raise ModelClientError("Temperature must be between 0 and 2.")

        if (
            isinstance(max_tokens, bool)
            or not isinstance(max_tokens, int)
            or max_tokens <= 0
        ):
            raise ModelClientError("max_tokens must be a positive integer.")

    def _request(self, messages, temperature, max_tokens, json_mode):
        self._validate_request(messages, temperature, max_tokens)

        kwargs = {
            "model": self.model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            response = self.client.chat.completions.create(**kwargs)
            content = response.choices[0].message.content
            if not isinstance(content, str) or not content.strip():
                raise ModelClientError("The model returned an empty response.")
            return content
        except ModelClientError:
            raise
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            raise ModelClientError(
                "The model returned an unreadable response."
            ) from exc
        except Exception as exc:
            raise ModelClientError(
                f"Model request failed: {type(exc).__name__}"
            ) from exc

    def generate_text(
        self,
        messages,
        temperature=0.2,
        max_tokens=4000,
    ):
        """Return non-empty text from the configured model."""
        return self._request(
            messages, temperature, max_tokens, json_mode=False
        )

    def generate_json(
        self,
        messages,
        temperature=0.2,
        max_tokens=4000,
    ):
        """Return parsed JSON from the configured model."""
        content = self._request(
            messages, temperature, max_tokens, json_mode=True
        )
        try:
            return json.loads(content)
        except (ValueError, TypeError) as exc:
            raise ModelClientError(
                "The model returned invalid JSON."
            ) from exc
