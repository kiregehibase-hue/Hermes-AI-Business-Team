import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from integrations.model_client import ModelClient, ModelClientError


def response_with(content):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content)
            )
        ]
    )


class ModelClientTests(unittest.TestCase):
    def setUp(self):
        self.provider = Mock()
        self.provider.chat.completions.create.return_value = (
            response_with("Generated response")
        )
        self.client = ModelClient(
            api_key="test-only-placeholder",
            base_url="https://example.invalid/v1",
            model="test-model",
            client=self.provider,
        )

    def test_generate_text_returns_model_content(self):
        result = self.client.generate_text(
            [{"role": "user", "content": "Hello"}]
        )

        self.assertEqual(result, "Generated response")
        self.provider.chat.completions.create.assert_called_once()

    def test_generate_json_returns_parsed_object(self):
        self.provider.chat.completions.create.return_value = (
            response_with('{"status": "ok"}')
        )

        result = self.client.generate_json(
            [{"role": "user", "content": "Return JSON"}]
        )

        self.assertEqual(result, {"status": "ok"})
        kwargs = self.provider.chat.completions.create.call_args.kwargs
        self.assertEqual(
            kwargs["response_format"], {"type": "json_object"}
        )

    def test_text_request_does_not_force_json_mode(self):
        self.client.generate_text(
            [{"role": "user", "content": "Hello"}]
        )

        kwargs = self.provider.chat.completions.create.call_args.kwargs
        self.assertNotIn("response_format", kwargs)

    def test_empty_messages_rejected(self):
        with self.assertRaises(ModelClientError):
            self.client.generate_text([])

        self.provider.chat.completions.create.assert_not_called()

    def test_invalid_message_rejected(self):
        with self.assertRaises(ModelClientError):
            self.client.generate_text(["not a message"])

        self.provider.chat.completions.create.assert_not_called()

    def test_invalid_temperature_rejected(self):
        with self.assertRaises(ModelClientError):
            self.client.generate_text(
                [{"role": "user", "content": "Hello"}],
                temperature=3,
            )

        self.provider.chat.completions.create.assert_not_called()

    def test_invalid_max_tokens_rejected(self):
        with self.assertRaises(ModelClientError):
            self.client.generate_text(
                [{"role": "user", "content": "Hello"}],
                max_tokens=0,
            )

        self.provider.chat.completions.create.assert_not_called()

    def test_empty_model_response_rejected(self):
        self.provider.chat.completions.create.return_value = (
            response_with(" ")
        )

        with self.assertRaisesRegex(ModelClientError, "empty response"):
            self.client.generate_text(
                [{"role": "user", "content": "Hello"}]
            )

    def test_invalid_json_rejected(self):
        self.provider.chat.completions.create.return_value = (
            response_with("not-json")
        )

        with self.assertRaisesRegex(ModelClientError, "invalid JSON"):
            self.client.generate_json(
                [{"role": "user", "content": "Return JSON"}]
            )

    def test_provider_error_does_not_leak_diagnostics(self):
        self.provider.chat.completions.create.side_effect = (
            RuntimeError("secret-provider-detail")
        )

        with self.assertRaises(ModelClientError) as caught:
            self.client.generate_text(
                [{"role": "user", "content": "Hello"}]
            )

        self.assertNotIn(
            "secret-provider-detail", str(caught.exception)
        )
        self.assertIn("RuntimeError", str(caught.exception))

    def test_missing_api_key_rejected(self):
        with self.assertRaises(ModelClientError):
            ModelClient(
                api_key="",
                base_url="https://example.invalid/v1",
                model="test-model",
                client=self.provider,
            )

    def test_invalid_timeout_rejected(self):
        with self.assertRaises(ModelClientError):
            ModelClient(
                api_key="test-only-placeholder",
                base_url="https://example.invalid/v1",
                model="test-model",
                client=self.provider,
                timeout=0,
            )


if __name__ == "__main__":
    unittest.main()
