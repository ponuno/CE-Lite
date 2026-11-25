"""CLI smoke tests: the CLI calls the same services as the API."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.cli import main  # noqa: E402

import helpers  # noqa: E402


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.project = helpers.make_project(self.temp.name)
        self.root = self.project.root
        self.project.close()

    def test_connection_lifecycle(self):
        code, out, _err = _run([
            "connection", "add", self.root, "--provider", "openai",
            "--model", "mock-model", "--images", "--tools",
        ])
        self.assertEqual(code, 0)
        connection = json.loads(out)
        self.assertTrue(connection["capabilities"]["images"])
        self.assertTrue(connection["capabilities"]["tool_calls"])
        self.assertFalse(connection["configured"])

        code, out, _err = _run(["connection", "list", self.root])
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)["connections"]), 1)

        code, _out, _err = _run([
            "connection", "delete", self.root, connection["id"],
        ])
        self.assertEqual(code, 0)
        code, out, _err = _run(["connection", "list", self.root])
        self.assertEqual(json.loads(out)["connections"], [])

    def test_capabilities_are_bounded(self):
        code, out, _err = _run(["capabilities"])
        self.assertEqual(code, 0)
        value = json.loads(out)
        self.assertEqual(value["ai"]["mode"], "bounded-agent")
        self.assertFalse(value["ai"]["auto_approval"])
        self.assertFalse(value["ai"]["export_by_ai"])
        self.assertIn("build_candidate", value["ai"]["tools"])

    def test_unknown_agent_is_a_clean_error(self):
        code, _out, err = _run([
            "agent", "status", self.root, "agent_missing",
        ])
        self.assertEqual(code, 2)
        self.assertIn("not found", err)


if __name__ == "__main__":
    unittest.main()
