"""Static review UI and approval helpers.

The first review interface is deliberately a portable HTML page, not a native
GUI.  It shows evidence, candidates, metrics, failed checks and protected
regions, distinguishes validation from approval, and emits copyable approval
commands.  Approval itself stays an explicit CLI action.
"""

from __future__ import annotations

import html
import importlib.util
import json
import os

_STYLE = """
:root { color-scheme: dark; --bg:#14161a; --panel:#1e2229; --line:#303642;
        --text:#e6e9ee; --muted:#9aa3b2; --ok:#54c98b; --warn:#e2b93b;
        --bad:#e06c75; --accent:#6aa9ff; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text);
       font:14px/1.45 system-ui, sans-serif; }
header { padding:18px 24px; border-bottom:1px solid var(--line);
         background:var(--panel); position:sticky; top:0; z-index:2; }
h1 { margin:0 0 4px; font-size:19px; }
h2 { font-size:15px; margin:0 0 8px; }
h3 { font-size:13px; margin:12px 0 6px; color:var(--muted);
     text-transform:uppercase; letter-spacing:.04em; }
.meta { color:var(--muted); font-size:12px; }
main { padding:20px 24px 60px; max-width:1400px; margin:0 auto; }
.asset { background:var(--panel); border:1px solid var(--line);
         border-radius:10px; padding:16px; margin:0 0 16px; }
.badges { display:flex; gap:6px; flex-wrap:wrap; margin:6px 0; }
.badge { padding:2px 8px; border-radius:999px; font-size:11px;
         border:1px solid var(--line); }
.ok { color:var(--ok); border-color:var(--ok); }
.warn { color:var(--warn); border-color:var(--warn); }
.bad { color:var(--bad); border-color:var(--bad); }
.muted { color:var(--muted); }
.grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(190px,1fr));
        gap:10px; }
figure { margin:0; background:#0f1115; border:1px solid var(--line);
         border-radius:8px; padding:6px; }
figure img { width:100%; display:block; border-radius:4px; }
figcaption { color:var(--muted); font-size:11px; padding-top:4px; }
table { width:100%; border-collapse:collapse; font-size:12px; margin:6px 0; }
th, td { text-align:left; padding:4px 6px; border-bottom:1px solid var(--line);
         vertical-align:top; }
th { color:var(--muted); font-weight:600; }
code { background:#0f1115; padding:1px 5px; border-radius:4px; }
pre { background:#0f1115; padding:10px; border-radius:6px; overflow:auto;
      white-space:pre-wrap; }
.err { color:var(--bad); }
.toolbar { display:flex; gap:8px; flex-wrap:wrap; margin-top:8px; }
button { background:#2a3140; color:var(--text); border:1px solid var(--line);
         border-radius:6px; padding:5px 10px; cursor:pointer; }
button:hover { border-color:var(--accent); }
details summary { cursor:pointer; color:var(--accent); }
"""

_SCRIPT = """
function copyCommand(id) {
  const el = document.getElementById(id);
  const text = el.textContent.trim();
  navigator.clipboard.writeText(text).then(() => {
    const old = el.textContent;
    el.textContent = 'copied: ' + text;
    setTimeout(() => { el.textContent = old; }, 1200);
  });
}
"""


