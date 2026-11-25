"""Agent-loop contracts: real tools, bounded budget, images and review."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.errors import Conflict, ValidationError  # noqa: E402
from studio.providers.base import (AgentMessage, ModelResponse,  # noqa: E402
                                   ToolCall, normalize_usage)
from studio.providers.mock import ScriptedProvider, iterative_policy  # noqa: E402

import helpers  # noqa: E402


def _budget(**overrides):
    value = {
        "max_steps": 8, "max_tool_calls": 12, "max_candidates": 3,
        "max_requests": 8, "max_tokens": 50_000, "max_output_tokens": 500,
        "max_images": 8, "max_wall_seconds": 300,
    }
    value.update(overrides)
    return value


class AgentLoopTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.project = helpers.make_project(self.temp.name)
        self.addCleanup(self._close)
        self.project.secrets.set("openai", "sk-agent-test")
        self.holder = {}

    def _close(self):
        try:
            self.project.close()
        except Exception:  # noqa: BLE001
            pass

    def _install(self, policy):
        def factory(profile):
            provider = ScriptedProvider(profile, policy)
            self.holder["provider"] = provider
            return provider
        self.project.agent_loop.provider_factory = factory

    def _create(self, **overrides):
        payload = {
            "goal": "reduce triangles while keeping the silhouette",
            "consent": True,
            "images_consent": True,
            "provider": "openai",
            "model": "mock-vision-1",
            "budget": _budget(),
        }
        payload.update(overrides)
        return self.project.agent_loop.create_run(payload)

    def _wait(self, agent_run_id):
        self.assertTrue(helpers.wait(self.project, 180))
        return self.project.agent_loop.detail(agent_run_id)

    def test_two_iterations_depend_on_measured_evidence(self):
        self._install(iterative_policy)
        run = self._create()
        detail = self._wait(run["id"])
        self.assertEqual(detail["state"], "waiting_user")
        self.assertTrue(detail["mock"])
        self.assertEqual(detail["stop_reason"], "proposed_result")
        tools = [call["tool"] for call in detail["tool_calls"]]
        self.assertEqual(tools.count("build_candidate"), 2)
        self.assertIn("inspect_asset", tools)
        self.assertIn("propose_result", tools)
        self.assertEqual(len(detail["candidates"]), 2)
        for candidate in detail["candidates"]:
            self.assertEqual(candidate["validation"]["status"], "passed")
            self.assertEqual(candidate["evidence"], "built")
        proposal = detail["proposals"][0]
        self.assertEqual(proposal["decision"], "select_candidate")
        selected = next(candidate for candidate in detail["candidates"]
                        if candidate["id"] == proposal["candidate_id"])
        other = next(candidate for candidate in detail["candidates"]
                     if candidate["id"] != proposal["candidate_id"])
        self.assertGreaterEqual(
            selected["metrics"]["triangle_reduction"],
            other["metrics"]["triangle_reduction"])
        # The provider actually received image payloads, and the ledger counts
        # them.  A text-only call would not satisfy this test.
        self.assertTrue(any(call["images"] > 0
                            for call in self.holder["provider"].calls))
        self.assertGreater(detail["usage"]["images"], 0)
        self.assertEqual(detail["usage"]["cost_status"], "unknown")
        # A proposal is not an approval.
        self.assertEqual(selected["review"]["status"], "pending")
        with self.assertRaises(Conflict):
            self.project.builds.export(selected["id"])
        for table, column in (
                ("agent_runs", "profile_json"),
                ("agent_runs", "summary_json"),
                ("agent_steps", "output_json"),
                ("agent_tool_calls", "result_json"),
                ("agent_tool_calls", "error"),
                ("agent_events", "payload_json"),
                ("provider_usage", "error")):
            for row in self.project.db.query(
                    f"SELECT {column} AS value FROM {table}"):
                self.assertNotIn("sk-agent-test", str(row["value"] or ""))

    def test_approved_agent_candidate_exports_and_verifies(self):
        self._install(iterative_policy)
        run = self._create()
        detail = self._wait(run["id"])
        proposal = detail["proposals"][0]
        candidate = next(candidate for candidate in detail["candidates"]
                         if candidate["id"] == proposal["candidate_id"])
        source_before = candidate["validation"]["source_sha256"]
        self.project.candidates.decide(candidate["id"], "approve",
                                       actor="test-user")
        export = self.project.builds.export(candidate["id"])
        self.assertTrue(helpers.wait(self.project, 180))
        export = self.project.builds.get(export["id"])
        self.assertEqual(export["state"], "ready")
        self.assertEqual(export["verify"]["status"], "passed")
        self.assertEqual(export["manifest"]["source"]["sha256"], source_before)
        self.assertEqual(export["manifest"]["checks"]["status"], "passed")

    def test_images_are_not_sent_without_consent(self):
        self._install(iterative_policy)
        run = self._create(images_consent=False)
        detail = self._wait(run["id"])
        self.assertEqual(detail["state"], "waiting_user")
        self.assertEqual(detail["usage"]["images"], 0)
        for call in self.holder["provider"].calls:
            self.assertEqual(call["images"], 0)

    def test_invalid_and_repeated_actions_are_rejected(self):
        def policy(messages, tools, index):
            if index == 0:
                return ModelResponse(
                    tool_calls=[ToolCall("bad", "build_candidate",
                                         {"ratio": 9.0})],
                    usage=normalize_usage({"input_tokens": 1,
                                           "output_tokens": 1}))
            if index == 1:
                return ModelResponse(
                    tool_calls=[ToolCall("bad2", "build_candidate",
                                         {"ratio": 9.0})],
                    usage=normalize_usage({"input_tokens": 1,
                                           "output_tokens": 1}))
            return ModelResponse(
                tool_calls=[ToolCall("stop", "propose_result", {
                    "decision": "preserve",
                    "explanation": "the requested action was invalid",
                })],
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create()
        detail = self._wait(run["id"])
        rejected = [call for call in detail["tool_calls"]
                    if call["state"] == "rejected"]
        self.assertGreaterEqual(len(rejected), 2)
        self.assertEqual(detail["proposals"][0]["decision"], "preserve")

    def test_tool_call_budget_stops_the_loop(self):
        def policy(messages, tools, index):
            return ModelResponse(
                tool_calls=[ToolCall(f"c{index}", "inspect_asset", {})],
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create(budget=_budget(max_tool_calls=1, max_steps=5))
        detail = self._wait(run["id"])
        self.assertEqual(detail["stop_reason"], "tool_budget")
        self.assertEqual(len(detail["tool_calls"]), 1)

    def test_cancel_during_a_model_call_stores_no_proposal(self):
        entered = threading.Event()
        release = threading.Event()

        def policy(messages, tools, index):
            entered.set()
            release.wait(30)
            return ModelResponse(
                tool_calls=[ToolCall("stop", "propose_result", {
                    "decision": "preserve", "explanation": "late",
                })],
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create()
        self.assertTrue(entered.wait(30))
        self.project.agent_loop.cancel(run["id"])
        release.set()
        self.assertTrue(helpers.wait(self.project, 60))
        detail = self.project.agent_loop.detail(run["id"])
        self.assertEqual(detail["state"], "cancelled")
        self.assertEqual(detail["proposals"], [])

    def test_consent_and_capability_are_required(self):
        with self.assertRaises(ValidationError):
            self._create(consent=False)
        with self.assertRaises(Exception):
            self._create(images_consent=True, capabilities={
                "images": False, "tool_calls": True})

    def test_json_action_protocol_for_models_without_native_tools(self):
        def policy(messages, tools, index):
            if index == 0:
                return ModelResponse(text=json.dumps({
                    "action": "inspect_asset", "arguments": {}}),
                    usage=normalize_usage({"input_tokens": 1,
                                           "output_tokens": 1}))
            return ModelResponse(text=json.dumps({
                "action": "propose_result",
                "arguments": {"decision": "preserve",
                              "explanation": "inspection only"}}),
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create(
            capabilities={"images": False, "tool_calls": False,
                          "source": "user-declared"},
            images_consent=False, json_actions_consent=True)
        detail = self._wait(run["id"])
        self.assertEqual(detail["state"], "waiting_user")
        tools = [call["tool"] for call in detail["tool_calls"]]
        self.assertIn("inspect_asset", tools)
        self.assertIn("propose_result", tools)
        self.assertEqual(detail["proposals"][0]["decision"], "preserve")
        self.assertFalse(detail["capabilities"]["tool_calls"])

    def test_agent_run_idempotency(self):
        self._install(iterative_policy)
        first = self.project.agent_loop.create_run({
            "goal": "reduce triangles", "consent": True,
            "images_consent": True, "provider": "openai",
            "model": "mock-vision-1", "budget": _budget(),
        }, idempotency_key="same-agent-request")
        second = self.project.agent_loop.create_run({
            "goal": "reduce triangles", "consent": True,
            "images_consent": True, "provider": "openai",
            "model": "mock-vision-1", "budget": _budget(),
        }, idempotency_key="same-agent-request")
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(helpers.wait(self.project, 180))

    def test_rate_limit_is_retried_once_with_retry_after(self):
        from studio.providers.base import ProviderRateLimited
        calls = {"n": 0}

        def policy(messages, tools, index):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ProviderRateLimited("slow down", retryable=True,
                                          retry_after=0.01)
            return ModelResponse(
                tool_calls=[ToolCall("stop", "propose_result", {
                    "decision": "preserve", "explanation": "done",
                })],
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create()
        detail = self._wait(run["id"])
        self.assertEqual(calls["n"], 2)
        self.assertEqual(detail["state"], "waiting_user")
        self.assertEqual(detail["usage"]["requests"], 1)

    def test_unknown_outcome_is_not_retried(self):
        from studio.providers.base import ProviderUnavailable
        calls = {"n": 0}

        def policy(messages, tools, index):
            calls["n"] += 1
            raise ProviderUnavailable("timeout", retryable=True,
                                      usage_unknown=True)

        self._install(policy)
        run = self._create()
        detail = self._wait(run["id"])
        self.assertEqual(calls["n"], 1)
        self.assertEqual(detail["state"], "failed")
        self.assertEqual(detail["usage"]["states"].get("unknown"), 1)

    def test_pause_and_resume(self):
        entered = threading.Event()
        release = threading.Event()

        def policy(messages, tools, index):
            if index == 0:
                entered.set()
                release.wait(30)
                return ModelResponse(
                    tool_calls=[ToolCall("inspect", "inspect_asset", {})],
                    usage=normalize_usage({"input_tokens": 1,
                                           "output_tokens": 1}))
            return ModelResponse(
                tool_calls=[ToolCall("stop", "propose_result", {
                    "decision": "preserve", "explanation": "paused then done",
                })],
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create()
        self.assertTrue(entered.wait(30))
        self.project.agent_loop.pause(run["id"])
        self.assertEqual(
            self.project.agent_loop.detail(run["id"])["state"], "paused")
        release.set()
        time.sleep(0.8)
        self.assertEqual(
            self.project.agent_loop.detail(run["id"])["state"], "paused")
        self.project.agent_loop.resume(run["id"])
        detail = self._wait(run["id"])
        self.assertEqual(detail["state"], "waiting_user")

    def test_context_is_compacted_without_hidden_reasoning(self):
        from studio.services.agent_loop import _compact_messages
        messages = [
            AgentMessage(role="system", text="rules"),
            AgentMessage(role="user", text="goal"),
        ]
        messages += [
            AgentMessage(role="tool", text="x" * 5000,
                         tool_call_id=f"c{i}")
            for i in range(50)
        ]
        compacted, flag = _compact_messages(messages, max_chars=10_000)
        self.assertTrue(flag)
        self.assertLessEqual(len(compacted), 22)
        self.assertTrue(all(len(message.text) <= 4000
                            for message in compacted))

    def test_unknown_tool_is_rejected(self):
        def policy(messages, tools, index):
            if index == 0:
                return ModelResponse(
                    tool_calls=[ToolCall("x", "shell", {"cmd": "whoami"})],
                    usage=normalize_usage({"input_tokens": 1,
                                           "output_tokens": 1}))
            return ModelResponse(
                tool_calls=[ToolCall("stop", "propose_result", {
                    "decision": "preserve",
                    "explanation": "the tool was not allowlisted",
                })],
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create()
        detail = self._wait(run["id"])
        rejected = [call for call in detail["tool_calls"]
                    if call["state"] == "rejected"]
        self.assertTrue(rejected)
        self.assertEqual(rejected[0]["tool"], "shell")
        self.assertIn("not allowlisted", rejected[0]["error"])
        self.assertFalse(any(call["tool"] == "shell"
                             and call["state"] == "completed"
                             for call in detail["tool_calls"]))

    def test_source_drift_is_detected(self):
        entered = threading.Event()
        release = threading.Event()

        def policy(messages, tools, index):
            if index == 0:
                entered.set()
                release.wait(30)
                return ModelResponse(
                    tool_calls=[ToolCall("inspect", "inspect_asset", {})],
                    usage=normalize_usage({"input_tokens": 1,
                                           "output_tokens": 1}))
            return ModelResponse(
                tool_calls=[ToolCall("stop", "propose_result", {
                    "decision": "preserve",
                    "explanation": "the source changed during the run",
                })],
                usage=normalize_usage({"input_tokens": 1,
                                       "output_tokens": 1}))

        self._install(policy)
        run = self._create()
        self.assertTrue(entered.wait(30))
        helpers.nif_helpers.write_nif(
            self.project.source_path,
            mesh=helpers.nif_helpers.make_grid(n=4))
        release.set()
        detail = self._wait(run["id"])
        failed = [call for call in detail["tool_calls"]
                  if call["state"] == "failed"]
        self.assertTrue(any("source changed" in (call["error"] or "")
                            for call in failed))

    def test_asset_pack_is_not_silently_treated_as_one_asset(self):
        source = helpers.make_nif(os.path.join(self.temp.name, "pack"))
        data = os.path.dirname(source)
        pack = self.project.__class__.create(
            os.path.join(self.temp.name, "pack-project"), name="Pack",
            kind="asset_pack", sources={"data": data},
            inline_workers=True, secrets=self.project.secrets)
        try:
            with self.assertRaises(Exception):
                pack.agent_loop.create_run({
                    "goal": "optimise the pack", "consent": True,
                    "provider": "openai", "model": "mock",
                })
        finally:
            pack.close()


if __name__ == "__main__":
    unittest.main()
