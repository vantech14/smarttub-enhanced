"""Lighting capability profiles; explicit opt-in until physical commissioning."""
from dataclasses import dataclass

STATIC_COLOURS = ("RED", "GREEN", "BLUE", "PURPLE", "ORANGE", "YELLOW", "AQUA")
VERIFIED_WHEELS = ("HIGH_SPEED_WHEEL", "LOW_SPEED_WHEEL")
LEGACY_MODES = (
    "PURPLE", "ORANGE", "RED", "YELLOW", "GREEN", "AQUA", "BLUE", "WHITE",
    "AMBER", "HIGH_SPEED_COLOR_WHEEL", "HIGH_SPEED_WHEEL", "LOW_SPEED_WHEEL",
    "FULL_DYNAMIC_RGB", "AUTO_TIMER_EXTERIOR", "PARTY", "COLOR_WHEEL", "ON",
)
EFFECT_LABELS = {
    "HIGH_SPEED_WHEEL": "Fast Wheel", "LOW_SPEED_WHEEL": "Slow Wheel",
    "FULL_DYNAMIC_RGB": "Dynamic RGB", "AUTO_TIMER_EXTERIOR": "Auto Timer",
    "HIGH_SPEED_COLOR_WHEEL": "Colour Loop", "COLOR_WHEEL": "Colour Wheel",
}
OPTION_PROFILES = "light_profiles"
# The API rejects '*' as a spa or zone ID. Its presence marks a repaired map
# whose missing entries must stay restricted until explicitly commissioned.
_RESTRICT_MISSING = "*"
COMMISSIONED_MODES = tuple(mode for mode in LEGACY_MODES if mode != "AUTO_TIMER_EXTERIOR")


def effect_label(mode):
    return EFFECT_LABELS.get(mode, mode.title())


def effect_mode(effect):
    normalized = effect.strip().casefold()
    if normalized in ("colorloop", "color loop"):
        return "HIGH_SPEED_COLOR_WHEEL"
    if normalized == "color wheel":
        return "COLOR_WHEEL"
    for mode, label in EFFECT_LABELS.items():
        if normalized == label.casefold():
            return mode
    return normalized.upper().replace(" ", "_")




def zone_name_key(properties, repeated=False):
    """Use reported zone type, never assume a particular zone number."""
    kind = properties.get("zoneType")
    if isinstance(kind, str) and kind.upper() in ("INTERIOR", "EXTERIOR"):
        return kind.lower() + ("_light_zone_numbered" if repeated else "_light_zone")
    return "light_zone"


DYNAMIC_EFFECTS = ("HIGH_SPEED_WHEEL", "LOW_SPEED_WHEEL", "HIGH_SPEED_COLOR_WHEEL",
                   "FULL_DYNAMIC_RGB", "PARTY", "COLOR_WHEEL")


@dataclass(frozen=True)
class EffectDimming:
    dimming: str = "unverified"
    steps: tuple[int, ...] = ()
    minimum: int = 1
    maximum: int = 100
    activation: str = "combined"
    activation_intensity: int | None = None

    @property
    def dimmable(self):
        return self.dimming in ("continuous", "stepped", "restricted", "experimental")

    def map(self, percent):
        percent = max(1, min(100, percent))
        if self.steps:
            return next((x for x in self.steps if x >= percent), self.steps[-1])
        if self.dimming == "restricted":
            return max(self.minimum, min(self.maximum, percent))
        return percent


def _steps(raw):
    values = raw.get("steps")
    if not isinstance(values, (list, tuple)):
        return ()
    return tuple(sorted({x for x in values if type(x) is int and 1 <= x <= 100}))


def parse_assessment(raw):
    if not isinstance(raw, dict):
        return EffectDimming()
    kind = raw.get("dimming", "unverified")
    steps = _steps(raw)
    low, high = raw.get("minimum", 1), raw.get("maximum", 100)
    if kind == "stepped" and len(steps) < 2:
        kind = "unverified"
    if kind == "restricted" and not (type(low) is int and type(high) is int and 1 <= low < high <= 100):
        kind = "unverified"
    if kind not in ("continuous", "stepped", "restricted", "mode_only", "experimental"):
        kind = "unverified"
    level = raw.get("activation_intensity")
    return EffectDimming(kind, steps if kind == "stepped" else (),
                         low if kind == "restricted" else 1,
                         high if kind == "restricted" else 100,
                         "mode_only" if raw.get("activation") == "mode_only" and raw.get("activation_verified") is True else "combined",
                         level if type(level) is int and 1 <= level <= 100 else None)