def _load(path: str):
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _capabilities() -> dict:
    """Load the asset capability report without making author depend on it."""
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "assets", "capabilities.py")
    if not os.path.isfile(path):
        return {}
    try:
        spec = importlib.util.spec_from_file_location(
            "ce_asset_capabilities", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.build_capabilities()
    except Exception:  # noqa: BLE001 - the review page must still render
        return {}


def _badge(label: str, kind: str = "") -> str:
    return f'<span class="badge {kind}">{html.escape(label)}</span>'


def _state_badges(job: dict, recipe: dict | None) -> str:
    state = str((recipe or {}).get("state") or job.get("state") or "pending")
    validation = str(((recipe or {}).get("validation_result") or {}).get(
        "status") or "not validated")
    review = str(((recipe or {}).get("review") or {}).get("status")
                 or "pending")
    badges = []
    if validation == "passed":
        badges.append(_badge("validation passed", "ok"))
    elif validation == "failed":
        badges.append(_badge("validation failed", "bad"))
    else:
        badges.append(_badge(f"validation {validation}", "warn"))
    if review == "approved" and state == "approved":
        badges.append(_badge("approved for automatic use", "ok"))
    elif state == "preserved":
        badges.append(_badge("preserved as-is", "warn"))
    elif state in ("needs_review", "validated") or review in (
            "needs_review", "validated", "pending"):
        badges.append(_badge("human review pending", "warn"))
    else:
        badges.append(_badge(f"review {review}", "warn"))
    badges.append(_badge(f"state: {state}"))
    return "".join(badges)


def _relative_link(from_dir: str, target: str) -> str:
    return os.path.relpath(target, from_dir).replace("\\", "/")


def _capability_badges(capabilities: dict) -> str:
    if not capabilities:
        return ""
    c3m = capabilities.get("c3m_conversion") or {}
    simplification = capabilities.get(
        "deformation_preserving_simplification") or {}
    badges = [
        _badge("skinned inspection: supported", "ok"),
        _badge("C3M conversion: " + (
            "supported" if c3m.get("supported") else "unsupported"),
            "ok" if c3m.get("supported") else "bad"),
    ]
    if simplification.get("supported"):
        badges.append(_badge("deformation-preserving simplification: yes", "ok"))
    else:
        badges.append(_badge(
            "deformation-preserving simplification: not verified", "warn"))
    modes = c3m.get("modes") or {}
    for name, info in sorted(modes.items()):
        if info.get("status") == "experimental":
            badges.append(_badge(f"{name}: experimental", "warn"))
    return '<div class="badges">' + "".join(badges) + "</div>"


def _optimization_notice(candidate_result: dict | None,
                         policy: dict | None) -> str:
    candidate_result = candidate_result or {}
    if candidate_result.get("status") == "preserved":
        reason = html.escape(str(candidate_result.get("reason")
                                 or "optimization is not supported"))
        return (f'<p class="warn">Asset preserved without optimization: '
                f'{reason}</p>')
    if (policy or {}).get("category") in ("character", "unknown"):
        return ('<p class="warn">No verified optimization for this category; '
                'the asset can be preserved.</p>')
    return ""


def _candidate_rows(candidate_result: dict | None) -> str:
    if not candidate_result:
        return '<p class="muted">No candidate generation result.</p>'
    rows = []
    for candidate in candidate_result.get("candidates") or []:
        metrics = candidate.get("metrics") or {}
        validation = candidate.get("validation") or {}
        failed = "; ".join(validation.get("errors") or [])
        status_class = "ok" if candidate.get("status") == "validated" else "bad"
        rows.append(
            "<tr>"
            f"<td><code>{html.escape(str(candidate.get('candidate_id')))}"
            f"</code></td>"
            f"<td class=\"{status_class}\">"
            f"{html.escape(str(candidate.get('status')))}</td>"
            f"<td>{html.escape(str(candidate.get('ratio')))}</td>"
            f"<td>{html.escape(str(metrics.get('triangles_after')))}</td>"
            f"<td>{html.escape(str(metrics.get('triangle_reduction')))}</td>"
            f"<td>{html.escape(str(metrics.get('silhouette_error')))}</td>"
            f"<td>{html.escape(str(metrics.get('normal_error')))}</td>"
            f"<td>{html.escape(str(candidate.get('score')))}</td>"
            f"<td>{html.escape(str(candidate.get('rank')))}</td>"
            f"<td class=\"err\">{html.escape(failed)}</td>"
            "</tr>")
    if not rows:
        return '<p class="muted">No candidates.</p>'
    return (
        "<table><thead><tr><th>id</th><th>status</th><th>ratio</th>"
        "<th>triangles</th><th>reduction</th><th>silhouette</th>"
        "<th>normal</th><th>score</th><th>rank</th><th>failed checks</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>")


def _view_grid(evidence: dict | None, evidence_dir: str,
               review_dir: str) -> str:
    if not evidence:
        return ""
    figures = []
    for view in evidence.get("views") or []:
        path = view.get("path")
        if not path:
            continue
        source = os.path.join(evidence_dir, path)
        link = _relative_link(review_dir, source)
        figures.append(
            "<figure>"
            f"<img src=\"{html.escape(link)}\" "
            f"alt=\"{html.escape(str(view.get('name')))} view\">"
            f"<figcaption>{html.escape(str(view.get('name')))}</figcaption>"
            "</figure>")
    if not figures:
        return ""
    return '<div class="grid">' + "".join(figures) + "</div>"


def build_review(session, out_dir: str | None = None) -> dict:
    out_dir = os.path.abspath(out_dir or session.review_dir)
    os.makedirs(out_dir, exist_ok=True)
    assets = []
    for job in session.jobs:
        asset_id = job["asset_id"]
        recipe = _load(session.recipe_path(asset_id))
        decision = _load(os.path.join(session.asset_dir(asset_id),
                                      "decision.json"))
        classification = _load(os.path.join(session.asset_dir(asset_id),
                                            "classification.json"))
        policy = _load(os.path.join(session.asset_dir(asset_id),
                                    "policy.json"))
        evidence = _load(os.path.join(session.asset_dir(asset_id),
                                      "evidence.json"))
        candidates = _load(os.path.join(session.asset_dir(asset_id),
                                        "candidates.json"))
        regions = _load(os.path.join(session.asset_dir(asset_id),
                                     "regions.json")) or {}
        assets.append({
            "asset_id": asset_id,
            "job": job,
            "recipe": recipe,
            "decision": decision,
            "classification": classification,
            "policy": policy,
            "evidence": evidence,
            "candidates": candidates,
            "regions": regions.get("regions") or [],
        })
    _write_json({"session": session.meta, "assets": assets,
                 "capabilities": _capabilities()},
                os.path.join(out_dir, "review.json"))
    html_text = _render(session, assets, out_dir)
    index = os.path.join(out_dir, "index.html")
    with open(index, "w", encoding="utf-8") as handle:
        handle.write(html_text)
    return {"status": "ok", "out": out_dir, "index": index,
            "review_json": os.path.join(out_dir, "review.json"),
            "assets": len(assets),
            "capabilities": _capabilities()}


def _render(session, assets: list[dict], review_dir: str) -> str:
    target = session.target
    capabilities = _capabilities()
    cards = []
    for item in assets:
        asset_id = item["asset_id"]
        job = item["job"]
        recipe = item["recipe"] or {}
        evidence = item["evidence"] or {}
        classification = item["classification"] or {}
        policy = item["policy"] or {}
        decision = item["decision"]
        evidence_dir = session.evidence_dir(asset_id)
        failed = ((recipe.get("validation_result") or {}).get("errors") or [])
        if not failed:
            for candidate in (item["candidates"] or {}).get(
                    "candidates") or []:
                failed.extend((candidate.get("validation") or {}).get(
                    "errors") or [])
        regions = item["regions"]
        preserved = (str(job.get("status")) == "preserved"
                     or (item["candidates"] or {}).get("status") == "preserved")
        command = f"ce-author approve {session.root} {asset_id} --actor human"
        reject = (f"ce-author reject {session.root} {asset_id} "
                  f"--actor human --reason \"...\"")
        if preserved:
            toolbar = ('<p class="meta">No recipe approval is needed: the asset '
                       'is preserved as-is.</p>')
        else:
            toolbar = f"""
  <div class="toolbar">
    <button onclick="copyCommand('cmd-{html.escape(asset_id)}')">
      Copy approve command</button>
    <button onclick="copyCommand('rej-{html.escape(asset_id)}')">
      Copy reject command</button>
  </div>
  <pre id="cmd-{html.escape(asset_id)}">{html.escape(command)}</pre>
  <pre id="rej-{html.escape(asset_id)}">{html.escape(reject)}</pre>"""
        cards.append(f"""
<section class="asset" id="{html.escape(asset_id)}">
  <h2>{html.escape(asset_id)}</h2>
  <div class="badges">{_state_badges(job, recipe)}</div>
  <p class="meta">source: {html.escape(str(job.get('source')))} ·
     sha256: <code>{html.escape(str(job.get('source_sha256')))}</code> ·
     kind: {html.escape(str(job.get('kind')))} ·
     category: {html.escape(str(classification.get('category')))} ·
     profile: {html.escape(str(policy.get('profile')))}</p>
  <h3>Evidence</h3>
  {_view_grid(evidence, evidence_dir, review_dir)}
  {_optimization_notice(item["candidates"], policy)}
  <h3>Candidates</h3>
  {_candidate_rows(item["candidates"])}
  <h3>Protected regions</h3>
  <pre>{html.escape(json.dumps(regions, indent=2)[:4000])}</pre>
  <details><summary>Decision</summary>
    <pre>{html.escape(json.dumps(decision, indent=2)[:6000])}</pre>
  </details>
  <details><summary>Failed validation checks</summary>
    <pre class="err">{html.escape(chr(10).join(failed) or 'none')}</pre>
  </details>
  <details><summary>Recipe</summary>
    <pre>{html.escape(json.dumps(recipe, indent=2)[:12000])}</pre>
  </details>
  {toolbar}
</section>""")
    counts = {}
    for item in assets:
        state = str((item["recipe"] or {}).get("state")
                    or item["job"].get("state") or "pending")
        counts[state] = counts.get(state, 0) + 1
    summary = " · ".join(f"{key}: {value}"
                         for key, value in sorted(counts.items()))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CE-Lite authoring review</title>
<style>{_STYLE}</style></head>
<body>
<header>
  <h1>CE-Lite authoring review</h1>
  <div class="meta">session {html.escape(str(session.meta.get('session_id')))}
    · target {html.escape(str(target.get('game')))} /
    {html.escape(str(target.get('platform')))}
    · tool {html.escape(str(session.meta.get('tool_version')))}
    · {html.escape(summary)}</div>
  {_capability_badges(capabilities)}
  <div class="meta">Validation passed is not approval. Only recipes with
    state <code>approved</code> are exported.</div>
</header>
<main>
{''.join(cards) or '<p class="muted">No assets in this session.</p>'}
</main>
<script>{_SCRIPT}</script>
</body></html>
"""


def _write_json(value, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path
