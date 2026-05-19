from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

from .models import LogEntry, normalize_level


CRI_RE = re.compile(
    r"^(?P<timestamp>\S+)\s+(?P<stream>stdout|stderr)\s+(?P<tag>[FP])\s?(?P<message>.*)$"
)
LEVEL_RE = re.compile(r"\b(trace|debug|info|notice|warn|warning|error|critical|fatal|err)\b", re.I)
PLAIN_RE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\s*"
    r"(?P<bracket>\[(?P<bracket_level>[A-Za-z]+)\]\s*)?"
    r"(?P<level>TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|CRITICAL|FATAL|ERR)?[:\s-]*"
    r"(?P<message>.*)$",
    re.I,
)

JSON_MESSAGE_KEYS = ("message", "msg", "log", "event", "error")
JSON_TIME_KEYS = ("timestamp", "time", "ts", "@timestamp", "datetime")
JSON_LEVEL_KEYS = ("level", "severity", "log.level", "status")


class ParseError(ValueError):
    """Raised when a log input cannot be read."""


def parse_datetime(value: object) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None

    text = str(value).strip()
    if not text:
        return None

    if text.isdigit():
        try:
            number = float(text)
            if len(text) > 10:
                number = number / 1000
            return datetime.fromtimestamp(number, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None

    normalized = text.replace("Z", "+00:00")
    if "," in normalized:
        normalized = normalized.replace(",", ".", 1)
    try:
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        pass

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%d/%b/%Y:%H:%M:%S %z"):
        try:
            parsed = datetime.strptime(text, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed
        except ValueError:
            continue
    return None


def expand_inputs(paths: Iterable[str]) -> List[str]:
    expanded: List[str] = []
    for raw in paths:
        if raw == "-":
            expanded.append(raw)
            continue
        path = Path(raw).expanduser()
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file() and child.suffix.lower() in {".log", ".json", ".jsonl", ".txt"}:
                    expanded.append(str(child))
        else:
            expanded.append(str(path))
    return expanded


def read_entries(paths: Iterable[str], source_hint: str = "auto") -> Iterator[LogEntry]:
    expanded = expand_inputs(paths)
    if not expanded:
        if sys.stdin.isatty():
            raise ParseError("No log files were provided and stdin is empty.")
        expanded = ["-"]

    for path in expanded:
        if path == "-":
            yield from parse_lines(sys.stdin, "stdin", source_hint)
            continue

        file_path = Path(path)
        if not file_path.exists():
            raise ParseError(f"Input does not exist: {path}")
        if not file_path.is_file():
            raise ParseError(f"Input is not a file: {path}")
        with file_path.open("r", encoding="utf-8", errors="replace") as handle:
            yield from parse_lines(handle, str(file_path), source_hint)


def parse_lines(lines: Iterable[str], source_name: str, source_hint: str = "auto") -> Iterator[LogEntry]:
    metadata = metadata_from_path(source_name)
    for number, line in enumerate(lines, 1):
        raw = line.rstrip("\n")
        if not raw.strip():
            continue
        entry = parse_line(raw, source_name, metadata, source_hint)
        entry.attrs.setdefault("line", number)
        yield entry


def parse_line(
    line: str,
    source_name: str,
    metadata: Dict[str, Optional[str]],
    source_hint: str = "auto",
) -> LogEntry:
    hint = source_hint.lower()
    if hint in {"auto", "docker", "json"}:
        entry = parse_json_line(line, source_name, metadata)
        if entry and (hint == "auto" or entry.parser == hint or hint == "json"):
            return entry

    if hint in {"auto", "kubernetes", "k8s", "cri", "containerd"}:
        entry = parse_cri_line(line, source_name, metadata)
        if entry:
            return entry

    return parse_plain_line(line, source_name, metadata)


def parse_json_line(
    line: str, source_name: str, metadata: Dict[str, Optional[str]]
) -> Optional[LogEntry]:
    try:
        payload = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None

    parser = "json"
    if "log" in payload and ("time" in payload or "stream" in payload):
        parser = "docker"

    message = first_present(payload, JSON_MESSAGE_KEYS)
    if message is None:
        message = line
    if isinstance(message, (dict, list)):
        message = json.dumps(message, sort_keys=True)
    message_text = str(message).rstrip("\n")

    timestamp = parse_datetime(first_present(payload, JSON_TIME_KEYS))
    level = normalize_level(first_present(payload, JSON_LEVEL_KEYS) or infer_level(message_text))
    attrs = {
        key: value
        for key, value in payload.items()
        if key not in set(JSON_MESSAGE_KEYS + JSON_TIME_KEYS + JSON_LEVEL_KEYS)
    }
    kubernetes = payload.get("kubernetes") if isinstance(payload.get("kubernetes"), dict) else {}
    stream = str(payload.get("stream")) if payload.get("stream") is not None else metadata.get("stream")
    namespace = string_or_none(payload.get("namespace") or kubernetes.get("namespace_name"))
    pod = string_or_none(payload.get("pod") or payload.get("pod_name") or kubernetes.get("pod_name"))
    container = string_or_none(
        payload.get("container") or payload.get("container_name") or kubernetes.get("container_name")
    )
    service = string_or_none(payload.get("service") or payload.get("app") or payload.get("logger"))

    return LogEntry(
        timestamp=timestamp,
        level=level,
        message=message_text,
        source=source_name,
        parser=parser,
        namespace=namespace or metadata.get("namespace"),
        pod=pod or metadata.get("pod"),
        container=container or metadata.get("container"),
        service=service or metadata.get("service"),
        stream=stream,
        raw=line,
        attrs=attrs,
    )


def parse_cri_line(
    line: str, source_name: str, metadata: Dict[str, Optional[str]]
) -> Optional[LogEntry]:
    match = CRI_RE.match(line)
    if not match:
        return None
    message = match.group("message")
    return LogEntry(
        timestamp=parse_datetime(match.group("timestamp")),
        level=normalize_level(infer_level(message)),
        message=message,
        source=source_name,
        parser="kubernetes",
        namespace=metadata.get("namespace"),
        pod=metadata.get("pod"),
        container=metadata.get("container"),
        service=metadata.get("service"),
        stream=match.group("stream"),
        raw=line,
        attrs={"tag": match.group("tag")},
    )


def parse_plain_line(line: str, source_name: str, metadata: Dict[str, Optional[str]]) -> LogEntry:
    match = PLAIN_RE.match(line)
    timestamp = None
    level = infer_level(line)
    message = line
    if match:
        timestamp = parse_datetime(match.group("timestamp"))
        level = match.group("bracket_level") or match.group("level") or level
        message = match.group("message") or line
    return LogEntry(
        timestamp=timestamp,
        level=normalize_level(level),
        message=message.strip(),
        source=source_name,
        parser="plain",
        namespace=metadata.get("namespace"),
        pod=metadata.get("pod"),
        container=metadata.get("container"),
        service=metadata.get("service"),
        raw=line,
    )


def metadata_from_path(source_name: str) -> Dict[str, Optional[str]]:
    if source_name == "stdin":
        return {"service": "stdin", "namespace": None, "pod": None, "container": None, "stream": None}

    path = Path(source_name)
    service = path.stem
    namespace = pod = container = None
    parts = path.parts

    if "pods" in parts:
        try:
            pod_dir = parts[parts.index("pods") + 1]
            pieces = pod_dir.split("_")
            if len(pieces) >= 2:
                namespace, pod = pieces[0], pieces[1]
            container = parts[parts.index("pods") + 2]
        except (IndexError, ValueError):
            pass

    name_parts = path.stem.replace("-", "_").split("_")
    if not namespace and len(name_parts) >= 3:
        namespace, pod, container = name_parts[0], name_parts[1], "_".join(name_parts[2:])
    if not service:
        service = container or pod or path.name
    return {
        "service": service,
        "namespace": namespace,
        "pod": pod,
        "container": container,
        "stream": None,
    }


def infer_level(message: str) -> str:
    match = LEVEL_RE.search(message)
    return normalize_level(match.group(1) if match else "INFO")


def first_present(payload: Dict[str, object], keys: Tuple[str, ...]) -> Optional[object]:
    for key in keys:
        if key in payload and payload[key] not in (None, ""):
            return payload[key]
    return None


def string_or_none(value: object) -> Optional[str]:
    if value is None or value == "":
        return None
    return str(value)