@dataclass(frozen=True)
class LightProfile:
    name: str
    modes: tuple[str, ...]
    default_mode: str
    dimming: str = "continuous"
    steps: tuple[int, ...] = ()
    effects: bool = True
    assessments: tuple[tuple[str, EffectDimming], ...] = ()
    assessment_version: int = 0
    reference: str | None = None

    def capability(self, mode):
        found = dict(self.assessments)
        if mode in found:
            return found[mode]
        if self.assessment_version in (2, 3):
            if mode not in DYNAMIC_EFFECTS and self.reference in found:
                return found[self.reference]
            return EffectDimming()
        if mode in DYNAMIC_EFFECTS and self.name == "Commissioned":
            return EffectDimming()
        return EffectDimming(self.dimming, self.steps)

    @property
    def has_dimming(self):
        return any(self.capability(mode).dimmable for mode in self.modes)


    def map_intensity(self, percent: int) -> int:
        """Map nonzero brightness upwards to the next supported level."""
        percent = max(0, min(100, percent))
        if percent == 0:
            return 0
        if self.dimming == "on_off":
            return 100
        if self.steps:
            return next((step for step in self.steps if step >= percent), self.steps[-1])
        return percent

    def mode_for_on(self, requested: str | None, last: str | None) -> str:
        if requested is not None:
            if requested not in self.modes:
                raise ValueError("Requested light effect is not supported by this profile")
            return requested
        return last if last in self.modes else self.default_mode


PROFILES = {
    "legacy": LightProfile("Uncommissioned (legacy controls)", LEGACY_MODES, "PURPLE"),
    "j375_interior": LightProfile(
        "J-375 interior — colour presets and wheels", STATIC_COLOURS + VERIFIED_WHEELS, "RED"
    ),
    "j375_exterior": LightProfile(
        "J-375 exterior — white, three brightness levels", ("ON",), "ON",
        "stepped", (33, 66, 100), False
    ),
    "white_on_off": LightProfile(
        "White light — on/off only", ("ON",), "ON", "on_off", (), False
    ),
}


INVALID_PROFILE = LightProfile("Recommission this zone", (), "", "on_off", effects=False)


def saved_profiles(options, spa_id):
    """Distinguish a new spa with no profiles from an unreadable profile map."""
    profiles = options.get(OPTION_PROFILES, {})
    if not isinstance(profiles, dict):
        return None
    zones = profiles.get(str(spa_id), None if _RESTRICT_MISSING in profiles else {})
    return zones if isinstance(zones, dict) else None


def profiles_for_commissioning(options, spa_id, visible_zones):
    """Copy the selected spa's map without repairing or mutating other spas."""
    stored = options.get(OPTION_PROFILES, {})
    profiles = dict(stored) if isinstance(stored, dict) else {_RESTRICT_MISSING: None}
    zones = saved_profiles(options, spa_id)
    if zones is None:
        zones = {str(zone): {"modes": []} for zone in visible_zones}
        zones[_RESTRICT_MISSING] = None
    profiles[str(spa_id)] = dict(zones)
    return profiles


def profile_for(options, spa_id, zone):
    """Explicit per-spa/per-zone selection; never guess capability from zone ID."""
    zones = saved_profiles(options, spa_id)
    if zones is None or (_RESTRICT_MISSING in zones and str(zone) not in zones):
        return INVALID_PROFILE
    selected = zones.get(str(zone), "legacy")
    if isinstance(selected, dict):
        raw_modes = selected.get("modes")
        if not isinstance(raw_modes, (list, tuple)):
            return INVALID_PROFILE
        modes = tuple(dict.fromkeys(mode for mode in raw_modes if mode in COMMISSIONED_MODES))
        default = selected.get("default_mode")
        if default not in modes:
            default = modes[0] if modes else ""
        dimming = selected.get("dimming", "on_off")
        steps = _steps(selected)
        if dimming not in ("continuous", "stepped", "mode_only", "on_off", "experimental") or (dimming == "stepped" and len(steps) < 2):
            dimming, steps = "on_off", ()
        if dimming != "stepped":
            steps = ()
        assessments = selected.get("effect_dimming", {})
        version = selected.get("dimming_assessment_version", 0)
        reference = selected.get("brightness_test_mode")
        if reference not in modes or reference in DYNAMIC_EFFECTS:
            reference = None
        if not isinstance(assessments, dict) or type(version) is not int or version not in (0, 1, 2, 3):
            assessments, dimming, steps, version = {}, "on_off", (), 0
        return LightProfile("Commissioned", modes, default, dimming, steps,
                            selected.get("colour_changing") is not False
                            and any(mode != "ON" for mode in modes),
                            tuple((mode, parse_assessment(raw)) for mode, raw in assessments.items()
                                  if mode in modes), version, reference)
    return PROFILES.get(selected, INVALID_PROFILE) if isinstance(selected, str) else INVALID_PROFILE
