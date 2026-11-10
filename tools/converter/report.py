"""Portable JSON and HTML report for a converter build.

The report never exposes local absolute paths.  It records every replacement,
every preserved asset, the manual-review queue and the recipe provenance so a
user can audit the overlay without the build machine.
"""

from __future__ import annotations

import html
import os

from .util import dump_json, human_bytes, load_json, portable


def _read(path: str, default=None):
    if not os.path.isfile(path):
        return default
    return load_json(path)


def _entry(item: dict) -> dict:
    return {
        "path": item.get("path"),
        "kind": item.get("kind"),
        "action": item.get("action"),
        "status": item.get("status"),
        "reason": item.get("reason"),
        "recipe": item.get("recipe"),
        "recipe_id": item.get("recipe_id"),
        "source_sha256": item.get("source_sha256"),
        "output_sha256": item.get("output_sha256"),
        "source_bytes": item.get("source_bytes", 0),
        "output_bytes": item.get("output_bytes", 0),
        "cache": item.get("cache"),
        "review_required": bool(item.get("review_required")),
    }


def build_report(build_dir: str, out_dir: str) -> dict:
    manifest = _read(os.path.join(build_dir, "build_manifest.json"), {}) or {}
    plan = _read(os.path.join(build_dir, "plan.json"), {}) or {}
    overlay = _read(os.path.join(build_dir, "overlay_manifest.json"), {}) or {}
    validation = _read(os.path.join(build_dir, "validation",
                                    "build_validation.json"), {}) or {}
    recipes = _read(os.path.join(build_dir, "recipes_used.json"), {}) or {}
    profile = _read(os.path.join(build_dir, "profile.json"), {}) or {}

    items = [_entry(item) for item in validation.get("items", [])]
    replacements = [item for item in items if item["status"] == "replaced"]
    preserved = [item for item in items if item["status"] == "preserved"]
    failed = [item for item in items
              if item["status"] in ("failed", "validation_failed")]
    counts = manifest.get("counts") or {
        "planned": len(items),
        "replaced": len(replacements),
        "preserved": len(preserved),
        "failed": len(failed),
        "recipes": sum(1 for item in replacements
                       if item["action"] == "apply_recipe"),
        "fallbacks": sum(1 for item in replacements
                         if item["action"] == "fallback"),
    }
    savings = manifest.get("savings") or {
        "source_bytes": sum(item["source_bytes"] for item in replacements),
        "output_bytes": sum(item["output_bytes"] for item in replacements),
    }
    savings["bytes_saved"] = (savings.get("source_bytes", 0)
                              - savings.get("output_bytes", 0))
    report = {
        "kind": "ce-lite-conversion-report",
        "version": 1,
        "build_id": manifest.get("build_id"),
        "status": manifest.get("status"),
        "target": manifest.get("target"),
        "profile": manifest.get("profile"),
        "converter_version": manifest.get("converter_version"),
        "vfs_signature": manifest.get("vfs_signature"),
        "plan_hash": manifest.get("plan_hash"),
        "recipe_pack": manifest.get("recipe_pack"),
        "counts": counts,
        "savings": {
            **savings,
            "source_human": human_bytes(savings.get("source_bytes", 0)),
            "output_human": human_bytes(savings.get("output_bytes", 0)),
            "saved_human": human_bytes(savings.get("bytes_saved", 0)),
        },
        "cache": manifest.get("cache"),
        "replacements": replacements,
        "preserved": preserved,
        "failed": failed,
        "manual_review": plan.get("manual_review", []),
        "stale_recipes": plan.get("stale_recipes", []),
        "invalid_recipes": plan.get("invalid_recipes", []),
        "hash_mismatches": plan.get("hash_mismatches", []),
        "recipes_used": recipes.get("entries", []),
        "overlay": overlay.get("summary") or manifest.get("overlay"),
        "profile_totals": (profile.get("totals") if isinstance(profile, dict)
                           else None),
    }
    report = portable(report)
    os.makedirs(out_dir, exist_ok=True)
    dump_json(report, os.path.join(out_dir, "conversion_report.json"),
              sort_keys=True)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(_html(report))
    return report


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _row(values) -> str:
    return "<tr>" + "".join(f"<td>{_esc(value)}</td>" for value in values) + \
        "</tr>"


