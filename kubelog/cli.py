from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Iterable, List, Sequence

import click
from rich.console import Console
from rich.table import Table

from . import __version__
from .exporters import export_entries
from .filters import apply_filters, build_filter
from .models import LogEntry
from .parsers import ParseError, parse_lines, read_entries
from .server import create_app
from .summaries import bucket_counts, compare_entries, group_counts, summarize, top_messages


console = Console()


SOURCE_TYPES = click.Choice(["auto", "docker", "kubernetes", "k8s", "cri", "containerd", "json", "plain"])


def common_filter_options(function):
    options = [
        click.option("--query", "-q", help="Only include entries containing this text."),
        click.option("--level", "levels", multiple=True, help="Include only this level. Can be repeated."),
        click.option("--min-level", type=click.Choice(["TRACE", "DEBUG", "INFO", "NOTICE", "WARN", "ERROR", "CRITICAL"], case_sensitive=False), help="Minimum severity to include."),
        click.option("--namespace", help="Filter Kubernetes namespace."),
        click.option("--pod", help="Filter Kubernetes pod."),
        click.option("--container", help="Filter container name."),
        click.option("--service", help="Filter service/logger name."),
        click.option("--since", help="Start time as ISO timestamp or relative value like 15m, 2h, 1d."),
        click.option("--until", help="End time as ISO timestamp."),
    ]
    for option in reversed(options):
        function = option(function)
    return function


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="kubelog")
def main() -> None:
    """Aggregate, inspect, export, and preview Docker/Kubernetes logs."""


@main.command()
@click.argument("paths", nargs=-1, type=click.Path())
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@common_filter_options
@click.option("--json-output", is_flag=True, help="Print machine-readable summary JSON.")
def inspect(paths: Sequence[str], source: str, json_output: bool, **filters: object) -> None:
    """Inspect log sources, parsers, levels, services, and time ranges."""
    entries = load_entries(paths, source, filters)
    summary = summarize(entries)
    if json_output:
        printable = {key: dict(value) if hasattr(value, "items") else value for key, value in summary.items()}
        click.echo(json.dumps(printable, indent=2, sort_keys=True))
        return

    console.print(f"[bold]Entries:[/bold] {summary['total']}")
    console.print(f"[bold]Time range:[/bold] {summary['first_seen'] or 'n/a'} -> {summary['last_seen'] or 'n/a'}")
    render_counter_table("Levels", summary["levels"])
    render_counter_table("Parsers", summary["parsers"])
    render_counter_table("Services", summary["services"])
    render_counter_table("Sources", summary["sources"], limit=8)
    render_counter_table("Top messages", top_messages(entries, limit=8), limit=8)


@main.command()
@click.argument("paths", nargs=-1, type=click.Path())
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@common_filter_options
@click.option("--limit", default=100, show_default=True, help="Maximum rows to print.")
@click.option("--format", "output_format", type=click.Choice(["table", "json", "jsonl"], case_sensitive=False), default="table", show_default=True)
def collect(paths: Sequence[str], source: str, limit: int, output_format: str, **filters: object) -> None:
    """Collect normalized logs from files, directories, or stdin."""
    entries = load_entries(paths, source, filters)
    limited = entries[:limit]
    if output_format.lower() in {"json", "jsonl"}:
        for entry in limited:
            click.echo(json.dumps(entry.to_dict(), ensure_ascii=False))
        return
    render_entries_table(limited)
    if len(entries) > limit:
        console.print(f"[dim]Showing {limit} of {len(entries)} entries. Increase --limit to print more.[/dim]")


@main.command()
@click.argument("paths", nargs=-1, type=click.Path())
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@common_filter_options
@click.option("--by", type=click.Choice(["level", "parser", "source", "namespace", "pod", "container", "service", "stream"]), default="level", show_default=True)
@click.option("--bucket", type=click.Choice(["1m", "5m", "15m", "1h", "6h", "1d"]), help="Aggregate by time bucket instead of --by.")
@click.option("--json-output", is_flag=True, help="Print machine-readable counts JSON.")
def aggregate(paths: Sequence[str], source: str, by: str, bucket: str, json_output: bool, **filters: object) -> None:
    """Aggregate logs by level, source, Kubernetes metadata, or time bucket."""
    entries = load_entries(paths, source, filters)
    if bucket:
        counts = bucket_counts(entries, bucket)
        if json_output:
            click.echo(json.dumps({"bucket": bucket, "counts": [{"value": value, "count": count} for value, count in counts]}, indent=2, sort_keys=True))
            return
        table = Table(title=f"Entries per {bucket}")
        table.add_column("Bucket")
        table.add_column("Count", justify="right")
        for value, count in counts:
            table.add_row(value, str(count))
        console.print(table)
        return
    counts = group_counts(entries, by)
    if json_output:
        click.echo(
            json.dumps(
                {
                    "by": by,
                    "counts": [{"value": value, "count": count} for value, count in counts.most_common()],
                },
                indent=2,
                sort_keys=True,
            )
        )
        return
    render_counter_table(f"Counts by {by}", counts)


@main.command()
@click.argument("query")
@click.argument("paths", nargs=-1, type=click.Path())
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@common_filter_options
@click.option("--limit", default=100, show_default=True, help="Maximum matches to print.")
@click.option("--json-output", is_flag=True, help="Print machine-readable matches JSON.")
def search(query: str, paths: Sequence[str], source: str, limit: int, json_output: bool, **filters: object) -> None:
    """Search normalized logs by message or source path."""
    filters["query"] = query
    entries = load_entries(paths, source, filters)
    limited = entries[:limit]
    if json_output:
        click.echo(
            json.dumps(
                {
                    "query": query,
                    "matches": [entry.to_dict() for entry in limited],
                    "total_matches": len(entries),
                    "returned_matches": len(limited),
                },
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
            )
        )
        return
    render_entries_table(limited)
    console.print(f"[bold]{len(entries)}[/bold] match(es)")


