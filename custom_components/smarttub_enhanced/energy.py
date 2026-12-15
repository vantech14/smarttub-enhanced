"""SmartTub app-equivalent energy accounting, with UTC dated records."""
from datetime import date, timedelta
from math import isfinite, fsum

OPTION_ENERGY = "energy_enabled"
ENERGY_CONVERSION_FACTOR = 22.0
ENERGY_POLL_INTERVAL_MINUTES = 60
DAY = timedelta(days=1)


def valid_number(value):
    return type(value) in (float, int) and isfinite(value) and value >= 0


def parse_buckets(buckets, start, end, factor, monthly=False):
    """Return only valid, explicitly reported UTC dates; conflicting duplicates fail."""
    if not isinstance(buckets, list):
        raise ValueError("Invalid energy buckets")
    values = {}
    for item in buckets:
        if not isinstance(item, dict):
            raise ValueError("Invalid energy bucket")
        key, raw = item.get("key"), item.get("value")
        if not isinstance(key, str) or not valid_number(raw):
            raise ValueError("Invalid energy key or value")
        parsed = date.fromisoformat(key + "-01" if monthly else key)
        if key != (parsed.strftime("%Y-%m") if monthly else parsed.isoformat()):
            raise ValueError("Unexpected energy date format")
        if not start <= parsed < end:
            continue
        converted = raw * factor
        if not isfinite(converted):
            raise ValueError("Invalid converted energy")
        if key in values and values[key] != converted:
            raise ValueError("Conflicting duplicate energy dates")
        values[key] = converted
    return values


def complete_sum(values, keys):
    keys = list(keys)
    return fsum(values[k] for k in keys) if keys and all(k in values for k in keys) else None


def previous_month(today):
    return (today.replace(day=1) - DAY).replace(day=1)


def energy_periods(daily, monthly, today):
    month = today.strftime("%Y-%m")
    year_keys = [date(today.year, m, 1).strftime("%Y-%m") for m in range(1, today.month + 1)]
    return {
        "energy_yesterday": daily.get((today - DAY).isoformat()),
        "energy_last_7_days": complete_sum(daily, ((today - i * DAY).isoformat() for i in range(1, 8))),
        "energy_last_14_days": complete_sum(daily, ((today - i * DAY).isoformat() for i in range(1, 15))),
        "energy_this_month": monthly.get(month),
        "energy_last_month": monthly.get(previous_month(today).strftime("%Y-%m")),
        "energy_this_year": complete_sum(monthly, year_keys),
    }


class EnergyLedger:
    """Track completed days from the first full UTC day after activation.

    Replacing a dated record is idempotent and allows signed corrections.
    No earlier consumption or current incomplete day enters the total.
    """
    def __init__(self, start, factor, daily=None, *, next_gap=None):
        self.start = start
        self.factor = factor
        self.daily = dict(daily or {})
        self.next_gap = next_gap

    @classmethod
    def restore(cls, raw, today, factor):
        if raw is None:
            return cls(today + DAY, factor)
        if not isinstance(raw, dict) or raw.get("factor") != factor:
            raise ValueError("Energy conversion factor changed or stored ledger invalid")
        start = date.fromisoformat(raw["start"])
        values = raw["daily"]
        if not isinstance(values, dict) or any(
            not valid_number(v) or date.fromisoformat(k) < start
            or date.fromisoformat(k) >= today or date.fromisoformat(k).isoformat() != k
            for k, v in values.items()
        ):
            raise ValueError("Invalid stored energy dates or values")
        # This optional search position is independent of the energy records.
        # Older ledgers and invalid positions start searching at the beginning.
        try:
            next_gap = date.fromisoformat(raw["next_gap"])
        except (KeyError, TypeError, ValueError):
            next_gap = None
        if next_gap is not None and not start <= next_gap < today:
            next_gap = None
        return cls(start, factor, values, next_gap=next_gap)

    def export(self):
        data = {"start": self.start.isoformat(), "factor": self.factor, "daily": dict(self.daily)}
        if self.next_gap is not None:
            data["next_gap"] = self.next_gap.isoformat()
        return data

    def merge(self, daily, today):
        for key, value in daily.items():
            if self.start <= date.fromisoformat(key) < today:
                self.daily[key] = value

    @property
    def total(self):
        return fsum(self.daily.values())

    def missing(self, today):
        return max(0, (today - self.start).days) - len(self.daily)

    def catchup(self, today):
        """Schedule one older window, rotating even if the vendor omits a day."""
        recent = today - 14 * DAY
        cursor = min(self.next_gap or self.start, recent)
        for day, limit in ((cursor, recent), (self.start, cursor)):
            while day < limit:
                if day.isoformat() not in self.daily:
                    end = min(day + 31 * DAY, recent)
                    self.next_gap = end if end < recent else None
                    return day, end
                day += DAY
        self.next_gap = None
        return None
