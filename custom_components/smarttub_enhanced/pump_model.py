"""Conservative pump capability classification and provisional speed cycle."""

SPEEDS = ("OFF", "LOW", "HIGH")


def pump_kind(pump):
    """Choose one entity type per physical pump; unknown hardware is read-only."""
    if pump is None:
        return None
    if pump.type.name == "CIRCULATION":
        return "binary_sensor"
    if pump.type.name not in ("JET", "BLOWER"):
        return "binary_sensor"
    if pump.speed == "ONE_SPEED":
        return "switch"
    if pump.speed == "TWO_SPEED":
        return "select"
    return "binary_sensor"


def next_speed(current):
    """Expected next state, not a guarantee of controller behavior."""
    return SPEEDS[(SPEEDS.index(current) + 1) % len(SPEEDS)]
