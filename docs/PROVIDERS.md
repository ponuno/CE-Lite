# Provider and auth matrix

Status: **AI-0/AI-1 research and adapter contracts**, 2026-11-13.
This document describes what the current build actually implements.  A provider
entry in the UI is not a claim that a live account was exercised.

Legend:

* **implemented** — an adapter exists and is covered by request/response
  fixtures;
* **mock-tested** — the adapter is exercised with a local HTTP fixture or a
  scripted provider, not a paid live account;
* **live-tested** — a real account was used with an explicit budget.  Nothing
  in this build is marked live-tested yet;
* **blocked** — a documented integration path is not available, or requires
  registration/approval that this build does not have.

## 1. Connection matrix

| Family / preset | Protocol | Auth | Implemented | Live | Text | Images | Tools | Streaming | Billing / quota notes |
|---|---|---|---|---|---|---|---|---|---|
| OpenAI | Responses API | API key | Yes | Not tested | Yes | Yes | Yes | Adapter accepts non-streamed responses; no token stream yet | Usage-based API billing. A dollar cap is not claimed. |
| OpenAI ChatGPT plan | Sign in with ChatGPT | OAuth / client registration | No | Blocked | — | — | — | — | Requires a registered Sign in with ChatGPT client and open-source app review. Not an API key. |
| Anthropic | Messages API | API key (`x-api-key`) | Yes | Not tested | Yes | Yes | Yes | Non-streamed | Usage-based API billing. |
| Anthropic claude.ai plan | Agent SDK / subscription login | OAuth / approval | No | Blocked | — | — | — | — | Anthropic's Agent SDK documentation requires prior approval to provide claude.ai login/rate limits to a third-party product. API key is the fallback. |
| OpenAI-compatible | Chat Completions | API key or none | Yes | Not tested | Yes | Declared | Declared | Non-streamed | Depends on the endpoint operator. Capabilities are never inferred from a model name. |
| Local (Ollama / LM Studio) | Chat Completions | none (or local key) | Yes | Not tested | Yes | Declared | Declared | Non-streamed | Local compute only. Plain HTTP is allowed only for an explicitly selected loopback/LAN endpoint. |
| OpenCode Go | Chat Completions, Responses or Anthropic Messages depending on model | Subscription-backed API key | Preset only | Not tested | Yes | Declared | Declared | Non-streamed | Monthly plan allowance is a dollar amount. Extra Usage can charge the balance if the user enabled it; CELite does not enable it and does not silently fall back. Asset/vision workload applicability needs service confirmation. |
| Google Gemini | Native Gemini | API key / documented auth | No | Blocked | — | — | — | — | A native adapter is not implemented in this build. |
| Aggregators / hosted endpoints | Chat Completions or Responses | API key | Via compatible preset | Not tested | Declared | Declared | Declared | Non-streamed | No promise that two aggregators expose the same capabilities. |
| Other subscriptions | OAuth/SDK/CLI | Per service | No | Blocked | — | — | — | — | Only a documented, permitted transport would qualify. A CLI/SDK alone is not proof of permission. |

Sources checked on 2026-11-13:

* OpenAI Sign in with ChatGPT — <https://developers.openai.com/siwc>
  (client registration, open-source app integration, plan eligibility).
* OpenAI Codex authentication — <https://developers.openai.com/codex/auth/>
  (subscription sign-in and usage-based API key are different paths).
* Anthropic Agent SDK overview —
  <https://platform.claude.com/docs/en/agent-sdk/overview>
  (prior approval is required to provide claude.ai login/rate limits to a
  third-party product).
* OpenCode Go — <https://opencode.ai/docs/console/go>
  (subscription API key, model endpoints, `User-Agent` and
  `x-opencode-session`, monthly allowance and Extra Usage).

The general web search was unavailable while this document was prepared; the
links above were read directly.  No other provider capability is declared
confirmed by this document.

## 2. OpenCode Go preset

The preset is intentionally narrow and honest:

