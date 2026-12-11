"""Observed thermal performance from distinct UTC water-temperature samples."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from math import isfinite
from statistics import median

OPTION_THERMAL = "thermal_monitoring_enabled"
MAX_POLL_GAP = 300
MAX_STATUS_AGE = 48 * 3600
MAX_TEMP_AGE = 48 * 3600
MAX_ETA_STATUS_AGE = 3600
MAX_REACHED_TEMP_AGE = 6 * 3600
MAX_HEATING_ETA_TEMP_AGE = 5400
MIN_SAMPLE_SECONDS = 900
MAX_SAMPLE_SECONDS = 48 * 3600
MIN_TEMP_CHANGE = 0.5
MAX_COOLING_HEAT_SECONDS = 300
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
        return result.astimezone(timezone.utc) if result.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


class ThermalHistory:
    """Learn net temperature trends with observed heater-state evidence."""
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
        self.session_start = None
        self.anchor = None
        self.heater_events = []
        self.last_interval = None
        self.observation_counts = Counter()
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
        self.last_poll = self.mode = self.session_start = self.anchor = None
        self.heater_events = []
        self.last_sample = None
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
            "thermal_observation_counts": dict(self.observation_counts),
            "thermal_reference_temperature": self.anchor[1] if self.anchor else None,
            "thermal_reference_at": self.anchor[0].isoformat() if self.anchor else None,
            "thermal_last_interval": self.last_interval,
            "heating_rate_provisional": sum(x["mode"] == "ON" for x in self.rates) == 1,
            "cooling_rate_provisional": sum(x["mode"] == "OFF" for x in self.rates) == 1,
        }

    def _advance_anchor(self, at, temperature):
        """Keep heater evidence that belongs after this source timestamp."""
        before = [(t, m) for t, m in self.heater_events if t <= at]
        after = [(t, m) for t, m in self.heater_events if t > at]
        self.heater_events = ([(at, before[-1][1])] if before else []) + after
        self.anchor = (at, temperature)

    def _heater_evidence(self, start, end):
        """Integrate observed heater state only inside the sample interval."""
        on = off = 0.0
        mode = None
        cursor = start
        for at, state in self.heater_events:
            if at <= start:
                mode = state
                continue
            if at >= end:
                break
            seconds = (at - cursor).total_seconds()
            on += seconds if mode == "ON" else 0
            off += seconds if mode == "OFF" else 0
            cursor, mode = at, state
        seconds = (end - cursor).total_seconds()
        on += seconds if mode == "ON" else 0
        off += seconds if mode == "OFF" else 0
        return on, off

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
        elif self.status_at is None or not 0 <= (now - self.status_at).total_seconds() <= MAX_STATUS_AGE:
            reason = "missing_or_stale_spa_status"
        elif self.water is None or self.water_at is None:
            reason = "missing_water_sample"
        elif not 0 <= (now - self.water_at).total_seconds() <= MAX_TEMP_AGE:
            reason = "stale_or_future_water_sample"
        if reason:
            self.disconnect(reason)
            return changed
        # Do not bridge offline gaps or a restart. Heater changes, however,
        # are evidence rather than a reason to discard the reference.
        mode = mode if mode in ("ON", "OFF") else None
        if self.last_poll is None or not 0 <= (now - self.last_poll).total_seconds() <= MAX_POLL_GAP:
            if self.last_poll is not None:
                self.reject("operational_poll_gap")
            self.session_start, self.anchor = now, None
            self.heater_events = [(now, mode)]
            self.last_sample = None
        elif mode != self.mode:
            self.heater_events.append((now, mode))
            self.observation_counts["heater_transitions"] += 1
        self.last_poll, self.mode = now, mode

        # Bound event memory even if the spa does not report a new sample.
        if self.anchor and (now - self.anchor[0]).total_seconds() > MAX_SAMPLE_SECONDS + MAX_POLL_GAP:
            self.anchor = None
            self.reject("reference_expired")
        if self.anchor is None:
            cutoff_at = now - timedelta(seconds=MAX_SAMPLE_SECONDS + MAX_POLL_GAP)
            older = [(t, m) for t, m in self.heater_events if t < cutoff_at]
            self.heater_events = (older[-1:] if older else []) + [
                (t, m) for t, m in self.heater_events if t >= cutoff_at
            ]

        if self.last_sample is not None and self.water_at <= self.last_sample:
            self.learning_status = "awaiting_new_water_sample"
            return changed
        self.last_sample = self.water_at
        self.observation_counts["distinct_water_samples"] += 1
        if self.anchor is None:
            # A cached value from before setup or an outage cannot establish
            # continuity. Allow normal cloud/poll latency of up to one poll gap.
            if self.water_at < self.session_start - timedelta(seconds=MAX_POLL_GAP):
                self.learning_status = "awaiting_sample_after_connection"
                return changed
            self._advance_anchor(self.water_at, self.water)
            self.learning_status = "reference_established"
            return changed

        old_at, old_temp = self.anchor
        span = (self.water_at - old_at).total_seconds()
        if span < MIN_SAMPLE_SECONDS:
            self.learning_status = "awaiting_minimum_sample_interval"
            self.observation_counts["short_samples"] += 1
            return changed
        if span > MAX_SAMPLE_SECONDS:
            self._advance_anchor(self.water_at, self.water)
            self.reject("sample_interval_too_long")
            return changed
        delta = self.water - old_temp
        if abs(delta) + 1e-9 < MIN_TEMP_CHANGE:
            self.learning_status = "awaiting_measurable_temperature_change"
            self.observation_counts["small_or_unchanged_samples"] += 1
            return changed

        on, off = self._heater_evidence(old_at, self.water_at)
        rate = abs(delta) * 3600 / span
        direction = "ON" if delta > 0 else "OFF"
        self.last_interval = {
            "start": old_at.isoformat(), "end": self.water_at.isoformat(),
            "seconds": span, "temperature_change": round(delta, 3),
            "observed_heater_on_seconds": round(on, 1),
            "observed_heater_off_seconds": round(off, 1),
            "unobserved_heater_seconds": round(max(0.0, span - on - off), 1),
            "net_rate": round(rate, 4),
        }
        self._advance_anchor(self.water_at, self.water)
        # Rising water alone could be solar/passive warming. Use evidence of
        # active heating, including a heater that switched off at the last poll.
        # A net rise over a mixed interval is a conservative effective rate,
        # not a measurement of the heater's instantaneous output.
        if direction == "ON" and on < min(MIN_SAMPLE_SECONDS, span / 2):
            self.reject("warming_without_sufficient_heater_evidence")
        # A falling trend is a cooling observation, but significant heating
        # within that interval would underestimate the passive cooling rate.
        elif direction == "OFF" and on > min(MAX_COOLING_HEAT_SECONDS, span * 0.1):
            self.reject("cooling_with_intervening_heating")
        elif not 0 < rate <= 10:
            self.reject("rate_outside_expected_range")
        else:
            self.rates.append({"at": self.water_at.isoformat(), "mode": direction,
                               "rate": rate, "seconds": span})
            self.rates = self.rates[-1024:]
            self.observation_counts["accepted_" + ("heating" if direction == "ON" else "cooling")] += 1
            self.learning_status = "heating_sample_accepted" if direction == "ON" else "cooling_sample_accepted"
            return True
        return changed

    def rate(self, mode, now):
        cutoff = now - timedelta(days=HISTORY_DAYS)
        recent = [x for x in self.rates if x["mode"] == mode and cutoff <= stamp(x["at"]) <= now]
        if not recent:
            return None
        return median(x["rate"] for x in recent)

    def values(self, now):
        heating, cooling = self.rate("ON", now), self.rate("OFF", now)
        eta = None
        fresh = (self.last_poll is not None and 0 <= (now - self.last_poll).total_seconds() <= MAX_POLL_GAP
                 and self.status_at is not None and 0 <= (now - self.status_at).total_seconds() <= MAX_ETA_STATUS_AGE
                 and self.water_at is not None and 0 <= (now - self.water_at).total_seconds() <= MAX_REACHED_TEMP_AGE)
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
