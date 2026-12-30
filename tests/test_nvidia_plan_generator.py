import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from integrations.nvidia_plan_generator import (
    NVIDIAPlanGenerator,
    NVIDIAPlanGeneratorError,
)


class NVIDIAPlanGeneratorTests(unittest.TestCase):

    def setUp(self):
        self.client = Mock()
        self.generator = NVIDIAPlanGenerator(
            api_key="test-only-placeholder",
            client=self.client,
        )

    def set_response(self, content):
        self.client.chat.completions.create.return_value = (
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=content)
                    )
                ]
            )
        )

    def test_parses_valid_json_response(self):
        expected = {"workflow_id": "test-workflow", "stages": ["research"]}
        self.set_response(json.dumps(expected))

        result = self.generator(
            "Create a profitable research business", {}, 1
        )

        self.assertEqual(result, expected)
        self.client.chat.completions.create.assert_called_once()

    def test_sends_expected_model_and_json_mode(self):
        self.set_response('{"workflow_id": "test"}')

        self.generator("Create a business", {"budget": "low"}, 1)

        kwargs = self.client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], NVIDIAPlanGenerator.DEFAULT_MODEL)
        self.assertEqual(
            kwargs["response_format"], {"type": "json_object"}
        )
        self.assertEqual(kwargs["temperature"], 0.2)
        self.assertEqual(kwargs["max_tokens"], 12000)

    def test_prompt_includes_objective_and_constraints(self):
        self.set_response('{"workflow_id": "test"}')

        self.generator(
            "Build a profitable service",
            {"currency": "INR"},
            1,
        )

        messages = (
            self.client.chat.completions.create.call_args.kwargs["messages"]
        )
        prompt = messages[1]["content"]
        self.assertIn("Build a profitable service", prompt)
        self.assertIn("INR", prompt)

    def test_rejects_invalid_json(self):
        self.set_response("not-json")

        with self.assertRaises(NVIDIAPlanGeneratorError):
            self.generator("Create a business", {}, 1)

    def test_rejects_non_object_json(self):
        self.set_response('["not", "an", "object"]')

        with self.assertRaises(NVIDIAPlanGeneratorError):
            self.generator("Create a business", {}, 1)

    def test_rejects_empty_response(self):
        self.set_response(" ")

        with self.assertRaises(NVIDIAPlanGeneratorError):
            self.generator("Create a business", {}, 1)

    def test_rejects_invalid_attempt(self):
        with self.assertRaises(NVIDIAPlanGeneratorError):
            self.generator("Create a business", {}, 3)

        self.client.chat.completions.create.assert_not_called()

    def test_rejects_invalid_constraints(self):
        with self.assertRaises(NVIDIAPlanGeneratorError):
            self.generator("Create a business", [], 1)

        self.client.chat.completions.create.assert_not_called()

    def test_missing_environment_key_is_rejected(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(NVIDIAPlanGeneratorError):
                NVIDIAPlanGenerator(api_key=None)

    def test_api_error_does_not_expose_error_details(self):
        self.client.chat.completions.create.side_effect = RuntimeError(
            "private provider diagnostic"
        )

        with self.assertRaises(NVIDIAPlanGeneratorError) as caught:
            self.generator("Create a business", {}, 1)

        self.assertNotIn(
            "private provider diagnostic", str(caught.exception)
        )
        self.assertIn("RuntimeError", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
