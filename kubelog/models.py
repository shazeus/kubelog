from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Optional


LEVEL_ORDER = {
    "TRACE": 5,
    "DEBUG": 10,
    "INFO": 20,
    "NOTICE": 25,
    "WARN": 30,
    "WARNING": 30,
    "ERROR": 40,
    "CRITICAL": 50,
    "FATAL": 50,
}

LEVEL_ALIASES = {
    "WARNING": "WARN",
    "ERR": "ERROR",
    "FATAL": "CRITICAL",
}


@dataclass
class LogEntry:
    """A normalized log record from Docker, Kubernetes, JSON, or plain text."""

    timestamp: Optional[datetime]
    level: str
    message: str
    source: str
    parser: str
    namespace: Optional[str] = None
    pod: Optional[str] = None
    container: Optional[str] = None
    service: Optional[str] = None
    stream: Optional[str] = None
    raw: str = ""
    attrs: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "level": self.level,
            "message": self.message,
            "source": self.source,
            "parser": self.parser,
            "namespace": self.namespace,
            "pod": self.pod,
            "container": self.container,
            "service": self.service,
            "stream": self.stream,
            "attrs": self.attrs,
        }


def normalize_level(value: Optional[str]) -> str:
    if not value:
        return "INFO"
    normalized = str(value).strip().upper()
    return LEVEL_ALIASES.get(normalized, normalized if normalized in LEVEL_ORDER else "INFO")


def level_weight(level: str) -> int:
    return LEVEL_ORDER.get(normalize_level(level), 20)

