from __future__ import annotations

import csv
import html
import json
import sys
from pathlib import Path
from typing import Iterable, List, Optional

from .models import LogEntry
from .summaries import summarize


FIELDS = [
    "timestamp",
    "level",
    "message",
    "source",
    "parser",
    "namespace",
    "pod",
    "container",
    "service",
    "stream",
]


def export_entries(entries: Iterable[LogEntry], output_format: str, out: Optional[str] = None) -> Optional[str]:
    rows = list(entries)
    output_format = output_format.lower()
    if output_format == "json":
        output_format = "jsonl"

    if output_format == "jsonl":
        content = "\n".join(json.dumps(entry.to_dict(), ensure_ascii=False) for entry in rows)
    elif output_format == "csv":
        content = render_csv(rows)
    elif output_format == "html":
        content = render_html(rows)
    else:
        raise ValueError("Format must be one of: jsonl, csv, html")

    if out and out != "-":
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content + ("\n" if content and output_format != "html" else ""), encoding="utf-8")
        return str(path)
    sys.stdout.write(content)
    if content and not content.endswith("\n"):
        sys.stdout.write("\n")
    return None


def render_csv(entries: List[LogEntry]) -> str:
    from io import StringIO

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    for entry in entries:
        row = entry.to_dict()
        writer.writerow({field: row.get(field) for field in FIELDS})
    return buffer.getvalue().rstrip("\n")


def render_html(entries: List[LogEntry]) -> str:
    summary = summarize(entries)
    rows = "\n".join(
        "<tr>"
        f"<td>{html.escape(entry.timestamp.isoformat() if entry.timestamp else '')}</td>"
        f"<td class='level level-{html.escape(entry.level.lower())}'>{html.escape(entry.level)}</td>"
        f"<td>{html.escape(entry.service or entry.container or entry.source)}</td>"
        f"<td>{html.escape(entry.message)}</td>"
        f"<td>{html.escape(entry.source)}</td>"
        "</tr>"
        for entry in entries
    )
    level_items = "".join(
        f"<li><strong>{html.escape(str(level))}</strong><span>{count}</span></li>"
        for level, count in summary["levels"].most_common()
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Kubelog Report</title>
  <style>
    :root {{ color-scheme: light dark; font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
    body {{ margin: 0; background: #f6f7f9; color: #15171a; }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 32px 20px; }}
    h1 {{ margin: 0 0 8px; font-size: 28px; }}
    .meta {{ color: #5d6673; margin-bottom: 24px; }}
    .grid {{ display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); margin-bottom: 24px; }}
    .panel {{ background: #fff; border: 1px solid #dde2e8; border-radius: 8px; padding: 16px; }}
    .metric {{ font-size: 30px; font-weight: 700; }}
    ul {{ list-style: none; margin: 0; padding: 0; }}
    li {{ display: flex; justify-content: space-between; gap: 16px; padding: 6px 0; border-bottom: 1px solid #edf0f3; }}
    table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #dde2e8; border-radius: 8px; overflow: hidden; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid #edf0f3; text-align: left; vertical-align: top; }}
    th {{ background: #eef2f6; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
    .level-error, .level-critical {{ color: #b42318; font-weight: 700; }}
    .level-warn {{ color: #b54708; font-weight: 700; }}
    .level-debug {{ color: #344054; }}
    @media (prefers-color-scheme: dark) {{
      body {{ background: #111417; color: #eef2f6; }}
      .meta {{ color: #a9b2bf; }}
      .panel, table {{ background: #181c20; border-color: #303741; }}
      th {{ background: #252b33; }}
      th, td, li {{ border-color: #303741; }}
    }}
  </style>
</head>
<body>
  <main>
    <h1>Kubelog Report</h1>
    <p class="meta">{html.escape(str(summary["first_seen"] or "no timestamps"))} to {html.escape(str(summary["last_seen"] or "no timestamps"))}</p>
    <section class="grid">
      <div class="panel"><div>Total entries</div><div class="metric">{summary["total"]}</div></div>
      <div class="panel"><div>Sources</div><div class="metric">{len(summary["sources"])}</div></div>
      <div class="panel"><div>Services</div><div class="metric">{len(summary["services"])}</div></div>
      <div class="panel"><div>Levels</div><ul>{level_items}</ul></div>
    </section>
    <table>
      <thead><tr><th>Time</th><th>Level</th><th>Service</th><th>Message</th><th>Source</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </main>
</body>
</html>"""

