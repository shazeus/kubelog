from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from .models import LogEntry


BUCKET_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "6h": 21600,
    "1d": 86400,
}


def summarize(entries: Iterable[LogEntry]) -> Dict[str, object]:
    rows = list(entries)
    timestamps = [entry.timestamp for entry in rows if entry.timestamp is not None]
    return {
        "total": len(rows),
        "first_seen": min(timestamps).isoformat() if timestamps else None,
        "last_seen": max(timestamps).isoformat() if timestamps else None,
        "levels": Counter(entry.level for entry in rows),
        "parsers": Counter(entry.parser for entry in rows),
        "sources": Counter(entry.source for entry in rows),
        "namespaces": Counter(entry.namespace for entry in rows if entry.namespace),
        "pods": Counter(entry.pod for entry in rows if entry.pod),
        "containers": Counter(entry.container for entry in rows if entry.container),
        "services": Counter(entry.service for entry in rows if entry.service),
        "streams": Counter(entry.stream for entry in rows if entry.stream),
    }


def group_counts(entries: Iterable[LogEntry], by: str) -> Counter:
    valid = {"level", "parser", "source", "namespace", "pod", "container", "service", "stream"}
    if by not in valid:
        raise ValueError(f"Unsupported group field: {by}")
    counter = Counter()
    for entry in entries:
        value = getattr(entry, by) or "(none)"
        counter[value] += 1
    return counter


def bucket_counts(entries: Iterable[LogEntry], every: str = "1m") -> List[Tuple[str, int]]:
    seconds = BUCKET_SECONDS.get(every)
    if seconds is None:
        raise ValueError("Bucket must be one of: " + ", ".join(sorted(BUCKET_SECONDS)))

    buckets: Dict[datetime, int] = defaultdict(int)
    for entry in entries:
        if entry.timestamp is None:
            continue
        timestamp = entry.timestamp.astimezone(timezone.utc)
        bucket_start = int(timestamp.timestamp()) // seconds * seconds
        buckets[datetime.fromtimestamp(bucket_start, timezone.utc)] += 1
    return [(bucket.isoformat(), count) for bucket, count in sorted(buckets.items())]


def compare_entries(left: List[LogEntry], right: List[LogEntry], by: str = "level") -> List[Dict[str, object]]:
    left_counts = group_counts(left, by)
    right_counts = group_counts(right, by)
    rows: List[Dict[str, object]] = []
    for key in sorted(set(left_counts) | set(right_counts)):
        left_value = left_counts.get(key, 0)
        right_value = right_counts.get(key, 0)
        rows.append(
            {
                by: key,
                "left": left_value,
                "right": right_value,
                "delta": right_value - left_value,
            }
        )
    return rows


def top_messages(entries: Iterable[LogEntry], limit: int = 10) -> Counter:
    normalized = Counter()
    for entry in entries:
        message = " ".join(entry.message.split())
        if message:
            normalized[message[:180]] += 1
    return Counter(dict(normalized.most_common(limit)))

