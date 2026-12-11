"""Bounded in-memory API telemetry; never retain URLs, IDs, or response bodies."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic

WINDOW_MINUTES = 1440
ENDPOINTS = frozenset(("fullStatus", "status", "lights", "pumps", "reminders",
                       "errors", "config", "debugStatus", "energyUsage", "clearray"))


def endpoint_label(method, path):
    parts = path.strip("/").split("/")
    endpoint = "other"
    if parts[0] == "accounts":
        endpoint = "accounts"
    elif parts[0] == "spas" and len(parts) >= 3 and parts[2] in ENDPOINTS:
        endpoint = parts[2]
    return f"{method if method in ('GET', 'POST', 'PATCH', 'PUT', 'DELETE') else 'OTHER'} {endpoint}"


def error_label(err):
    for candidate in (err, err.__cause__, err.__context__, *err.args):
        status = getattr(candidate, "status", None)
        if type(status) is int and 100 <= status <= 599:
            return f"{type(err).__name__} HTTP {status}"
    return type(err).__name__


@dataclass
class Bucket:
    count: int = 0
    ok: int = 0
    failed: int = 0
    interrupted: int = 0
    total_ms: float = 0.0
    max_ms: float = 0.0
    outcomes: Counter = field(default_factory=Counter)
    http_statuses: Counter = field(default_factory=Counter)

    def add(self, outcome, elapsed, status=None):
        self.count += 1
        self.ok += outcome == "success"
        self.interrupted += outcome == "interrupted"
        self.failed += outcome not in ("success", "interrupted")
        self.total_ms += elapsed
        self.max_ms = max(self.max_ms, elapsed)
        self.outcomes[outcome] += 1
        if type(status) is int and 100 <= status <= 599:
            self.http_statuses[str(status)] += 1

    def merge(self, other):
        self.count += other.count
        self.ok += other.ok
        self.failed += other.failed
        self.interrupted += other.interrupted
        self.total_ms += other.total_ms
        self.max_ms = max(self.max_ms, other.max_ms)
        self.outcomes.update(other.outcomes)
        self.http_statuses.update(other.http_statuses)

    def export(self):
        return {"requests": self.count, "successes": self.ok, "failures": self.failed,
                "interrupted": self.interrupted,
                "success_pct": round(100 * self.ok / (self.ok + self.failed), 2) if self.ok + self.failed else None,
                "mean_duration_ms": round(self.total_ms / self.count, 1) if self.count else None,
                "max_duration_ms": round(self.max_ms, 1) if self.count else None,
                "outcomes": dict(self.outcomes), "http_statuses": dict(self.http_statuses)}


class ApiTelemetry:
    """Per account session, minute buckets with a rolling approx. 24h window."""
    def __init__(self):
        self.started = monotonic()
        self.buckets = {}
        self.last_success = None
        self.last_authentication = None
        self.last_failure = None
        self.authentication_failures = 0

    def _prune(self, minute):
        cutoff = minute - WINDOW_MINUTES + 1
        for key in tuple(self.buckets):
            if key < cutoff:
                del self.buckets[key]

    def record(self, endpoint, began, outcome, status=None):
        now = monotonic()
        minute = int(now // 60)
        self._prune(minute)
        entries = self.buckets.setdefault(minute, {})
        bucket = entries.setdefault(endpoint, Bucket())
        bucket.add(outcome, max(0, (now - began) * 1000), status)
        timestamp = datetime.now(timezone.utc).isoformat()
        if outcome == "success":
            self.last_success = timestamp
            if endpoint == "POST authentication":
                self.last_authentication = timestamp
        elif outcome != "interrupted":
            self.last_failure = {"at": timestamp, "endpoint": endpoint, "outcome": outcome}
            if endpoint == "POST authentication" or status in (401, 403):
                self.authentication_failures += 1

    def snapshot(self):
        now = monotonic()
        self._prune(int(now // 60))
        totals = {}
        for entries in self.buckets.values():
            for endpoint, bucket in entries.items():
                totals.setdefault(endpoint, Bucket()).merge(bucket)
        total = Bucket()
        for bucket in totals.values():
            total.merge(bucket)
        return {"window": "last 1440 minute buckets (up to 24 hours)",
                "session_uptime_seconds": round(now - self.started),
                "last_success": self.last_success,
                "last_authentication": self.last_authentication,
                "last_failure": self.last_failure,
                "authentication_failures_since_load": self.authentication_failures,
                "total": total.export(),
                "endpoints": {key: value.export() for key, value in sorted(totals.items())}}


class SpaCommunication:
    """Last operational fullStatus result, independent of cached entity data."""
    def __init__(self):
        self.connected = None
        self.last_success = None
        self.last_attempt = None
        self.last_duration_ms = None
        self.last_error = None
        self.last_failure = None
        self.consecutive_failures = 0

    def record(self, began, error=None):
        self.last_attempt = datetime.now(timezone.utc)
        self.last_duration_ms = round((monotonic() - began) * 1000, 1)
        self.connected = error is None
        self.last_error = error
        if self.connected:
            self.last_success = self.last_attempt
            self.consecutive_failures = 0
        else:
            self.last_failure = {"at": self.last_attempt.isoformat(), "error": error}
            self.consecutive_failures += 1

    def snapshot(self):
        return {"connected": self.connected,
                "last_success": self.last_success.isoformat() if self.last_success else None,
                "last_attempt": self.last_attempt.isoformat() if self.last_attempt else None,
                "last_duration_ms": self.last_duration_ms,
                "last_error": self.last_error,
                "last_failure": self.last_failure,
                "consecutive_failures": self.consecutive_failures}
