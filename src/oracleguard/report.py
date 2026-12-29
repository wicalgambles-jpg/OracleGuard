"""Terminal and self-contained HTML views over the same JSON-ready records."""

import json
from collections import Counter
from html import escape

FINDINGS = {
    "OG001": "Rejects a legal output",
    "OG002": "Accepts an invalid probe",
}
HINTS = {
    "sequence_property": "Check the declared property and the expected truth value for this input.",
    "topological": "Check the node multiset and each dependency. Leave independent steps unordered.",
    "permutation": "Compare sorted values to preserve both contents and multiplicities.",
    "partition": "Compare the two blocks as multisets. Keep the specified pivot boundary.",
    "shortest_path": "Check endpoints, directed edges and minimum hop count. Allow ties.",
    "choices": "Compare the guard with the documented alternatives. Check whether the list is complete.",
}
LABELS = {"review": "Review", "clean": "Clean", "unknown": "Unknown", "snapshot": "Snapshot"}
LABELS["error"] = "Error"
FOOT = "Clean covers the stated legal domain and tested invalid probes only. Skipped sites have no verdict."


def _coverage(c):
    repeats = ", ".join(f"{x['api']} ({x['sites']})" for x in c["repeated_calls"][:3])
    unit = "file" if c["files"] == 1 else "files"
    return (
        f"{c['files']} {unit} · {c['matched']} of {c['assertions']} assertion sites matched · "
        f"{c['skipped']} skipped · {c['unprocessed']} over budget. "
        f"Helper tracing matched {c['flow_sites']} sites in {c['flow_contexts']} contexts, {c['blocked_calls']} calls unresolved. "
        "Inferred contracts are assumptions. Confirm the API and test intent. Counts are per check."
        + (" Repeated unmodeled calls · " + repeats if repeats else "")
    )


def _show(x):
    return json.dumps(x, ensure_ascii=False)


def _safe(s):
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in s)


def _facts(r):
    for k, label in [
        ("accepted", "Legal · accepted"),
        ("rejected", "Legal · rejected"),
        ("admitted_invalid", "Invalid · accepted"),
    ]:
        if k in r["examples"]:
            yield label, _show(r["examples"][k])
    if r["joint"]:
        j = r["joint"]
        yield "Joint rejection", _show(j["rejected"])
        for i, donor in enumerate(j["accepted"]):
            yield f"Accepted #{i + 1}", _show(donor)
        yield "Source per position", "  ".join(f"#{i + 1}" for i in j["source_by_position"])


def _counts(r):
    return f"{r['checked']} legal checked · {r['rejected']} rejected · {r['invalid_checked']} invalid checked"


def _location(r):
    if r.get("line") is None:
        return ""
    where = f"{r['source']}:{r['line']}"
    return (
        "" if where == r["name"] or r["name"].startswith(where + " [") else " · " + _safe(where)
    )


def _notes(r):
    if r.get("flow"):
        f = r["flow"]
        yield "Helpers · " + " → ".join(
            f"{t['function']} (defined L{t['definition']}, called L{t['call']})"
            for t in f["steps"]
        )
        if len(f["assertions"]) > 1:
            yield "Checked together · " + ", ".join(f"L{p['line']}" for p in f["assertions"])
    if r.get("probe_trace"):
        yield "Probe stops · " + ", ".join(
            f"L{p['rejected_at']}" if p["rejected_at"] is not None else "admitted"
            for p in r["probe_trace"]
        )
    if r.get("api"):
        yield f"{r['origin']} · {r['api']}" + (
            f" · target {r['target']}" if r["target"] is not None else ""
        )
        if r.get("contract"):
            yield "Inferred contract · " + _show(r["contract"])
    if r.get("proof", None) and r["proof"]["method"] == "topological invariants":
        yield "Every legal order contains all nodes once. No later node can reach an earlier one."
    elif r.get("proof"):
        yield f"Permutation invariance covers {r['proof']['legal_count']} legal orders with one representative."
    if r.get("generated_invalid"):
        yield f"{len(r['generated_invalid'])} generated invalid probes. Review this assertion in context."
    if r["joint"]:
        yield "Every value appears at the same position in an accepted answer. The combination fails."
    if r["exhaustive"] and r["rejected"] and not r["accepted"]:
        yield "The assertion rejects every legal output. Check both the assertion and the contract."
    if r["reason"]:
        yield r["reason"]
    if r["findings"]:
        if r.get("tie_break", "any") != "any":
            yield "Preserve the declared priority rule when resolving ties."
        else:
            yield HINTS[r["kind"]]
    if r.get("suggestion"):
        s = r["suggestion"]
        yield (
            f"Guard for this fixture ({s['legal_checked']} legal checked, {s['invalid_checked']} invalid checked) · "
            + s["assertion"]
        )


def terminal(results, coverage=None):
    lines = [_coverage(coverage), ""] if coverage is not None else []
    for r in results:
        lines.append(f"[{r['status'].upper()}] {r['name']}{_location(r)}  ({r['kind']})")
        lines.extend("  " + piece.strip() for piece in r["assertion"].splitlines())
        lines.extend(f"  {code}  {FINDINGS[code]}" for code in r["findings"])
        lines.extend(f"  {key}: {val}" for key, val in _facts(r))
        lines.extend("  " + note for note in _notes(r))
        lines.extend(["  " + _counts(r), ""])
    counts = Counter(r["status"] for r in results)
    lines.append(" · ".join(f"{counts[k]} {k}" for k in LABELS))
    lines.append(FOOT)
    return "\n".join(map(_safe, lines))


