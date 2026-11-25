"""Native adapter request/response fixtures (no live provider)."""

from __future__ import annotations

import json
import os
import sys
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.providers.anthropic import AnthropicMessagesProvider  # noqa: E402
from studio.providers.base import (AgentMessage, ConnectionProfile,  # noqa: E402
                                   ImagePart, ModelCapabilities, ToolCall,
                                   ToolSpec)
from studio.providers.compatible import OpenAICompatibleProvider  # noqa: E402
from studio.providers.openai import OpenAIResponsesProvider  # noqa: E402


def _profile(protocol, base_url, *, images=True, tools=True):
    return ConnectionProfile(
        id="conn_test", provider="test", protocol=protocol,
        base_url=base_url, auth_kind="api_key", model="test-model",
        capabilities=ModelCapabilities(
            images=images, tool_calls=tools, structured_output=True,
            source="test"))


def _messages():
    return [
        AgentMessage(role="system", text="system rules"),
        AgentMessage(role="user", text="goal", images=[
            ImagePart(artifact_id="art_1", media_type="image/png",
                      data="cG5n")]),
        AgentMessage(role="assistant", text="", tool_calls=[
            ToolCall(id="call_1", name="inspect_asset", arguments={})]),
        AgentMessage(role="tool", tool_call_id="call_1", name="inspect_asset",
                     text='{"ok":true}'),
    ]


TOOLS = [ToolSpec("inspect_asset", "inspect", {
    "type": "object", "properties": {}, "additionalProperties": False})]


class AdapterFixtureTests(unittest.TestCase):
    def test_openai_responses_tools_and_images(self):
        captured = {}

        def transport(url, headers, body, timeout, max_bytes):
            captured["url"] = url
            captured["headers"] = headers
            captured["body"] = json.loads(body)
            return {"status": 200, "headers": {"x-request-id": "req_1"},
                    "body": json.dumps({
                        "status": "completed",
                        "output": [
                            {"type": "message", "content": [
                                {"type": "output_text", "text": "working"}]},
                            {"type": "function_call", "call_id": "call_2",
                             "name": "inspect_asset", "arguments": "{}"},
                        ],
                        "usage": {"input_tokens": 10, "output_tokens": 4,
                                  "total_tokens": 14},
                    }).encode()}

        provider = OpenAIResponsesProvider(
            _profile("responses", "https://example.test/v1/responses"),
            transport=transport)
        response = provider.generate(_messages(), TOOLS,
                                     max_output_tokens=100,
                                     api_key="sk-secret")
        body = captured["body"]
        self.assertEqual(body["tools"][0]["type"], "function")
        self.assertTrue(body["tools"][0]["strict"])
        self.assertEqual(body["input"][0]["role"], "system")
        image_items = [item for item in body["input"]
                       if isinstance(item.get("content"), list)
                       and any(part.get("type") == "input_image"
                               for part in item["content"])]
        self.assertTrue(image_items)
        self.assertTrue(any(item.get("type") == "function_call_output"
                            for item in body["input"]))
        self.assertEqual(response.tool_calls[0].name, "inspect_asset")
        self.assertEqual(response.usage["total_tokens"], 14)
        self.assertNotIn("sk-secret", json.dumps(body))

    def test_anthropic_messages_tools_and_images(self):
        captured = {}

        def transport(url, headers, body, timeout, max_bytes):
            captured["url"] = url
            captured["headers"] = headers
            captured["body"] = json.loads(body)
            return {"status": 200, "headers": {"request-id": "req_2"},
                    "body": json.dumps({
                        "content": [
                            {"type": "text", "text": "working"},
                            {"type": "tool_use", "id": "toolu_1",
                             "name": "inspect_asset", "input": {}},
                        ],
                        "stop_reason": "tool_use",
                        "usage": {"input_tokens": 12, "output_tokens": 5},
                    }).encode()}

        provider = AnthropicMessagesProvider(
            _profile("messages", "https://example.test/v1/messages"),
            transport=transport)
        response = provider.generate(_messages(), TOOLS,
                                     max_output_tokens=100,
                                     api_key="sk-secret")
        body = captured["body"]
        self.assertEqual(body["system"], "system rules")
        self.assertEqual(body["tools"][0]["input_schema"]["type"], "object")
        user_blocks = body["messages"][0]["content"]
        self.assertTrue(any(block.get("type") == "image"
                            for block in user_blocks))
        self.assertEqual(captured["headers"]["x-api-key"], "sk-secret")
        self.assertNotIn("Authorization", captured["headers"])
        self.assertEqual(response.tool_calls[0].id, "toolu_1")
        self.assertEqual(response.usage["input_tokens"], 12)

    def test_openai_compatible_chat_tools_and_images(self):
        captured = {}

        def transport(url, headers, body, timeout, max_bytes):
            captured["url"] = url
            captured["body"] = json.loads(body)
            return {"status": 200, "headers": {},
                    "body": json.dumps({
                        "choices": [{"finish_reason": "tool_calls",
                                     "message": {
                                         "content": "working",
                                         "tool_calls": [{
                                             "id": "call_3",
                                             "type": "function",
                                             "function": {
                                                 "name": "inspect_asset",
                                                 "arguments": "{}",
                                             },
                                         }],
                                     }}],
                        "usage": {"prompt_tokens": 9,
                                  "completion_tokens": 3,
                                  "total_tokens": 12},
                    }).encode()}

        provider = OpenAICompatibleProvider(
            _profile("chat_completions",
                     "https://example.test/v1/chat/completions"),
            transport=transport)
        response = provider.generate(_messages(), TOOLS,
                                     max_output_tokens=100,
                                     api_key="sk-secret")
        body = captured["body"]
        self.assertEqual(body["tools"][0]["function"]["name"],
                         "inspect_asset")
        user = next(message for message in body["messages"]
                    if message["role"] == "user"
                    and isinstance(message.get("content"), list))
        self.assertTrue(any(part.get("type") == "image_url"
                            for part in user["content"]))
        self.assertEqual(response.tool_calls[0].id, "call_3")
        self.assertEqual(response.usage["total_tokens"], 12)

    def test_missing_model_list_still_allows_manual_id(self):
        provider = OpenAICompatibleProvider(
            _profile("chat_completions",
                     "https://example.test/v1/chat/completions"),
            transport=lambda *args: {"status": 404, "headers": {},
                                     "body": b"{}"})
        result = provider.test_credentials(None)
        self.assertTrue(result["ok"])
        self.assertFalse(result["listed"])
        self.assertIn("manual", result["note"])

    def test_unsupported_capability_is_not_silently_downgraded(self):
        from studio.providers.base import ProviderError
        provider = OpenAIResponsesProvider(
            _profile("responses", "https://example.test/v1/responses",
                     images=False, tools=False),
            transport=lambda *args: {"status": 200, "headers": {},
                                     "body": b"{}"})
        with self.assertRaises(ProviderError):
            provider.generate(_messages(), TOOLS, max_output_tokens=10,
                              api_key="sk")


if __name__ == "__main__":
    unittest.main()