def _html(report: dict) -> str:
    counts = report.get("counts") or {}
    savings = report.get("savings") or {}
    cards = [
        ("Status", report.get("status")),
        ("Replacements", counts.get("replaced", 0)),
        ("Preserved", counts.get("preserved", 0)),
        ("Failed", counts.get("failed", 0)),
        ("Recipes", counts.get("recipes", 0)),
        ("Fallbacks", counts.get("fallbacks", 0)),
        ("Review required", counts.get("review_required", 0)),
        ("Manual review", len(report.get("manual_review") or [])),
        ("Saved", savings.get("saved_human", "0 B")),
    ]
    card_html = "".join(
        f'<div class="card"><div class="muted">{_esc(k)}</div>'
        f'<div class="big">{_esc(v)}</div></div>' for k, v in cards)
    replacement_rows = "".join(_row([
        item.get("path"), item.get("action"), item.get("recipe_id"),
        item.get("cache"), human_bytes(item.get("source_bytes", 0)),
        human_bytes(item.get("output_bytes", 0)),
        "yes" if item.get("review_required") else "",
    ]) for item in report.get("replacements", [])) or \
        '<tr><td colspan="7">none</td></tr>'
    preserved_rows = "".join(_row([
        item.get("path"), item.get("reason") or "",
    ]) for item in report.get("preserved", [])) or \
        '<tr><td colspan="2">none</td></tr>'
    failed_rows = "".join(_row([
        item.get("path"), item.get("reason") or "",
    ]) for item in report.get("failed", [])) or \
        '<tr><td colspan="2">none</td></tr>'
    manual_rows = "".join(_row([
        item.get("path"), item.get("category"), item.get("reason"),
    ]) for item in report.get("manual_review", [])) or \
        '<tr><td colspan="3">none</td></tr>'
    stale_rows = "".join(_row([
        item.get("recipe"), item.get("asset_id"), item.get("source"),
    ]) for item in report.get("stale_recipes", [])) or \
        '<tr><td colspan="3">none</td></tr>'
    mismatch_rows = "".join(_row([
        item.get("path"), item.get("recipe"),
    ]) for item in report.get("hash_mismatches", [])) or \
        '<tr><td colspan="2">none</td></tr>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>CE-Lite conversion report</title>
<style>
body{{background:#101418;color:#e8eef5;font:14px system-ui,sans-serif;
margin:0;padding:24px}} h1,h2{{font-weight:650}}
.muted{{color:#8fa0b2;font-size:12px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
gap:10px;margin:16px 0}} .card{{background:#171d24;border:1px solid #2a3540;
border-radius:8px;padding:12px}} .big{{font-size:21px}}
table{{width:100%;border-collapse:collapse;margin:8px 0 20px}}
th,td{{text-align:left;padding:5px 8px;border-bottom:1px solid #2a3540;
font-size:13px;vertical-align:top}} th{{color:#8fa0b2}}
code{{background:#0b0f13;padding:2px 4px;border-radius:3px}}
</style></head><body>
<h1>CE-Lite conversion report</h1>
<div class="muted">Build {_esc(report.get("build_id"))} ·
target {_esc((report.get("target") or {}).get("game"))} /
{_esc((report.get("target") or {}).get("platform"))} ·
profile {_esc(report.get("profile"))} ·
converter {_esc(report.get("converter_version"))}</div>
<div class="cards">{card_html}</div>
<h2>Replacements</h2>
<table><tr><th>Virtual path</th><th>Action</th><th>Recipe</th>
<th>Cache</th><th>Source</th><th>Output</th><th>Review</th></tr>
{replacement_rows}</table>
<h2>Failed</h2>
<table><tr><th>Virtual path</th><th>Reason</th></tr>{failed_rows}</table>
<h2>Preserved</h2>
<table><tr><th>Virtual path</th><th>Reason</th></tr>{preserved_rows}</table>
<h2>Manual review</h2>
<table><tr><th>Virtual path</th><th>Category</th><th>Reason</th></tr>
{manual_rows}</table>
<h2>Hash mismatches</h2>
<table><tr><th>Virtual path</th><th>Recipe</th></tr>{mismatch_rows}</table>
<h2>Stale recipes</h2>
<table><tr><th>Recipe</th><th>Asset id</th><th>Source</th></tr>
{stale_rows}</table>
</body></html>
"""
