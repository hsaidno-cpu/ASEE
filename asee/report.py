from __future__ import annotations

from pathlib import Path
import html
import json


def build_html_report(workspace: Path) -> Path:
    state = workspace / ".asee"
    report_path = state / "run-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {"status": "NOT_RUN"}
    architecture = json.loads((state / "architecture.json").read_text(encoding="utf-8")) if (state / "architecture.json").exists() else {}
    capabilities = json.loads((state / "capabilities.json").read_text(encoding="utf-8")) if (state / "capabilities.json").exists() else []
    recommendation_path = state / "evolution-plan.json"
    evolution = json.loads(recommendation_path.read_text(encoding="utf-8")) if recommendation_path.exists() else {"recommendations": []}
    checks = report.get("verification", {}).get("checks", [])
    criteria = report.get("verification", {}).get("acceptance_criteria", [])
    rows = "".join(f"<tr><td>{html.escape(' '.join(c.get('command', [])))}</td><td>{'PASS' if c.get('passed') else 'FAIL'}</td><td>{c.get('exit_code')}</td></tr>" for c in checks)
    cap_rows = "".join(f"<tr><td>{html.escape(c['capability_id'])}</td><td>{html.escape(c['name'])}</td><td>{html.escape(c['lifecycle_state'])}</td></tr>" for c in capabilities)
    criteria_rows = "".join(f"<tr><td>{html.escape(c['criterion'])}</td><td>{html.escape(c['status'])}</td><td>{html.escape(', '.join(c.get('matched_references', [])))}</td></tr>" for c in criteria)
    recs = "".join(f"<li><b>{html.escape(r['priority'])}</b> · {html.escape(r['action'])} <small>({html.escape(r['status'])})</small></li>" for r in evolution.get("recommendations", []))
    document = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ASEE Run Report</title><style>
    :root{{font-family:Inter,ui-sans-serif,system-ui,sans-serif;color:#18212f;background:#f4f6f9}}body{{margin:0;padding:28px}}main{{max-width:1100px;margin:auto}}.hero,.panel{{background:white;border:1px solid #dde3eb;border-radius:16px;padding:22px;margin-bottom:18px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}}.metric{{background:#f5f7fa;border-radius:12px;padding:15px}}h1{{margin:0 0 6px}}h2{{font-size:18px}}.muted{{color:#637083}}table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:9px;border-bottom:1px solid #e8ecf2;font-size:13px}}th{{color:#637083}}.status{{font-weight:700}}code{{word-break:break-all}}
    </style></head><body><main><section class="hero"><p class="muted">AUTONOMOUS SYSTEM EVOLUTION ENGINE</p><h1>{html.escape(workspace.name)}</h1><p class="status">Run status: {html.escape(report.get('status','NOT_RUN'))}</p><p class="muted">Verification: {html.escape(report.get('verification_status','NOT_RUN'))} · Engineering: {html.escape(report.get('engineering_success_status','NOT_RUN'))} · Evolution: {html.escape(report.get('evolution_success_status','NOT_RUN'))}</p><p class="muted">Goal ID: {html.escape(report.get('goal_id','unknown'))}</p><div class="grid"><div class="metric"><b>Iterations</b><div>{report.get('iteration_count',0)}</div></div><div class="metric"><b>Engineering backend</b><div>{'Configured' if report.get('engineering_backend_configured') else 'Not configured'}</div></div><div class="metric"><b>Tests</b><div>{sum(1 for c in checks if c.get('passed'))}/{len(checks)} passed</div></div><div class="metric"><b>Ledger integrity</b><div>{'Valid' if report.get('ledger_integrity_before_final_event',{}).get('valid') else 'Not verified'}</div></div></div></section>
    <section class="panel"><h2>Architecture domains</h2><p class="muted">{html.escape(architecture.get('architecture_style','Not planned'))}</p><ul>{''.join(f"<li>{html.escape(d['id'])} · {html.escape(d['reason'])}</li>" for d in architecture.get('domains',[]))}</ul></section>
    <section class="panel"><h2>Capability inventory</h2><table><thead><tr><th>ID</th><th>Capability</th><th>State</th></tr></thead><tbody>{cap_rows}</tbody></table></section>
    <section class="panel"><h2>Acceptance evidence</h2><table><thead><tr><th>Criterion</th><th>Status</th><th>Matched evidence refs</th></tr></thead><tbody>{criteria_rows or '<tr><td colspan="3">No acceptance mapping configured.</td></tr>'}</tbody></table></section>
    <section class="panel"><h2>Verification</h2><table><thead><tr><th>Command</th><th>Result</th><th>Exit</th></tr></thead><tbody>{rows or '<tr><td colspan="3">No checks recorded.</td></tr>'}</tbody></table></section>
    <section class="panel"><h2>Evolution backlog</h2><ul>{recs or '<li>No recommendations recorded.</li>'}</ul></section>
    <section class="panel"><h2>Reproducibility</h2><p>Artifact: <code>{html.escape(report.get('archive','Not generated'))}</code></p><p>SHA-256: <code>{html.escape(report.get('archive_sha256','Not generated'))}</code></p></section>
    </main></body></html>"""
    output = state / "report.html"
    output.write_text(document, encoding="utf-8")
    return output
