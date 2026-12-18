"""Parse SmartTub network fields with defensively validated Wi-Fi strength."""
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
    wifi = properties.get("lastWifi")
    wifi = wifi if isinstance(wifi, dict) else {}
    ssid = wifi.get("ssid")
    return {
        "cellular_signal_strength": percentage(signal.get("strength")),
        "cellular_signal_quality": percentage(signal.get("quality")),
        "network_operator": text_value(signal.get("networkName")),
        "network_country": text_value(signal.get("country")),
        "signal_last_updated": timestamp(signal.get("updateAt")),
        # Historical Wi-Fi association, not proof of the active network bearer.
        # Preserve the SSID verbatim, including meaningful spaces.
        "wifi_network_name": ssid if isinstance(ssid, str) and ssid else None,
        "wifi_last_connection": timestamp(wifi.get("lastConnectionTimestamp")),
        # Provisional assumption: lastWifi.strength is a percentage like signal.strength.
        # Never substitute a cellular value or reinterpret out-of-range readings.
        "wifi_signal_strength": percentage(wifi.get("strength")),
    }
