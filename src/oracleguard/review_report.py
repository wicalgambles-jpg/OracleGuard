"""Render local review evidence or compact, value-free CI summaries."""

import json
from collections.abc import Iterator
from html import escape
from urllib.parse import quote

from .review import RULES


def _safe(x):
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(x))


def _e(text):
    return escape(_safe(text))


def _summary(report):
    s = report["summary"]
    if report["mode"] == "snapshot":
        return f"{s['current']} current · {s['blocking']} blocking"
    return (
        f"{s['introduced']} new in {s['groups']} groups · {s['existing']} existing · "
        f"{s['no_longer_reported']} no longer reported · {s['blocking']} blocking"
    )


def _scope(report):
    c = report["coverage"]["head"]
    return (
        f"{c['files']} Python files · {c['assertions']} assertion sites · "
        f"{c['contract_sites']} contract sites · {c['order_sites']} order checks · "
        f"{c['skipped_assertions']} skipped assertions · {c['call_checks']}/{c['call_sites']} calls checked · "
        f"{c['unresolved_calls']} unresolved · {c['skipped_calls']} skipped calls · "
        f"{c['cross_file_checks']} cross-file checks · "
        f"{report['summary']['signatures_compared']} signatures compared"
    )


def _foot(report):
    note = "Only supported checks are covered. A missing finding does not certify a fix."
    if report["errors"]:
        return "Incomplete review. " + note
    return note


def _hints(report):
    for hint in report["coverage"]["head"]["import_hints"]:
        yield (
            "An unresolved import may be local. If this directory is on your Python path, "
            "try --source-root " + hint["root"] + "."
        )


def _where(row):
    return f"{row.get('path', 'project')}:{row.get('line', 1)}"


def _rows(report) -> Iterator[tuple[dict, str]]:
    """Group call sites for display. JSON and SARIF always retain a row per site."""
    groups = {}
    for i, row in enumerate(report["findings"]):
        key = (row["state"], row["group"]) if row["rule"] == "OG101" else i
        groups.setdefault(key, []).append(row)
    for group in groups.values():
        row = group[0]
        label = f"{row['rule']} · {row['level']} · {row['state']}"
        if row["rule"] == "OG101":
            impact = [x for x in group if x["evidence"].get("bound_in_base")]
            if len(group) > 1:
                label += f" · {len(group)} calls"
            if impact:
                label += f" · {len(impact)} bound before in unchanged files"
                row = impact[0]
            row = dict(row, other_calls=[s for s in group if s is not row])
        yield row, label


def _evidence(item):
    ev = item["evidence"]
    if item["rule"] == "OG101":
        if ev.get("bound_in_base"):
            yield f"Before {ev['previous_signature']} · {ev['previous_path']}:{ev['previous_line']}"
        yield f"Definition {ev['signature']}"
        yield f"{ev['positional']} positional · keywords {', '.join(ev['keywords']) or 'none'}"
        for row in item.get("other_calls", ()):
            yield "Also " + _where(row) + " · " + row["scope"]
    elif item["rule"] == "OG102":
        yield "Before " + ev["previous_signature"]
        yield "After  " + ev["current_signature"]
        yield f"Shared call shape · {ev['arguments']} positional · keywords {', '.join(ev['keywords']) or 'none'}"
    elif item["rule"] == "OG003":
        yield "Conditional example · no directory was read"
        if ev["symbolic"]:
            yield "A reference with distinct entries A, B rejects their order B, A."
            return
        yield "Expected  " + json.dumps(ev["expected"], ensure_ascii=False)
        yield "Alternate " + json.dumps(ev["alternative"], ensure_ascii=False)
    else:
        yield "Checked " + ev["assertion"]
        for k, v in ev["examples"].items():
            yield k.replace("_", " ").capitalize() + " " + json.dumps(v, ensure_ascii=False)


def _diagnostics(report):
    for e in report["errors"]:
        yield f"{e['snapshot']} · {_where(e)} · {e['reason']}"


def terminal(report):
    lines = ["OracleGuard · " + _summary(report), _scope(report)]
    lines.extend(_hints(report))
    for err in _diagnostics(report):
        lines.append("ERROR · " + _safe(err))
    for r, label in _rows(report):
        lines.extend(
            [
                "",
                label + " · " + _safe(_where(r)) + " · " + _safe(r["scope"]),
                _safe(r["message"]),
            ]
        )
        lines.extend("  " + _safe(v) for v in _evidence(r))
        lines.extend(
            "  ↳ " + _safe(_where(x)) + " · " + _safe(x["symbol"]) for x in r["related"]
        )
        lines.append("  " + r["help"])
    lines.extend(["", _foot(report)])
    return "\n".join(lines)


def _code(value):
    # Make source-controlled values inert in GitHub summaries.
    t = _e(value).replace("@", "&#64;").replace(chr(96), "&#96;")
    return "<code>" + t + "</code>"


