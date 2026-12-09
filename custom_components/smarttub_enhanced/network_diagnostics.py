"""Pure parsing of confirmed SmartTub network fields; no guessed Wi-Fi schema."""
from datetime import datetime
from math import isfinite


def text_value(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def percentage(value):
    if type(value) in (int, float) and isfinite(value) and 0 <= value <= 100:
        return value
    return None


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def network_values(properties):
    signal = properties.get("signal")
    signal = signal if isinstance(signal, dict) else {}
    return {
        "cellular_signal_strength": percentage(signal.get("strength")),
        "cellular_signal_quality": percentage(signal.get("quality")),
        "network_operator": text_value(signal.get("networkName")),
        "network_country": text_value(signal.get("country")),
        "signal_last_updated": timestamp(signal.get("updateAt")),
        # lastWifi has only been observed as null, including after Wi-Fi setup.
        # Reserve stable entity IDs, but never infer an active bearer from a
        # historical cellular reading or a configured SSID.
        "wifi_network_name": None,
        "wifi_signal_strength": None,
    }
