"""Platform for light integration."""

from typing import Any, override

from .api import SpaLight

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .command_manager import CommandManager
from .const import ATTR_LIGHTS, DEFAULT_LIGHT_BRIGHTNESS
from .light_profiles import DYNAMIC_EFFECTS, LightProfile, profile_for, effect_label, effect_mode, zone_name_key
from homeassistant.exceptions import HomeAssistantError
from .controller import SmartTubConfigEntry
from .entity import SmartTubEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartTubConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up entities for any lights in the tub."""

    controller = entry.runtime_data

    for spa in controller.spas:
        coordinator = controller.coordinators[spa.id]

        def discover(light, coordinator=coordinator, spa=spa):
            return SmartTubLight(
                coordinator, light, controller.commands[spa.id],
                profile_for(entry.options, spa.id, light.zone),
                repeated_zone_type=sum(
                    zone_name_key(other.properties) == zone_name_key(light.properties)
                    for other in coordinator.data[ATTR_LIGHTS].values()
                ) > 1,
            )

        coordinator.async_discover_items(ATTR_LIGHTS, async_add_entities, discover)


class SmartTubLight(SmartTubEntity, LightEntity):
    """A light on a spa."""

    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_supported_features = LightEntityFeature.EFFECT

    def __init__(
        self, coordinator: DataUpdateCoordinator[dict[str, Any]], light: SpaLight,
        commands: CommandManager, profile: LightProfile, *, repeated_zone_type: bool = False
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, light.spa, "light")
        self.commands = commands
        self.profile = profile
        self._last_mode = None
        self._last_intensity = DEFAULT_LIGHT_BRIGHTNESS
        if not profile.has_dimming:
            self._attr_color_mode = ColorMode.ONOFF
            self._attr_supported_color_modes = {ColorMode.ONOFF}
        if not profile.effects:
            self._attr_supported_features = LightEntityFeature(0)
        self.light_zone = light.zone
        self._attr_unique_id = f"{super().unique_id}-{light.zone}"
        self._attr_translation_key = zone_name_key(light.properties, repeated_zone_type)
        if self._attr_translation_key in ("light_zone", "interior_light_zone_numbered", "exterior_light_zone_numbered"):
            self._attr_translation_placeholders = {"zone": str(light.zone)}

    @property
    @override
    def icon(self) -> str:
        return self.commands.icon(ATTR_LIGHTS, self.light_zone, ("mdi:lightbulb" if self.is_on else "mdi:lightbulb-off"))

    @property
    @override
    def extra_state_attributes(self) -> dict:
        if self.light is None:
            return {}
        capability = self.profile.capability(self.displayed[0].name)
        return {**self.commands.entity_attributes(ATTR_LIGHTS, self.light_zone),
                "effect_dimming": capability.dimming,
                "actual_brightness_pct": self.light.intensity,
                "actual_mode": self.light.mode.name,
                "effect_brightness_steps": list(capability.steps),
                "effect_brightness_range": [capability.minimum, capability.maximum] if capability.dimmable else None,
                "effect_dimming_profiles": {mode: self.profile.capability(mode).dimming for mode in self.profile.modes}}

    @property
    def light(self) -> SpaLight | None:
        """Return the underlying SpaLight object for this entity."""
        return self.commands.confirmed[ATTR_LIGHTS].get(self.light_zone)

    @property
    def available(self) -> bool:
        return super().available and self.light is not None

    @property
    def displayed(self):
        return self.commands.displayed(ATTR_LIGHTS, self.light_zone)

    @property
    @override
    def color_mode(self) -> ColorMode:
        """An effect can limit controls without changing supported_color_modes."""
        if not self.profile.has_dimming:
            return ColorMode.ONOFF
        if self.light is None:
            return ColorMode.BRIGHTNESS
        mode, level = self.displayed
        # Preserve the zone's normal capabilities while off. Only an active
        # effect with limited controls changes the active colour mode.
        if level > 0 and self.profile.effects and mode.name in self.profile.modes:
            if not self.profile.capability(mode.name).dimmable:
                return ColorMode.ONOFF
        return ColorMode.BRIGHTNESS

    @property
    @override
    def brightness(self) -> int | None:
        """Return the brightness of this light between 0..255."""

        # SmartTub intensity is 0..100
        if self.light is None or self.color_mode == ColorMode.ONOFF:
            return None
        return self._smarttub_to_hass_brightness(self.displayed[1])

    @staticmethod
    def _smarttub_to_hass_brightness(intensity):
        if intensity == 0:
            return 0
        return round(intensity * 255 / 100)

    @staticmethod
    def _hass_to_smarttub_brightness(brightness):
        return max(1, min(100, round(brightness * 100 / 255)))

    @property
    @override
    def is_on(self) -> bool | None:
        """Return true if the light is on."""
        return self.displayed[1] > 0 if self.light is not None else None

    @property
    @override
    def effect(self) -> str | None:
        """Return the current effect."""
        if not self.profile.effects or not self.is_on:
            return None
        mode = self._light_mode_to_effect(self.displayed[0])
        if mode in self.effect_list:
            return mode
        return None

    @property
    @override
    def effect_list(self) -> list[str] | None:
        """Return the list of supported effects."""
        if not self.profile.effects:
            return None
        return [self._light_mode_to_effect(SpaLight.LightMode[mode])
                for mode in self.profile.modes]

    @staticmethod
    def _light_mode_to_effect(light_mode: SpaLight.LightMode):
        if light_mode.name in ("OFF", "UNKNOWN"):
            return None
        return effect_label(light_mode.name)

    @staticmethod
    def _effect_to_light_mode(effect):
        return SpaLight.LightMode[effect_mode(effect)]

    def _remember_confirmed(self):
        """Remember an actually reported supported on-mode, never an unknown mode."""
        light = self.light
        if light is not None and light.intensity > 0 and light.mode.name in self.profile.modes:
            self._last_mode = light.mode.name
            self._last_intensity = self._smarttub_to_hass_brightness(light.intensity)

    @override
    def _handle_coordinator_update(self) -> None:
        self._remember_confirmed()
        super()._handle_coordinator_update()

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the light on."""

        if self.light is None:
            raise HomeAssistantError("Lighting zone is unavailable")
        if self.commands.commissioning is not None:
            raise HomeAssistantError("Lighting commissioning is active")
        if not self.profile.modes:
            raise HomeAssistantError("No supported on-mode verified; recommission this zone")
        self._remember_confirmed()
        requested = kwargs.get(ATTR_EFFECT)
        try:
            if requested is not None:
                if not self.profile.effects:
                    raise ValueError("This light does not support effects")
                requested = self._effect_to_light_mode(requested).name
            shown_mode, shown_intensity = self.displayed
            preferred = shown_mode.name if shown_intensity > 0 else self._last_mode
            mode = SpaLight.LightMode[self.profile.mode_for_on(requested, preferred)]
        except (KeyError, ValueError) as err:
            raise HomeAssistantError("Unsupported effect for this light profile") from err
        brightness = kwargs.get(
            ATTR_BRIGHTNESS,
            self._smarttub_to_hass_brightness(shown_intensity) if shown_intensity > 0
            else self._last_intensity,
        )
        if brightness == 0:
            await self.async_turn_off()
            return
        capability = self.profile.capability(mode.name)
        if capability.dimmable:
            intensity = capability.map(self._hass_to_smarttub_brightness(brightness))
            method = "staged" if capability.activation == "mode_only" else "combined"
            if self.profile.name == "Uncommissioned (legacy controls)" and mode.name in DYNAMIC_EFFECTS:
                # Do not permanently classify an uncommissioned mode from
                # one imperfect activation. Confirm the effect if it works.
                method = "legacy_fallback"
        else:
            intensity = (shown_intensity if shown_intensity > 0 and (shown_mode == mode or capability.activation == "combined")
                         else (capability.activation_intensity or 100))
            method = "mode_only" if capability.activation == "mode_only" else "combined_mode"
        self.commands.submit(ATTR_LIGHTS, self.light_zone, (mode, intensity), light_method=method)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the light off."""
        if self.light is None:
            raise HomeAssistantError("Lighting zone is unavailable")
        if self.commands.commissioning is not None:
            raise HomeAssistantError("Lighting commissioning is active")
        self._remember_confirmed()
        self.commands.submit(ATTR_LIGHTS, self.light_zone, (SpaLight.LightMode.OFF, 0))
