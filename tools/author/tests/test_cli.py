"""CLI smoke test: init -> analyze -> approve -> review -> export -> verify."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from author.cli import main  # noqa: E402
from author.fixtures import generate_fixtures  # noqa: E402
from author.sessions import Session  # noqa: E402


def _run(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def test_authoring_loop(self):
        with tempfile.TemporaryDirectory() as temp:
            root = os.path.join(temp, "fixtures")
            generate_fixtures(root)
            single = os.path.join(temp, "single")
            os.makedirs(single)
            shutil.copyfile(
                os.path.join(root, "static_prop", "crate.nif"),
                os.path.join(single, "crate.nif"))
            session = os.path.join(temp, "session")

            code, out, err = _run(["init", session, single,
                                   "--max-candidates", "1"])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["assets"], 1)

            code, out, err = _run(["status", session])
            self.assertEqual(code, 0, err)
            asset_id = json.loads(out)["jobs"][0]["asset_id"]

            code, out, err = _run(["analyze", session, "--no-ai",
                                   "--limit", "1"])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["processed"], 1)

            code, out, err = _run(["approve", session, asset_id,
                                   "--actor", "test"])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["status"], "approved")

            review_out = os.path.join(temp, "review")
            code, out, err = _run(["review", session, "--out", review_out])
            self.assertEqual(code, 0, err)
            self.assertTrue(os.path.isfile(
                os.path.join(review_out, "index.html")))

            pack = os.path.join(temp, "pack")
            code, out, err = _run(["export-recipes", session, "--out", pack,
                                   "--name", "cli-pack", "--version", "1"])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["status"], "passed")

            code, out, err = _run(["verify", pack])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["status"], "passed")

            loaded = Session(session)
            self.assertEqual(loaded.job(asset_id)["status"], "approved")


if __name__ == "__main__":
    unittest.main()