def markdown(report):
    lines = ["## OracleGuard", "", _summary(report), "", _scope(report), ""]
    if report["errors"]:
        for hint in _hints(report):
            lines.append("- " + _code(hint))
    for err in list(_diagnostics(report))[:10]:
        lines.append("- **Incomplete** " + _code(err))
    rows = list(_rows(report))
    truncated = False
    for r, label in rows[:50]:
        where = _code(_where(r))
        lines.append(f"- **{label}** {where} · {_code(r['message'])}")
        more = r.get("other_calls", [])
        if more:
            lines.append("  - Also " + _code(", ".join(_where(s) for s in more[:20])))
        truncated |= len(more) > 20 or len(r["related"]) > 3
        for other in r["related"][:3]:
            lines.append("  - Related " + _code(_where(other)) + " · " + _code(other["symbol"]))
    if truncated or len(rows) > 50 or len(report["errors"]) > 10:
        lines.append("\nSummary truncated. Inspect the local JSON report.")
    lines.extend(["", _foot(report)])
    return "\n".join(lines)


def html_report(report):
    blocks = []
    hints = "".join("<p>" + _e(v) + "</p>" for v in _hints(report))
    if hints:
        hints = "<details><summary>Possible import roots</summary>" + hints + "</details>"
    for err in _diagnostics(report):
        blocks.append(
            '<article class="error"><strong>Incomplete</strong><p>' + _e(err) + "</p></article>"
        )
    for row, label in _rows(report):
        facts = "\n".join(_e(v) for v in _evidence(row))
        related = "".join(
            "<li>" + _e(_where(o)) + " · " + _e(o["symbol"]) + "</li>" for o in row["related"]
        )
        blocks.append(f"""<article class="{row["level"]}">
<div class="tag">{_e(label)}</div><h2>{_e(RULES[row["rule"]][0])}</h2>
<div class="at">{_e(_where(row))} · {_e(row["scope"])}</div>
<p>{_e(row["message"])}</p><pre>{facts}</pre><p>{_e(row["help"])}</p>
{"<ul>" + related + "</ul>" if related else ""}</article>""")
    if not blocks:
        blocks.append("<article>No findings to display for this review.</article>")
    old = "".join(
        f"<li>{_e(r['rule'])} · {_e(_where(r))} · {_e(r['scope'])} · "
        + (
            "same scope checked"
            if r["same_scope_checked"]
            else "no corresponding check in scope"
        )
        + "</li>"
        for r in report["no_longer_reported"]
    )
    if old:
        blocks.append(
            "<details><summary>No longer reported in head</summary><ul>"
            + old
            + "</ul></details>"
        )
    return (
        """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>OracleGuard · Review</title><style>
*{box-sizing:border-box}body{max-width:980px;margin:0 auto;padding:4vw 5vw;background:#f0f4f5;color:#183339;font:16px/1.55 system-ui,sans-serif}
header{padding:24px 0 18px;border-top:5px solid #096558}h1{font-size:clamp(22px,3vw,30px);line-height:1.25;margin:12px 0}
small,.tag{font:600 13px/1.6 system-ui;letter-spacing:1.2px;color:#195b55;text-transform:uppercase}
article,details{background:#fff;border:1px solid #d9e4e6;border-radius:10px;margin:14px 0;padding:23px;overflow-wrap:anywhere}
h2{font-size:21px;margin:8px 0}.at,footer,ul{color:#49656d}.at{font-family:monospace}
pre{background:#f1f5f5;white-space:pre-wrap;padding:16px;border-radius:6px;font-size:14px}
.review,.error{border-left:5px solid #ac4023}.review .tag,.error{color:#933517}.advice{border-left:5px solid #1a7774}
summary{cursor:pointer}footer{padding:12px 0;font-size:14px}
</style><header><small>OracleGuard · """
        + _e(report["mode"])
        + """</small><h1>"""
        + _summary(report)
        + "</h1>"
        + _scope(report)
        + hints
        + "</header><main>"
        + "".join(blocks)
        + "</main><footer>"
        + _foot(report)
        + "</footer></html>"
    )


def _location(ref):
    return dict(
        physicalLocation=dict(
            artifactLocation=dict(uri=quote(ref["path"], safe="/")),
            region=dict(startLine=ref["line"]),
        )
    )


def sarif(report):
    rules = [
        dict(id=k, shortDescription=dict(text=title), help=dict(text=hint))
        for k, (title, hint) in RULES.items()
    ]
    driver = dict(name="OracleGuard", semanticVersion=report["version"], rules=rules)
    results = []
    for r in report["findings"]:
        result: dict = dict(
            ruleId=r["rule"],
            level="warning" if r["level"] == "review" else "note",
            message=dict(text=r["message"]),
            locations=[_location(r)],
            partialFingerprints={"oracleGuard/v1": r["fingerprint"]},
        )
        if r["state"] != "current":
            result["baselineState"] = "new" if r["state"] == "new" else "unchanged"
        if r["related"]:
            result["relatedLocations"] = [
                dict(**_location(o), id=i, message=dict(text=o["symbol"]))
                for i, o in enumerate(r["related"], 1)
            ]
        results.append(result)
    notices = [dict(level="error", message=dict(text=_safe(m))) for m in _diagnostics(report)]
    run = dict(
        tool=dict(driver=driver),
        results=results,
        invocations=[dict(executionSuccessful=not notices, toolExecutionNotifications=notices)],
        properties=dict(coverage=report["coverage"], summary=report["summary"]),
    )
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [run],
    }


def render(report, fmt):
    if fmt in ("json", "sarif"):
        return json.dumps(
            report if fmt == "json" else sarif(report), indent=2, ensure_ascii=True
        )
    return {"markdown": markdown, "text": terminal, "html": html_report}[fmt](report)