@main.command()
@click.argument("paths", nargs=-1, type=click.Path())
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@common_filter_options
@click.option("--follow", "-f", is_flag=True, help="Keep polling files for appended lines.")
@click.option("--interval", default=1.0, show_default=True, help="Polling interval for --follow.")
@click.option("--limit", default=50, show_default=True, help="Initial number of entries to show.")
def tail(paths: Sequence[str], source: str, follow: bool, interval: float, limit: int, **filters: object) -> None:
    """Print the newest log entries and optionally follow appended file logs."""
    entries = load_entries(paths, source, filters)
    render_entries_table(entries[-limit:])
    if not follow:
        return
    if not paths or "-" in paths:
        raise click.ClickException("--follow requires one or more real files.")

    offsets = {}
    for raw_path in paths:
        path = Path(raw_path)
        offsets[path] = path.stat().st_size if path.exists() else 0

    spec = build_filter(**filters)
    try:
        while True:
            for path, offset in list(offsets.items()):
                if not path.exists():
                    continue
                with path.open("r", encoding="utf-8", errors="replace") as handle:
                    handle.seek(offset)
                    new_lines = handle.readlines()
                    offsets[path] = handle.tell()
                new_entries = list(parse_lines(new_lines, str(path), source))
                for entry in apply_filters(new_entries, spec):
                    render_entries_table([entry])
            time.sleep(interval)
    except KeyboardInterrupt:
        console.print("[dim]Stopped tailing.[/dim]")


@main.command()
@click.argument("paths", nargs=-1, type=click.Path())
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@common_filter_options
@click.option("--format", "output_format", type=click.Choice(["jsonl", "json", "csv", "html"], case_sensitive=False), required=True, help="Export format.")
@click.option("--out", "-o", help="Output file. Defaults to stdout.")
def export(paths: Sequence[str], source: str, output_format: str, out: str, **filters: object) -> None:
    """Export normalized logs as JSONL, CSV, or HTML."""
    entries = load_entries(paths, source, filters)
    written = export_entries(entries, output_format, out)
    if written:
        console.print(f"[green]Exported {len(entries)} entries to {written}[/green]")


@main.command()
@click.argument("paths", nargs=-1, type=click.Path())
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@common_filter_options
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8765, show_default=True)
@click.option("--debug", is_flag=True, help="Run Flask in debug mode.")
def serve(paths: Sequence[str], source: str, host: str, port: int, debug: bool, **filters: object) -> None:
    """Start a local Flask preview server for log dashboards."""
    entries = load_entries(paths, source, filters)
    app = create_app(entries)
    console.print(f"[green]Serving {len(entries)} entries at http://{host}:{port}[/green]")
    app.run(host=host, port=port, debug=debug)


@main.command()
@click.argument("left", type=click.Path(exists=True, dir_okay=False))
@click.argument("right", type=click.Path(exists=True, dir_okay=False))
@click.option("--source", type=SOURCE_TYPES, default="auto", show_default=True, help="Input parser hint.")
@click.option("--by", type=click.Choice(["level", "parser", "source", "namespace", "pod", "container", "service", "stream"]), default="level", show_default=True)
def compare(left: str, right: str, source: str, by: str) -> None:
    """Compare two log files by level, parser, source, or Kubernetes metadata."""
    left_entries = list(read_entries([left], source))
    right_entries = list(read_entries([right], source))
    table = Table(title=f"Comparison by {by}")
    table.add_column(by.title())
    table.add_column(Path(left).name, justify="right")
    table.add_column(Path(right).name, justify="right")
    table.add_column("Delta", justify="right")
    for row in compare_entries(left_entries, right_entries, by):
        delta = int(row["delta"])
        style = "green" if delta < 0 else "red" if delta > 0 else None
        table.add_row(str(row[by]), str(row["left"]), str(row["right"]), str(delta), style=style)
    console.print(table)


def load_entries(paths: Sequence[str], source: str, filters: dict) -> List[LogEntry]:
    try:
        entries = list(read_entries(paths, source))
    except ParseError as exc:
        raise click.ClickException(str(exc)) from exc
    spec = build_filter(**filters)
    return apply_filters(entries, spec)


def render_counter_table(title: str, counter, limit: int = 20) -> None:
    table = Table(title=title)
    table.add_column("Value")
    table.add_column("Count", justify="right")
    if not counter:
        table.add_row("(none)", "0")
    else:
        for value, count in counter.most_common(limit):
            table.add_row(str(value), str(count))
    console.print(table)


def render_entries_table(entries: Iterable[LogEntry]) -> None:
    rows = list(entries)
    table = Table(title="Logs")
    table.add_column("Time", overflow="fold", max_width=26)
    table.add_column("Level", width=9)
    table.add_column("Service", overflow="fold", max_width=24)
    table.add_column("Message", overflow="fold")
    table.add_column("Source", overflow="fold", max_width=32)
    for entry in rows:
        level_style = {
            "ERROR": "red",
            "CRITICAL": "bold red",
            "WARN": "yellow",
            "DEBUG": "dim",
        }.get(entry.level, "")
        table.add_row(
            entry.timestamp.isoformat() if entry.timestamp else "",
            f"[{level_style}]{entry.level}[/]" if level_style else entry.level,
            entry.service or entry.container or "",
            entry.message,
            entry.source,
        )
    console.print(table)