* It uses the documented Go endpoint for the selected protocol
  (`/inference/go/openai/v1/chat/completions`,
  `/inference/go/openai/v1/responses` or
  `/inference/go/anthropic/v1/messages`).
* It sends `User-Agent: CELiteStudio/<version>` and a stable
  `x-opencode-session` per agent conversation.  It does not impersonate
  OpenCode.
* It does not enable Extra Usage, does not switch to pay-as-you-go silently and
  does not claim a server-side hard cap.
* It is marked `preset-not-live-tested`.  The Go documentation describes
  coding-agent traffic; asset/vision optimisation is not automatically
  approved.  Service confirmation is required before calling it supported.
* The same adapter tests, endpoint policy and secret handling apply as for every
  other connection.

## 3. Data that can leave the machine

Before an agent run the UI requires explicit consent.  The payload contains:

* the user's goal text;
* the asset basename, size, content hash and scope metadata;
* numeric metrics and check statuses;
* tool results (structured JSON, artifact ids, no host paths);
* with a **separate** image consent, offline PNG previews.

It never sends:

* source NIF/BSA/ESM bytes or whole folders;
* local absolute paths;
* API keys or OAuth tokens;
* the project database, recipes or exports.

A connection check is a separate minimal request and does not send project
assets.  A provider is not contacted merely by selecting it.

## 4. Secrets

* Secrets live in backend memory by default.
* Optional persistence uses the Windows DPAPI user store; there is no plaintext
  fallback.
* Each connection profile has its own secret slot.  Two accounts of the same
  provider never share a key.
* `GET` endpoints return only `configured`/`persisted` booleans.
* Secrets are not written to `project.json`, `project.local.json`, SQLite
  transcripts, events, tasks, proposals, exports, logs or support bundles.
* Delete removes the local secret.  It is not a provider-side revocation.
* Connection `extra_headers` are for non-secret routing metadata only
  (`User-Agent`, `x-opencode-session`, referer/title).  Secret header names are
  rejected so a key cannot be smuggled into the profile row.

## 5. Endpoint policy

* TLS is the default.
* Plain HTTP is accepted only when the user explicitly allows it for a loopback
  or private LAN host.
* Credentials in the URL are rejected.
* Secret-looking query parameters are rejected.
* Cloud metadata/link-local addresses are rejected even for a "local" endpoint.
* Redirects are never followed, so `Authorization` cannot be forwarded to a
  different origin.
* The response body is size-capped.

This is a local transport policy, not a full SSRF sandbox.  A custom endpoint is
an advanced setting and the user is told which origin receives the key.

## 5.1 Packaging prerequisites

* OpenAI, Anthropic, OpenAI-compatible and OpenCode Go adapters use only the
  Python standard library HTTP client.  No extra native dependency is needed in
  the portable build.
* A local server (Ollama/LM Studio) is not bundled; the user runs it.  The
  desktop app only needs the loopback URL.
* OAuth/subscription login would need a registered client, a system-browser
  callback and token storage.  None of that is packaged in this build.
* The portable build still needs the Microsoft Edge WebView2 Runtime for the
  desktop window; that is an OS/Microsoft component, not a provider
  prerequisite.

## 6. Capability negotiation

`ModelCapabilities` is stored with the connection and recorded in every agent
run.  The orchestrator checks it before the run:

* a text-only connection cannot sign a visual review;
* a connection without native tool calls requires explicit consent for the
  bounded JSON action protocol;
* unsupported image/tool/schema use produces a clear error, never a silent
  downgrade;
* capability source (`declared`, `discovered`, `test fixture`) is stored.

## 7. What is still blocked

* A live OpenAI/Anthropic/Gemini/Go account smoke test with a real budget.
* ChatGPT-plan or claude.ai subscription login for a third-party desktop app.
* A native Gemini adapter.
* OAuth state/PKCE/callback/refresh/revoke flows.
* Provider token streaming and mid-stream cancellation.
* A verified tariff table and a dollar hard cap.
* Asset-pack batch agent and location/scene agent.
