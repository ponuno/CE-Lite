"""Packaged agent smoke test: run AI-2 from the frozen distribution.

The test starts a local OpenAI-compatible endpoint that returns scripted tool
calls, then drives the packaged ``CELiteStudio.exe --studio-cli`` through a real
agent run, approval, export and verification.  The provider is local and the
run is marked non-mock; no external account or paid request is used.

    py -3.13 tools/studio/tests/packaged_agent_smoke.py ^
        --exe dist/studio/CELiteStudio/CELiteStudio.exe ^
        --workdir %TEMP%\\celite-agent-smoke
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import helpers  # noqa: E402


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def _dds(color) -> bytes:
    width = height = 2
    header = bytearray(124)
    struct.pack_into("<I", header, 0, 124)
    struct.pack_into("<I", header, 4, 0x1007)
    struct.pack_into("<I", header, 8, height)
    struct.pack_into("<I", header, 12, width)
    struct.pack_into("<I", header, 16, width * 4)
    struct.pack_into("<I", header, 72, 32)
    struct.pack_into("<I", header, 76, 0x41)
    struct.pack_into("<I", header, 84, 32)
    struct.pack_into("<I", header, 88, 0x00FF0000)
    struct.pack_into("<I", header, 92, 0x0000FF00)
    struct.pack_into("<I", header, 96, 0x000000FF)
    struct.pack_into("<I", header, 100, 0xFF000000)
    r, g, b, a = color
    return b"DDS " + bytes(header) + bytes([b, g, r, a]) * (width * height)


class _Provider(BaseHTTPRequestHandler):
    calls = 0
    images_seen = 0
    conversations: dict[str, list[dict]] = {}

    def log_message(self, *_args):
        return

    def do_POST(self):
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        messages = body.get("messages") or []
        type(self).calls += 1
        for message in messages:
            content = message.get("content")
            if isinstance(content, list) and any(
                    part.get("type") == "image_url" for part in content
                    if isinstance(part, dict)):
                type(self).images_seen += 1
        tool_messages = [message for message in messages
                         if message.get("role") == "tool"]
        last = tool_messages[-1] if tool_messages else None
        call = self._next_call(messages, last)
        payload = {
            "choices": [{
                "finish_reason": "tool_calls" if call else "stop",
                "message": {
                    "content": "" if call else "done",
                    "tool_calls": ([{
                        "id": f"call_{type(self).calls}",
                        "type": "function",
                        "function": {
                            "name": call[0],
                            "arguments": json.dumps(call[1]),
                        },
                    }] if call else []),
                },
            }],
            "usage": {"prompt_tokens": 20, "completion_tokens": 8,
                      "total_tokens": 28},
        }
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _next_call(self, messages, last):
        key = "default"
        for message in messages:
            if message.get("role") == "user" and isinstance(
                    message.get("content"), str):
                key = hashlib.sha256(
                    message["content"].encode("utf-8")).hexdigest()[:16]
                break
        builds = type(self).conversations.setdefault(key, [])
        if last is None:
            return ("inspect_asset", {})
        try:
            value = json.loads(last.get("content") or "{}")
        except json.JSONDecodeError:
            return ("propose_result", {
                "decision": "preserve",
                "explanation": "the tool result was not readable"})
        tool = value.get("tool")
        result = value.get("result") or {}
        if tool == "inspect_asset":
            return ("build_candidate", {"ratio": 0.6, "weight_scale": 1.0,
                                        "reason": "first experiment"})
        if tool == "build_candidate":
            candidate = result.get("candidate") or {}
            if candidate.get("id"):
                builds.append(candidate)
            if len(builds) == 1:
                return ("build_candidate", {
                    "ratio": 0.4, "weight_scale": 1.0,
                    "reason": "the first reduction was below the goal"})
            passed = [item for item in builds
                      if (item.get("validation") or {}).get("status")
                      == "passed"]
            if not passed:
                return ("propose_result", {
                    "decision": "preserve",
                    "explanation": "no candidate passed checks"})
            best = max(passed, key=lambda item: float(
                (item.get("metrics") or {}).get("triangle_reduction") or 0.0))
            return ("propose_result", {
                "decision": "select_candidate",
                "candidate_id": best.get("id"),
                "explanation": "selected the passing candidate with the "
                               "larger measured reduction"})
        return ("propose_result", {
            "decision": "preserve",
            "explanation": "stopping after the proposal"})


def _run(exe: str, args: list[str], *, stdin: str | None = None,
         env: dict | None = None):
    command = [exe, "--studio-cli", *args]
    result = subprocess.run(
        command, input=stdin, text=True, capture_output=True, timeout=600,
        env=env)
    if result.returncode != 0:
        raise SystemExit(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
    return result.stdout


def _add_connection(exe: str, root: str, port: int, env: dict) -> str:
    connection = json.loads(_run(exe, [
        "connection", "add", root,
        "--provider", "openai_compatible",
        "--base-url", f"http://127.0.0.1:{port}/v1/chat/completions",
        "--model", "local-scripted",
        "--images", "--tools", "--allow-http-local",
        "--persist", "--key-stdin",
    ], stdin="sk-local-smoke\n", env=env))
    return connection["id"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True)
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--mode", choices=("single", "pack"), default="single")
    args = parser.parse_args(argv)
    exe = os.path.abspath(args.exe)
    if not os.path.isfile(exe):
        raise SystemExit(f"executable not found: {exe}")
    if args.workdir:
        work = os.path.abspath(args.workdir)
        if os.path.isdir(work):
            shutil.rmtree(work)
        os.makedirs(work)
        cleanup = None
    else:
        cleanup = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        work = cleanup.name
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Provider)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    started = time.time()
    env = {**os.environ,
           "LOCALAPPDATA": os.path.join(work, "localappdata")}
    try:
        root = os.path.join(work, "project")
        source_hashes = {}
        if args.mode == "single":
            source = helpers.make_nif(os.path.join(work, "source"),
                                      "agent.nif")
            source_hashes[source] = sha256(source)
            _run(exe, ["init", root, "--source", source, "--name",
                       "Packaged agent"], env=env)
        else:
            data = os.path.join(work, "Game", "Data")
            mod = os.path.join(work, "mods", "A")
            loose = helpers.make_nif(os.path.join(data, "meshes"),
                                     "loose.nif",
                                     texture="textures/loose.dds")
            _write(os.path.join(data, "textures", "loose.dds"),
                   _dds((20, 40, 60, 255)))
            bsa_nif = helpers.nif_helpers.make_nif(texture="textures/bsa.dds")
            helpers.nif_helpers.write_bsa(
                os.path.join(data, "test.bsa"), {
                    "meshes/from_bsa.nif": bsa_nif,
                    "textures/bsa.dds": _dds((255, 0, 0, 255)),
                })
            _write(os.path.join(mod, "textures", "bsa.dds"),
                   _dds((0, 255, 0, 255)))
            source_hashes[loose] = sha256(loose)
            source_hashes[os.path.join(data, "test.bsa")] = sha256(
                os.path.join(data, "test.bsa"))
            source_hashes[os.path.join(mod, "textures", "bsa.dds")] = sha256(
                os.path.join(mod, "textures", "bsa.dds"))
            _run(exe, ["init", root, "--kind", "asset_pack",
                       "--data", data, "--mod", mod, "--include-bsa",
                       "--name", "Packaged pack agent"], env=env)
        connection_id = _add_connection(
            exe, root, server.server_address[1], env)
        if args.mode == "single":
            detail = json.loads(_run(exe, [
                "agent", "run", root,
                "--goal", "reduce triangles while keeping the silhouette",
                "--connection", connection_id,
                "--images-consent",
                "--steps", "8", "--tool-calls", "12", "--candidates", "3",
                "--images", "8", "--requests", "8", "--tokens", "50000",
                "--output-tokens", "500", "--timeout", "300",
            ], env=env))
        else:
            detail = json.loads(_run(exe, [
                "agent", "pack", root,
                "--goal", "reduce triangles for both selected buildings",
                "--connection", connection_id,
                "--images-consent",
                "--asset", "meshes/loose.nif",
                "--asset", "meshes/from_bsa.nif",
                "--asset-limit", "8",
                "--steps", "8", "--tool-calls", "24", "--candidates", "3",
                "--images", "16", "--requests", "16", "--tokens", "100000",
                "--output-tokens", "500", "--timeout", "600",
            ], env=env))
        if detail["state"] != "waiting_user":
            raise SystemExit(f"agent state: {detail['state']} "
                             f"{detail.get('stop_reason')}")
        if not detail["proposals"]:
            raise SystemExit("the agent produced no proposal")
        if detail["mock"]:
            raise SystemExit("the local provider run was marked mock")
        if _Provider.images_seen == 0:
            raise SystemExit("the packaged agent sent no images")
        if args.mode == "pack":
            if len(detail["children"]) != 2:
                raise SystemExit("the batch agent did not process two assets")
            if len(detail["proposals"]) != 2:
                raise SystemExit("the batch agent did not propose per asset")
        for proposal in detail["proposals"]:
            _run(exe, ["decide", root, proposal["candidate_id"], "approve",
                       "--actor", "packaged-agent-smoke"], env=env)
        if args.mode == "pack":
            export = json.loads(_run(exe, [
                "export-pack", root, "--run", detail["run_id"],
                "--wait", "--timeout", "300",
            ], env=env))
        else:
            export = json.loads(_run(exe, [
                "export", root, detail["proposals"][0]["candidate_id"],
                "--wait", "--timeout", "300",
            ], env=env))
        if export["state"] != "ready":
            raise SystemExit(f"export state: {export['state']}")
        verified = json.loads(_run(exe, ["verify", root, export["id"],
                                         "--wait", "--timeout", "300"],
                                    env=env))
        verify = verified.get("verify") or {}
        if verify.get("status") != "passed":
            raise SystemExit(f"verification failed: {verify}")
        for path, digest in source_hashes.items():
            if sha256(path) != digest:
                raise SystemExit(f"source bytes changed: {path}")
        result = {
            "ok": True,
            "mode": args.mode,
            "exe": exe,
            "agent_run_id": detail["id"],
            "state": detail["state"],
            "mock": detail["mock"],
            "provider_calls": _Provider.calls,
            "images_seen": _Provider.images_seen,
            "tool_calls": [call["tool"] for call in detail["tool_calls"]],
            "children": len(detail.get("children") or []),
            "candidates": [
                {"label": item["label"],
                 "virtual_path": item.get("virtual_path"),
                 "texture_support": item.get("texture_support"),
                 "triangle_reduction": item["metrics"]["triangle_reduction"],
                 "checks": item["validation"]["status"]}
                for item in detail["candidates"]],
            "export_id": export["id"],
            "output_sha256": (export.get("manifest") or {}).get(
                "output", {}).get("sha256"),
            "assets": len((export.get("manifest") or {}).get("assets") or []),
            "source_unchanged": True,
            "verify": verify.get("status"),
            "elapsed_s": round(time.time() - started, 2),
        }
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    finally:
        server.shutdown()
        server.server_close()
        if cleanup is not None:
            cleanup.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
