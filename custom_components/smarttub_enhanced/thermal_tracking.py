"""Observed thermal performance from distinct UTC water-temperature samples."""
from datetime import datetime, timedelta, timezone
from math import isfinite
from statistics import median

OPTION_THERMAL = "thermal_monitoring_enabled"
MAX_POLL_GAP = 90
MAX_ONLINE_AGE = 900
MAX_TEMP_AGE = 5400
MIN_SAMPLE_SECONDS = 900
MAX_SAMPLE_SECONDS = 10800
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

    def export(self):
        return {"rates": list(self.rates)}

    def disconnect(self):
        self.last_poll = self.mode = self.regime_start = self.anchor = None

    def observe(self, properties, now):
        """Return whether persistent rate history changed."""
        cutoff = now - timedelta(days=HISTORY_DAYS)
        before = len(self.rates)
        self.rates = [x for x in self.rates if cutoff <= stamp(x["at"]) <= now]
        changed = before != len(self.rates)
        water = properties.get("water")
        water = water if isinstance(water, dict) else {}
        fields = properties.get("fieldsLastUpdated")
        fields = fields if isinstance(fields, dict) else {}
        online_at = stamp(fields.get("online"))
        self.water = valid_temperature(water.get("temperature"))
        self.target = valid_temperature(properties.get("setTemperature"))
        self.water_at = stamp(water.get("temperatureLastUpdated"))
        mode = properties.get("heater")
        if (properties.get("online") is not True or mode not in ("ON", "OFF")
                or online_at is None or not 0 <= (now - online_at).total_seconds() <= MAX_ONLINE_AGE
                or self.water is None or self.water_at is None
                or not 0 <= (now - self.water_at).total_seconds() <= MAX_TEMP_AGE):
            self.disconnect()
            return changed
        if (self.last_poll is None or mode != self.mode
                or not 0 <= (now - self.last_poll).total_seconds() <= MAX_POLL_GAP):
            self.regime_start, self.anchor = now, None
        self.last_poll, self.mode = now, mode
        if self.last_sample is not None and self.water_at <= self.last_sample:
            return changed
        self.last_sample = self.water_at
        if self.water_at < self.regime_start:
            return changed
        if self.anchor is None:
            self.anchor = (self.water_at, self.water)
            return changed
        old_at, old_temp = self.anchor
        span = (self.water_at - old_at).total_seconds()
        if span < MIN_SAMPLE_SECONDS:
            return changed
        self.anchor = (self.water_at, self.water)
        if span > MAX_SAMPLE_SECONDS:
            return changed
        rate = (self.water - old_temp) * 3600 / span
        if mode == "OFF":
            rate = -rate
        if 0 < rate <= 10:
            self.rates.append({"at": self.water_at.isoformat(), "mode": mode,
                               "rate": rate, "seconds": span})
            self.rates = self.rates[-1024:]
            return True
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
                 and self.water_at is not None and 0 <= (now - self.water_at).total_seconds() <= MAX_TEMP_AGE)
        if fresh and self.water is not None and self.target is not None:
            if self.water >= self.target:
                eta = 0.0
            elif self.mode == "ON" and heating is not None:
                estimate = (self.target - self.water) / heating * 60
                if estimate <= 7 * 24 * 60:
                    eta = estimate
        return {"water_heating_rate": heating, "water_cooling_rate": cooling,
                "time_to_setpoint": eta,
                "estimated_ready_time": now + timedelta(minutes=eta) if eta is not None and eta > 0 else None}
