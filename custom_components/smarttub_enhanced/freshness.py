"""Conservative, session-local evidence from operational fullStatus responses."""

from collections import deque
from datetime import UTC, datetime

from .thermal_tracking import stamp

STALE_SECONDS = 3600


def _iso(value):
    return value.isoformat() if value is not None else None


class Freshness:
    """No known SmartTub field is a guaranteed periodic heartbeat."""

    def __init__(self):
        self.status_at = self.water_at = self.cloud_at = None
        self.signal_at = self.online_at = self.latest_field_at = None
        self.online = self.command_failure_at = None
        self._newest = self._suspect_at = self._suspect_reason = None
        self.unchanged = 0
        self.classification = "unknown"
        self.reason = "no_response"
        self.transitions = deque(maxlen=20)

    @property
    def stale(self) -> bool | None:
        return {"fresh": False, "suspected_stale": True}.get(self.classification)

    @property
    def suspect_snapshot(self) -> bool:
        return self.stale is True or self.reason == "status_regressed"

    @property
    def pause_learning(self) -> bool:
        return self.suspect_snapshot or self.reason in (
            "inconsistent_timestamps",
            "invalid_status_timestamp",
        )

    def age(self, now: datetime) -> int | None:
        if self.status_at is None or now < self.status_at:
            return None
        return int((now - self.status_at).total_seconds())

    def _classify(self, now, classification, reason):
        if self.classification != classification:
            self.transitions.append(
                {
                    "at": _iso(now),
                    "from": self.classification,
                    "to": classification,
                    "reason": reason,
                }
            )
        self.classification, self.reason = classification, reason

    def unavailable(self):
        self.unchanged = 0
        self._classify(datetime.now(UTC), "unknown", "operational_request_failed")

    def observe(self, properties, now: datetime, command_failure_at=None):
        """Assess one successful response. Never count optimistic UI updates."""
        self.cloud_at = now
        previous = None if self.reason == "operational_request_failed" else self.status_at
        status = stamp(properties.get("lastUpdated"))
        self.status_at = status if status and status <= now else None
        water = properties.get("water")
        signal = properties.get("signal")
        fields = properties.get("fieldsLastUpdated")
        fields = fields if isinstance(fields, dict) else {}
        self.water_at = (
            stamp(water.get("temperatureLastUpdated")) if isinstance(water, dict) else None
        )
        self.signal_at = stamp(signal.get("updateAt")) if isinstance(signal, dict) else None
        self.online_at = stamp(fields.get("online"))
        self.online = properties.get("online") if type(properties.get("online")) is bool else None
        self.command_failure_at = command_failure_at
        # Individual change times can contradict an old snapshot. Neither
        # cellular metadata nor a cached online flag proves live connectivity.
        self.latest_field_at = max(
            (
                t
                for key, value in fields.items()
                if key not in ("online", "signal") and (t := stamp(value))
            ),
            default=None,
        )
        self.unchanged = self.unchanged + 1 if self.status_at and previous == status else 0
        if self.status_at is None:
            return self._classify(now, "unknown", "invalid_status_timestamp")
        regressed = self._newest is not None and status < self._newest
        if not regressed:
            self._newest = status
        age = self.age(now)
        if any(
            t and (t > now or (age >= STALE_SECONDS and (now - t).total_seconds() < STALE_SECONDS))
            for t in (self.latest_field_at, self.water_at)
        ):
            return self._classify(now, "unknown", "inconsistent_timestamps")
        if age < STALE_SECONDS:
            if regressed:
                return self._classify(now, "unknown", "status_regressed")
            self._suspect_at = self._suspect_reason = None
            return self._classify(now, "fresh", "recent_status")
        if self._suspect_at == status:
            return self._classify(now, "suspected_stale", self._suspect_reason)
        if self.unchanged:
            if regressed:
                reason = "repeated_older_snapshot"
            elif self.online is False:
                reason = "old_status_and_reported_offline"
            elif (
                command_failure_at
                and status < command_failure_at <= now
                and (now - command_failure_at).total_seconds() <= STALE_SECONDS
            ):
                reason = "old_status_and_unconfirmed_write"
            else:
                return self._classify(now, "unknown", "old_status_may_be_idle")
            self._suspect_at, self._suspect_reason = status, reason
            return self._classify(now, "suspected_stale", reason)
        self._classify(now, "unknown", "status_regressed" if regressed else "old_status_unverified")

    def attributes(self):
        """Freeze ages at receipt for attributes so command UI changes cause no churn."""
        return {
            "last_successful_cloud_response": _iso(self.cloud_at),
            "last_spa_status_update": _iso(self.status_at),
            "spa_status_age_seconds": self.age(self.cloud_at) if self.cloud_at else None,
            "water_temperature_updated": _iso(self.water_at),
            "stale_threshold_seconds": STALE_SECONDS,
            "freshness": self.classification,
            "reason": self.reason,
            "timestamp_source": "lastUpdated",
            "unchanged_status_responses": self.unchanged,
            "last_unconfirmed_write": _iso(self.command_failure_at),
            "reported_online": self.online,
            "physical_connectivity": "unknown",
        }

    def diagnostics(self):
        return {
            **self.attributes(),
            "current_age_seconds": self.age(datetime.now(UTC)),
            "online_updated": _iso(self.online_at),
            "signal_updated": _iso(self.signal_at),
            "latest_field_update": _iso(self.latest_field_at),
            "newest_status_seen": _iso(self._newest),
            "transitions": list(self.transitions),
        }
