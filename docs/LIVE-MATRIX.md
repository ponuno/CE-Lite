# Live provider matrix

Status: **no live provider account was exercised in this build** (2026-11-13).
This file is deliberately separate from the mock/fixture evidence in
`docs/PROVIDERS.md` and from the automated test suite.

Rules:

* Run a live check only with the account owner's permission and an explicit
  output-token cap.
* Use `tools/studio/tests/live_provider_smoke.py`; it sends a minimal text
  prompt and no project assets.
* Never publish API keys, OAuth tokens, account ids, email addresses or full
  request ids in this file.
* A row is `pass` only when the real request completed and the normalized usage
  was recorded. A model-list check alone is not a pass.

| Date | Provider | Protocol | Auth | Model | Declared capabilities | Budget | Result | Notes |
|---|---|---|---|---|---|---|---|---|
| — | OpenAI | Responses | API key | — | text/images/tools | — | not-tested | Adapter is mock-tested; no live key was used. |
| — | Anthropic | Messages | API key | — | text/images/tools | — | not-tested | Adapter is mock-tested; no live key was used. |
| — | OpenAI-compatible | Chat Completions | API key | — | user-declared | — | not-tested | Depends on the endpoint operator. |
| — | Local (Ollama/LM Studio) | Chat Completions | none | — | user-declared | — | not-tested | No local server was available in this environment. |
| — | OpenCode Go | Chat Completions | subscription API key | — | user-declared | — | not-tested | Preset only; asset/vision workload needs service confirmation. |
| — | Google Gemini | native | API key | — | — | — | blocked | Native adapter not implemented. |
| — | ChatGPT plan | Sign in with ChatGPT | OAuth/client registration | — | — | — | blocked | Requires a registered client and app review. |
| — | claude.ai plan | Agent SDK/subscription | OAuth/approval | — | — | — | blocked | Prior approval required for a third-party product. |

## How to record a live check

```powershell
py -3.13 tools/studio/tests/live_provider_smoke.py `
    --root D:\celite\my-project --connection <connection-id> `
    --consent --max-output-tokens 64
```

Then add one row with the date, provider, protocol, model, declared
capabilities, the explicit cap, `pass`/`fail`, and a short note. Do not paste
the key, account id or full request id.