_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f3f5f7;color:#192f40;font:16px/1.55 system-ui,sans-serif}
main{max-width:960px;margin:auto;padding:40px 22px 64px}
header{background:#102f3e;color:#fff;padding:32px 36px;border-radius:18px}
.brand{font:700 15px ui-monospace,Consolas,monospace;letter-spacing:.04em;color:#8ee6d4}
.brand:before{content:'✓';display:inline-block;margin-right:10px;padding:0 5px;border-radius:6px;background:#8ee6d4;color:#102f3e}
h1{font-size:clamp(26px,6vw,42px);letter-spacing:-.04em;margin:16px 0 24px;line-height:1.1}
.stats{display:grid;grid-template-columns:repeat(5,1fr);border-top:1px solid #36606e;padding-top:20px;gap:12px}
.error{background:#ffe9ed;color:#921632}
.stats span{display:block;font-size:14px;color:#c3d8df}
.stats b{font-size:28px;line-height:1.2}
article{background:white;margin-top:18px;border:1px solid #dbe2e6;border-radius:14px;padding:24px 30px;overflow-wrap:anywhere}
.title{display:flex;align-items:center;gap:15px;justify-content:space-between}
h2{font-size:21px;letter-spacing:-.02em;margin:0}
.tag{white-space:nowrap;border-radius:6px;font-size:13px;font-weight:700;padding:4px 10px;background:#e5edf7;color:#274877}
.review{background:#ffedd6;color:#8d3e05}
.clean{background:#d8f4e9;color:#035b48}
.meta,footer{color:#506573;font-size:14px;margin-top:4px}
code,pre{font:14px/1.6 ui-monospace,Consolas,monospace;white-space:pre-wrap}
pre{padding:14px 16px;background:#f3f6f9;border-radius:8px;overflow-wrap:anywhere}
.row{display:grid;grid-template-columns:175px minmax(0,1fr);padding:7px 0;border-top:1px solid #e5ebed;gap:12px}
.row span,.legend{color:#476270;font-size:14px}
.slots{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.slot{padding:5px 12px;border-radius:8px;min-width:52px;max-width:100%;text-align:center;background:#e1f5ef;color:#095749}
.slot.odd{background:#e5edf9;color:#234779}
.slot code{font-weight:bold;display:block;font-size:16px}
.slot small{display:block;font-size:12px}
.legend{margin-top:12px;font-weight:600}
.flag{color:#8d3e05;margin:16px 0 8px;font-weight:650}
p{margin:12px 0 0;font-size:15px}
footer{padding:20px 4px}
@media(max-width:600px){main{padding:16px 12px}header,article{padding:20px}.stats{grid-template-columns:1fr 1fr}.row{display:block}.row span{display:block}.title{align-items:flex-start}}
"""


def html_report(results, coverage=None):
    counts = Counter(r["status"] for r in results)
    body = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">""",
        "<title>OracleGuard · Assertion report</title>",
        f"<style>{_CSS}</style></head><body><main>",
        '<header><div class="brand">OracleGuard / LOCAL REPORT</div><h1>Assertion review</h1><div class="stats">',
    ]
    for k, label in LABELS.items():
        body.append(f"<div><b>{counts[k]}</b><span>{label}</span></div>")
    body.append("</div>")
    if coverage is not None:
        body.append(f"<p>{escape(_coverage(coverage))}</p>")
    body.append("</header>")
    for r in results:
        status = r["status"]
        body.append(
            f'<article><div class="title"><h2>{escape(_safe(r["name"]))}</h2>'
            f'<span class="tag {status}">{LABELS[status]}</span></div>'
        )
        body.append(
            f'<div class="meta">{escape(r["kind"])}{escape(_location(r))} · {_counts(r)}</div>'
        )
        body.append(f"<pre>{escape(_safe(r['assertion']))}</pre>")
        for flag in r["findings"]:
            body.append(f'<div class="flag">{flag} · {FINDINGS[flag]}</div>')
        for k, v in _facts(r):
            if k == "Source per position" or (
                k == "Joint rejection" and r["joint"]["rejected"] == r["examples"]["rejected"]
            ):
                continue
            body.append(
                f'<div class="row"><span>{escape(k)}</span><code>{escape(_safe(v))}</code></div>'
            )
        if r["joint"]:
            j = r["joint"]
            body.append(
                '<div class="legend">Rejected combination · source of each value</div><div class="slots">'
            )
            for v, i in zip(j["rejected"], j["source_by_position"], strict=True):
                cls = "slot odd" if i % 2 else "slot"
                body.append(
                    f'<div class="{cls}"><code>{escape(_safe(_show(v)))}</code><small>from #{i + 1}</small></div>'
                )
            body.append("</div>")
        body.extend(f"<p>{escape(_safe(note))}</p>" for note in _notes(r))
        body.append("</article>")
    body.append(f"<footer>{FOOT}</footer></main></body></html>")
    return "\n".join(body)
