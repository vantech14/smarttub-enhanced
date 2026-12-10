"""Observed thermal performance from distinct UTC water-temperature samples."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from math import isfinite
from statistics import median

OPTION_THERMAL = "thermal_monitoring_enabled"
MAX_POLL_GAP = 300
MAX_STATUS_AGE = 21600
MAX_TEMP_AGE = 21600
MAX_HEATING_ETA_TEMP_AGE = 5400
MIN_SAMPLE_SECONDS = 900
MAX_SAMPLE_SECONDS = 21600
HISTORY_DAYS = 14


def number(value):
    return value if type(value) in (float, int) and isfinite(value) else None


def valid_temperature(value):
    value = number(value)
    return value if value is not None and -5 <= value <= 55 else None


def stamp(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return result.astimezone(timezone.utc) if result.tzinfo is not None else None


class ThermalHistory:
    """Learn from uninterrupted observed heating/idle segments, not repeated cache."""
    def __init__(self, raw=None):
        self.rates = []
        for item in (raw or {}).get("rates", []) if isinstance(raw, dict) else []:
            if not isinstance(item, dict):
                continue
            t, r, span = stamp(item.get("at")), number(item.get("rate")), number(item.get("seconds"))
            mode = item.get("mode")
            if t is not None and r is not None and span is not None and mode in ("ON", "OFF") and MIN_SAMPLE_SECONDS <= span <= MAX_SAMPLE_SECONDS and 0 < r <= 10:
                self.rates.append({"at": t.isoformat(), "mode": mode, "rate": r, "seconds": span})
        self.rates = self.rates[-1024:]
        self.last_poll = None
        self.mode = None
        self.regime_start = None
        self.anchor = None
        self.last_sample = None
        self.water = None
        self.target = None
        self.water_at = None
        self.status_at = None
        self.learning_status = "awaiting_operational_snapshot"
        self.rejection_counts = Counter()

    def export(self):
        return {"rates": list(self.rates)}

    def disconnect(self, reason="operational_poll_failed"):
        self.last_poll = self.mode = self.regime_start = self.anchor = None
        self.reject(reason)

    def reject(self, reason):
        self.learning_status = reason
        self.rejection_counts[reason] += 1

    def diagnostics(self):
        return {
            "thermal_learning_status": self.learning_status,
            "thermal_rejection_counts": dict(self.rejection_counts),
            "last_spa_status_at": self.status_at.isoformat() if self.status_at else None,
            "last_water_sample_at": self.water_at.isoformat() if self.water_at else None,
            "observed_heater_state": self.mode,
        }

    def observe(self, properties, now):
        """Return whether persistent rate history changed."""
        cutoff = now - timedelta(days=HISTORY_DAYS)
        before = len(self.rates)
        self.rates = [x for x in self.rates if cutoff <= stamp(x["at"]) <= now]
        changed = before != len(self.rates)
        water = properties.get("water")
        water = water if isinstance(water, dict) else {}
        # Only successful operational fullStatus snapshots reach observe().
        # API success is not proof that physical spa data is fresh.
        self.status_at = stamp(properties.get("lastUpdated"))
        self.water = valid_temperature(water.get("temperature"))
        self.target = valid_temperature(properties.get("setTemperature"))
        self.water_at = stamp(water.get("temperatureLastUpdated"))
        mode = properties.get("heater")
        reason = None
        if properties.get("online") is False:
            reason = "spa_reports_offline"
        elif mode not in ("ON", "OFF"):
            reason = "invalid_heater_state"
        elif self.status_at is None or not 0 <= (now - self.status_at).total_seconds() <= MAX_STATUS_AGE:
            reason = "missing_or_stale_spa_status"
        elif self.water is None or self.water_at is None:
            reason = "missing_water_sample"
        elif not 0 <= (now - self.water_at).total_seconds() <= MAX_TEMP_AGE:
            reason = "stale_or_future_water_sample"
        if reason:
            self.disconnect(reason)
            return changed
        if (self.last_poll is None or mode != self.mode
                or not 0 <= (now - self.last_poll).total_seconds() <= MAX_POLL_GAP):
            self.regime_start, self.anchor = now, None
        self.last_poll, self.mode = now, mode
        if self.last_sample is not None and self.water_at <= self.last_sample:
            self.learning_status = "awaiting_new_water_sample"
            return changed
        self.last_sample = self.water_at
        if self.water_at < self.regime_start:
            self.learning_status = "awaiting_sample_in_current_heater_state"
            return changed
        if self.anchor is None:
            self.anchor = (self.water_at, self.water)
            self.learning_status = "learning_heating" if mode == "ON" else "learning_cooling"
            return changed
        old_at, old_temp = self.anchor
        span = (self.water_at - old_at).total_seconds()
        if span < MIN_SAMPLE_SECONDS:
            self.learning_status = "awaiting_minimum_sample_interval"
            return changed
        self.anchor = (self.water_at, self.water)
        if span > MAX_SAMPLE_SECONDS:
            self.reject("sample_interval_too_long")
            return changed
        rate = (self.water - old_temp) * 3600 / span
        if mode == "OFF":
            rate = -rate
        if 0 < rate <= 10:
            self.rates.append({"at": self.water_at.isoformat(), "mode": mode,
                               "rate": rate, "seconds": span})
            self.rates = self.rates[-1024:]
            self.learning_status = "heating_sample_accepted" if mode == "ON" else "cooling_sample_accepted"
            return True
        self.reject("no_temperature_change" if rate == 0 else "rate_outside_expected_range")
        return changed

    def rate(self, mode, now):
        cutoff = now - timedelta(days=HISTORY_DAYS)
        recent = [x for x in self.rates if x["mode"] == mode and cutoff <= stamp(x["at"]) <= now]
        if len(recent) < 2 or sum(x["seconds"] for x in recent) < 1800:
            return None
        return median(x["rate"] for x in recent)

    def values(self, now):
        heating, cooling = self.rate("ON", now), self.rate("OFF", now)
        eta = None
        fresh = (self.last_poll is not None and 0 <= (now - self.last_poll).total_seconds() <= MAX_POLL_GAP
                 and self.status_at is not None and 0 <= (now - self.status_at).total_seconds() <= MAX_STATUS_AGE
                 and self.water_at is not None and 0 <= (now - self.water_at).total_seconds() <= MAX_TEMP_AGE)
        if fresh and self.water is not None and self.target is not None:
            if self.water >= self.target:
                eta = 0.0
            elif (self.mode == "ON" and heating is not None
                  and (now - self.water_at).total_seconds() <= MAX_HEATING_ETA_TEMP_AGE):
                estimate = (self.target - self.water) / heating * 60
                if estimate <= 7 * 24 * 60:
                    eta = estimate
        return {"water_heating_rate": heating, "water_cooling_rate": cooling,
                "time_to_setpoint": eta,
                "estimated_ready_time": now + timedelta(minutes=eta) if eta is not None and eta > 0 else None}
