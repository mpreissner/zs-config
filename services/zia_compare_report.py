"""Render a tenant comparison as one self-contained HTML file.

No scripts and no external assets, so the file can be mailed around or printed to
PDF from any browser.  Every value comes from tenant configuration and is escaped.
"""

import json
from datetime import datetime, timezone
from html import escape

_CSS = """
body{font:14px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1a202c;
  max-width:1100px;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem;margin-bottom:.25rem}h2{font-size:1.15rem;margin-top:2rem;
  border-bottom:2px solid #cbd5e0;padding-bottom:.25rem}h3{font-size:.95rem;margin:1rem 0 .4rem}
table{border-collapse:collapse;width:100%;margin-bottom:1rem}
th,td{border:1px solid #e2e8f0;padding:.3rem .5rem;text-align:left;vertical-align:top;
  overflow-wrap:anywhere}th{background:#f7fafc}
td.n{text-align:right;width:6.5rem}.muted{color:#718096}.val{white-space:pre-wrap;
  font:12px ui-monospace,Menlo,monospace}
@media print{body{max-width:none;margin:0;font-size:11px}h2,h3{break-after:avoid}
  tr{break-inside:avoid}th{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""

_NOTES = {
    "ZIA": "Credentials are never stored, so a difference between them cannot be detected.",
    "ZPA": "Enrolled connectors and edges, directory data, administrators and keys are not compared.",
}

_COLUMNS = (
    ("identical", "Identical"),
    ("meta_mismatch", "Metadata mismatch"),
    ("functional_diff", "Functional difference"),
    ("only_a", "Only in A"),
    ("only_b", "Only in B"),
    ("order_diff", "Order differs"),
)


def _label(resource_type: str) -> str:
    return resource_type.replace("_", " ").capitalize()


def _value(value) -> str:
    if value is None or value == [] or value == "":
        return '<span class="muted">not set</span>'
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        text = "\n".join(value)
    elif isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, indent=1, sort_keys=True, default=str)
    return f'<span class="val">{escape(text)}</span>'


def _table(headers: list, rows: list) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _name(item: dict) -> str:
    note = ' <span class="muted">(Zscaler-managed)</span>' if item.get("managed") else ""
    return escape(str(item["name"])) + note


def _section(entry: dict, a: str, b: str) -> str:
    parts = [f"<h2>{escape(_label(entry['type']))}</h2>"]
    if entry["functional_diff"]:
        parts.append("<h3>Functional differences</h3>")
        for diff in entry["functional_diff"]:
            rows = []
            for change in diff["changes"]:
                field = escape(change["field"])
                if change["list"]:
                    field += ' <span class="muted">(entries unique to each side)</span>'
                rows.append([field, _value(change["a"]), _value(change["b"])])
            for meta in diff["meta"]:
                rows.append(
                    [
                        escape(meta["field"]) + ' <span class="muted">(metadata)</span>',
                        _value(meta["a"]),
                        _value(meta["b"]),
                    ]
                )
            parts.append(f"<p><strong>{_name(diff)}</strong></p>")
            parts.append(_table(["Setting", a, b], rows))
    if entry["meta_mismatch"]:
        parts.append("<h3>Functionally identical, metadata mismatch</h3>")
        rows = [
            [escape(item["name_a"]), escape(m["field"]), _value(m["a"]), _value(m["b"])]
            for item in entry["meta_mismatch"]
            for m in item["fields"]
        ]
        parts.append(_table(["Object", "Field", a, b], rows))
    for key, tenant in (("only_a", a), ("only_b", b)):
        if entry[key]:
            parts.append(f"<h3>Only in {escape(tenant)}</h3>")
            parts.append(_table(["Name"], [[_name(item)] for item in entry[key]]))
    if entry["order_diff"]:
        parts.append("<h3>Evaluated in a different order</h3>")
        rows = [
            [escape(item["name"]), str(item["order_a"]), str(item["order_b"])]
            for item in entry["order_diff"]
        ]
        parts.append(_table(["Rule", f"Order in {a}", f"Order in {b}"], rows))
    return "".join(parts)


def render_html(result: dict, product: str = "ZIA") -> str:
    a, b = result["tenant_a"], result["tenant_b"]
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    summary_rows = [
        [escape(_label(t["type"]))]
        + [str(t[key] if key == "identical" else len(t[key])) for key, _ in _COLUMNS]
        for t in result["types"]
    ]
    summary_rows.append(
        ["<strong>Total</strong>"]
        + [f"<strong>{result['summary'][key]}</strong>" for key, _ in _COLUMNS]
    )

    differing = [t for t in result["types"] if any(t[key] for key, _ in _COLUMNS[1:])]

    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; "
        "style-src 'unsafe-inline'\">",
        f"<title>{product} comparison: {escape(a['name'])} vs {escape(b['name'])}</title>",
        f"<style>{_CSS}</style></head><body>",
        f"<h1>{product} configuration comparison</h1>",
        _table(
            ["", "Tenant", "Last import"],
            [
                [side, escape(t["name"]), escape(t["imported_at"] or "unknown")]
                for side, t in (("A", a), ("B", b))
            ],
        ),
        f"<p class='muted'>Generated {generated} from imported configuration. Names, descriptions "
        f"and ids do not affect whether two objects are functionally identical. {_NOTES[product]}</p>",
        "<h2>Summary</h2>",
        _table(["Area"] + [label for _, label in _COLUMNS], summary_rows),
    ]
    if not differing:
        parts.append("<p>No differences found in the areas compared.</p>")
    parts += [_section(t, a["name"], b["name"]) for t in differing]
    if result["not_compared"]:
        parts.append("<h2>Not compared</h2>")
        parts.append(
            _table(
                ["Area", a["name"], b["name"]],
                [
                    [escape(_label(n["type"])), escape(n["a"] or "ok"), escape(n["b"] or "ok")]
                    for n in result["not_compared"]
                ],
            )
        )
    parts.append("</body></html>")
    return "".join(parts)
