from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional, Set

from .models import LogEntry, level_weight, normalize_level
from .parsers import parse_datetime


RELATIVE_RE = re.compile(r"^(?P<amount>\d+)(?P<unit>s|m|h|d)$", re.I)


@dataclass
class FilterSpec:
    query: Optional[str] = None
    levels: Optional[Set[str]] = None
    min_level: Optional[str] = None
    namespace: Optional[str] = None
    pod: Optional[str] = None
    container: Optional[str] = None
    service: Optional[str] = None
    since: Optional[datetime] = None
    until: Optional[datetime] = None


def parse_time_filter(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip()
    match = RELATIVE_RE.match(text)
    if match:
        amount = int(match.group("amount"))
        unit = match.group("unit").lower()
        delta = {
            "s": timedelta(seconds=amount),
            "m": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
        }[unit]
        return datetime.now(timezone.utc) - delta
    return parse_datetime(text)


def build_filter(
    query: Optional[str] = None,
    levels: Iterable[str] = (),
    min_level: Optional[str] = None,
    namespace: Optional[str] = None,
    pod: Optional[str] = None,
    container: Optional[str] = None,
    service: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
) -> FilterSpec:
    normalized_levels = {normalize_level(level) for level in levels if level}
    return FilterSpec(
        query=query.lower() if query else None,
        levels=normalized_levels or None,
        min_level=normalize_level(min_level) if min_level else None,
        namespace=namespace,
        pod=pod,
        container=container,
        service=service,
        since=parse_time_filter(since),
        until=parse_time_filter(until),
    )


def apply_filters(entries: Iterable[LogEntry], spec: FilterSpec) -> List[LogEntry]:
    return [entry for entry in entries if matches(entry, spec)]


def matches(entry: LogEntry, spec: FilterSpec) -> bool:
    if spec.query and spec.query not in entry.message.lower() and spec.query not in entry.source.lower():
        return False
    if spec.levels and normalize_level(entry.level) not in spec.levels:
        return False
    if spec.min_level and level_weight(entry.level) < level_weight(spec.min_level):
        return False
    if spec.namespace and entry.namespace != spec.namespace:
        return False
    if spec.pod and entry.pod != spec.pod:
        return False
    if spec.container and entry.container != spec.container:
        return False
    if spec.service and entry.service != spec.service:
        return False
    if spec.since and (entry.timestamp is None or entry.timestamp < spec.since):
        return False
    if spec.until and (entry.timestamp is None or entry.timestamp > spec.until):
        return False
    return True

