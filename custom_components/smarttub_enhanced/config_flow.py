"""Config flow to configure the SmartTub integration."""

import asyncio
from collections.abc import Mapping
from typing import Any, override

from aiohttp import ClientError
import probatio
from .api import APIError, LoginFailed

from homeassistant.config_entries import (
    SOURCE_REAUTH, ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD

from .const import DOMAIN
from .migration import LEGACY_ENTRY_ID, matching_legacy_entries
from .light_profiles import OPTION_PROFILES, saved_profiles
from .command_manager import OPTION_DEBOUNCE, OPTION_CONFIRM, DEBOUNCE_SECONDS, CONFIRM_SECONDS
from .commissioning import (
    CommissioningSession, DYNAMIC_MODES, build_profile,
    mode_plan, mode_progress, ordered_zones, zone_label, scan_plan, assessment_summary,
)
from .controller import SmartTubController
from .hardware_diagnostics import OPTION_HARDWARE
from .energy import OPTION_ENERGY
from .thermal_tracking import OPTION_THERMAL

DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_EMAIL): str,
        probatio.Required(probatio.Secret(CONF_PASSWORD)): str,
    }
)


class SmartTubConfigFlow(ConfigFlow, domain=DOMAIN):
    """SmartTub configuration flow."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        return SmartTubLightOptionsFlow()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a flow initiated by the user."""
        errors = {}

        if user_input is not None:
            controller = SmartTubController(self.hass)
            try:
                account = await controller.login(
                    user_input[CONF_EMAIL], user_input[CONF_PASSWORD]
                )

            except LoginFailed:
                errors["base"] = "invalid_auth"
            except (APIError, TimeoutError, ClientError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(account.id)

                if self.source != SOURCE_REAUTH:
                    self._abort_if_unique_id_configured()
                    legacy = matching_legacy_entries(self.hass, account.id)
                    if any(entry.disabled_by is None for entry in legacy):
                        return self.async_abort(reason="legacy_active")
                    if len(legacy) == 1:
                        self._legacy_credentials = dict(user_input)
                        self._legacy_entry_id = legacy[0].entry_id
                        self._legacy_account_id = account.id
                        return await self.async_step_legacy_import()
                    return self.async_create_entry(
                        title=user_input[CONF_EMAIL], data=user_input
                    )

                # this is a reauth attempt
                self._abort_if_unique_id_mismatch(reason="already_configured")
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(),
                    data={**self._get_reauth_entry().data, **user_input},
                )

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )

    async def async_step_legacy_import(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Explicitly opt into copying settings and history from a disabled entry."""
        if user_input is not None:
            legacy = self.hass.config_entries.async_get_entry(self._legacy_entry_id)
            matching = matching_legacy_entries(self.hass, self._legacy_account_id)
            if (legacy is None or legacy not in matching or legacy.disabled_by is None
                    or any(old.disabled_by is None for old in matching)):
                return self.async_abort(reason="legacy_changed")
            credentials = dict(self._legacy_credentials)
            options = {}
            if user_input["copy_legacy"] == "yes":
                credentials[LEGACY_ENTRY_ID] = legacy.entry_id
                options = dict(legacy.options)
            return self.async_create_entry(
                title=credentials[CONF_EMAIL], data=credentials, options=options
            )
        return self.async_show_form(
            step_id="legacy_import",
            data_schema=probatio.Schema({
                probatio.Required("copy_legacy", default="no"): probatio.In({"yes": "Copy settings and history", "no": "Start fresh"}),
            }),
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Get new credentials if the current ones don't work anymore."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> ConfigFlowResult:
        """Dialog that informs the user that reauth is required."""
        if user_input is None:
            # same as DATA_SCHEMA but with default email
            data_schema = probatio.Schema(
                {
                    probatio.Required(
                        CONF_EMAIL,
                        default=self._get_reauth_entry().data.get(CONF_EMAIL),
                    ): str,
                    probatio.Required(probatio.Secret(CONF_PASSWORD)): str,
                }
            )
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=data_schema,
            )
        return await self.async_step_user(user_input)


MODE_DESCRIPTIONS = {
    "ON": "The light turns on normally (not a colour or dynamic effect test).",
    "HIGH_SPEED_WHEEL": "The colours cycle quickly.",
    "LOW_SPEED_WHEEL": "The colours cycle slowly.",
    "HIGH_SPEED_COLOR_WHEEL": "The colours cycle quickly using this alternative mode.",
    "FULL_DYNAMIC_RGB": "The light displays a changing RGB colour effect, not simply white.",
    "PARTY": "The light displays a visibly changing party effect.",
    "COLOR_WHEEL": "The light cycles through multiple colours.",
}


class SmartTubLightOptionsFlow(OptionsFlowWithReload):
    """Commission all or selected lights on one discovered spa."""

    @staticmethod
    def _reload_blocked(
        controller: SmartTubController, *, finishing: CommissioningSession | None = None
    ) -> bool:
        """A changed option reloads every spa sharing this entry."""
        return any(
            manager.reload_pending
            or manager.pending_count
            or manager.unresolved_commands
            or (manager.commissioning is not None and manager.commissioning is not finishing)
            for manager in controller.commands.values()
        )

    def _save_options(self, controller: SmartTubController, data: dict) -> ConfigFlowResult:
        """Prevent new commands between the busy check and HA's scheduled reload."""
        result = self.async_create_entry(title="", data=data)
        if self.automatic_reload and data != self.config_entry.options:
            for manager in controller.commands.values():
                manager.reload_pending = True
        return result

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init", menu_options=["lighting", "command_settings", "advanced_diagnostics", "energy_thermal"]
        )

    async def async_step_energy_thermal(self, user_input=None) -> ConfigFlowResult:
        controller = getattr(self.config_entry, "runtime_data", None)
        if controller is None or not controller.coordinators:
            return self.async_abort(reason="not_loaded")
        if self._reload_blocked(controller):
            return self.async_abort(reason="command_settings_busy")
        options = self.config_entry.options
        if user_input is not None:
            data = {**options,
                    OPTION_ENERGY: user_input[OPTION_ENERGY] == "on",
                    OPTION_THERMAL: user_input[OPTION_THERMAL] == "on"}
            # Retire the V0.8.1 user-adjustable settings. Runtime polling and
            # conversion never consult these legacy keys, even before saving.
            data.pop("energy_interval_minutes", None)
            data.pop("energy_conversion_factor", None)
            return self._save_options(controller, data)
        return self.async_show_form(
            step_id="energy_thermal",
            data_schema=probatio.Schema({
                probatio.Required(OPTION_ENERGY, default="on" if options.get(OPTION_ENERGY) is True else "off"):
                    probatio.In({"off": "Disabled", "on": "Enabled"}),
                probatio.Required(OPTION_THERMAL, default="on" if options.get(OPTION_THERMAL) is True else "off"):
                    probatio.In({"off": "Disabled", "on": "Enabled"}),
            }),
        )

    async def async_step_advanced_diagnostics(self, user_input=None) -> ConfigFlowResult:
        controller = getattr(self.config_entry, "runtime_data", None)
        if controller is None or not controller.coordinators:
            return self.async_abort(reason="not_loaded")
        if self._reload_blocked(controller):
            return self.async_abort(reason="command_settings_busy")
        if user_input is not None:
            return self._save_options(controller, {
                **self.config_entry.options,
                OPTION_HARDWARE: user_input[OPTION_HARDWARE] == "on",
            })
        options = self.config_entry.options
        return self.async_show_form(
            step_id="advanced_diagnostics",
            data_schema=probatio.Schema({
                probatio.Required(OPTION_HARDWARE, default="on" if options.get(OPTION_HARDWARE) is True else "off"):
                    probatio.In({"off": "Disabled (manual refresh only)", "on": "Enabled"}),
            }),
        )

    async def async_step_command_settings(self, user_input=None) -> ConfigFlowResult:
        controller = getattr(self.config_entry, "runtime_data", None)
        if controller is None or not controller.coordinators:
            return self.async_abort(reason="not_loaded")
        if self._reload_blocked(controller):
            return self.async_abort(reason="command_settings_busy")
        if user_input is not None:
            return self._save_options(controller, {
                **self.config_entry.options,
                OPTION_DEBOUNCE: int(user_input[OPTION_DEBOUNCE]),
                OPTION_CONFIRM: int(user_input[OPTION_CONFIRM]),
            })
        debounce = str(int(self.config_entry.options.get(OPTION_DEBOUNCE, DEBOUNCE_SECONDS)))
        confirm = str(int(self.config_entry.options.get(OPTION_CONFIRM, CONFIRM_SECONDS)))
        return self.async_show_form(
            step_id="command_settings",
            data_schema=probatio.Schema({
                probatio.Required(OPTION_DEBOUNCE, default=debounce):
                    probatio.In({str(x): f"{x} seconds" for x in range(0, 6)}),
                probatio.Required(OPTION_CONFIRM, default=confirm):
                    probatio.In({str(x): f"{x} seconds" for x in range(15, 61, 5)}),
            }),
        )

    async def async_step_lighting(self, user_input=None) -> ConfigFlowResult:
        controller = getattr(self.config_entry, "runtime_data", None)
        if controller is None or not controller.coordinators:
            return self.async_abort(reason="not_loaded")
        self._choices = {}
        self._labels = {}
        for spa in controller.spas:
            manager = controller.commands[spa.id]
            lights = ordered_zones(manager.confirmed["lights"].values())
            if not lights:
                continue
            all_key = str(len(self._choices))
            self._choices[all_key] = (spa, manager, lights, lights)
            self._labels[all_key] = f"{spa.name}: all lighting zones"
            for light in lights:
                key = str(len(self._choices))
                self._choices[key] = (spa, manager, lights, [light])
                self._labels[key] = f"{spa.name}: zone {light.zone} {zone_label(light)}"
        if not self._choices:
            return self.async_abort(reason="no_light_zones")
        return await self.async_step_select_zones()

    async def async_step_select_zones(self, user_input=None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(
                step_id="select_zones",
                data_schema=probatio.Schema({
                    probatio.Required("selection", default=next(iter(self._choices))):
                        probatio.In(self._labels)
                }),
            )
        spa, manager, all_lights, selected = self._choices[user_input["selection"]]
        controller = getattr(self.config_entry, "runtime_data", None)
        if controller is None or controller.commands.get(spa.id) is not manager:
            return self.async_abort(reason="not_loaded")
        self._spa, self._selected = spa, selected
        self._session = CommissioningSession(manager, [light.zone for light in all_lights])
        if not self._session.acquire():
            return self.async_abort(reason="commands_pending")
        options = self.config_entry.options
        stored = options.get(OPTION_PROFILES, {})
        self._profiles = dict(stored) if isinstance(stored, dict) else {}
        for spa_id, commands in controller.commands.items():
            zones = saved_profiles(options, spa_id)
            if zones is None:
                # Repairing one zone must not enable legacy controls on its siblings.
                self._profiles[str(spa_id)] = {
                    str(zone): {"modes": []} for zone in commands.confirmed["lights"]
                }
            elif spa_id == spa.id:
                self._profiles[str(spa_id)] = dict(zones)
        self._index = 0
        return await self.async_step_start()

    def _expired(self):
        return self._session.closed

    async def _cancel(self):
        ok = await self._session.close(cleanup=True)
        return self.async_abort(reason="cancelled" if ok else "cleanup_failed")

    def _form(self, step, choices, *, placeholders=None, errors=None, default=None, question=None):
        # HA uses the schema field name as the label if no translation exists.
        # A literal question therefore remains visible immediately above the choices.
        self._answer_field = question or "answer"
        field = probatio.Required(self._answer_field, **({"default": default} if default else {}))
        return self.async_show_form(
            step_id=step, data_schema=probatio.Schema({field: probatio.In(choices)}),
            description_placeholders=placeholders or {}, errors=errors or {},
        )

    def _answer(self, user_input):
        return user_input[self._answer_field]

    async def async_step_start(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        errors = {}
        if user_input is not None:
            if self._answer(user_input) == "cancel":
                return await self._cancel()
            if await self._session.verify_off():
                return await self._start_zone()
            errors["base"] = "lights_not_off"
        return self._form("start", {"yes": "All lights are physically off", "cancel": "Cancel"},
                          errors=errors)

    async def _start_zone(self):
        self._zone = self._selected[self._index]
        self._colour_changing = None
        self._modes = ()
        self._mode_index = 0
        self._outcomes, self._probes = {}, {}
        self._physical_dimming = False
        self._brightness_mode = None
        self._scan_task = None
        self._scan_error = False
        self._assessments = {}
        self._scan_modes = ()
        self._physical_review = False
        return await self.async_step_colour_capability()

    async def async_step_colour_capability(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        if user_input is not None:
            answer = self._answer(user_input)
            if answer == "cancel":
                return await self._cancel()
            # Unknown follows full discovery rather than assuming white-only.
            self._colour_changing = False if answer == "no" else True if answer == "yes" else None
            self._modes = mode_plan(zone_label(self._zone), self._colour_changing is not False)
            return await self._send_current_mode()
        return self._form("colour_capability",
                          {"yes": "Yes", "no": "No", "unsure": "Not sure — test all modes", "cancel": "Cancel"},
                          question=f"Can the lights in zone {self._zone.zone} change colour?",
                          placeholders=self._zone_context())

    def _zone_context(self):
        return {"zone": str(self._zone.zone), "zone_type": zone_label(self._zone) or "Not reported",
                "index": str(self._index + 1), "total": str(len(self._selected))}

    async def _send_current_mode(self):
        if self._expired():
            return self.async_abort(reason="expired")
        self._mode = self._modes[self._mode_index]
        self._mode_error = await self._session.send_mode(self._zone.zone, self._mode)
        return await self.async_step_mode()

    async def async_step_mode(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        if user_input is not None:
            answer = self._answer(user_input)
            if answer == "cancel":
                return await self._cancel()
            if answer == "retry":
                return await self._send_current_mode()
            if self._mode_error:
                observation = "physical_no_output_or_change" if answer == "no_output" else "unresolved"
                self._outcomes[self._mode] = f"api_error: {self._mode_error}; {observation}"
            elif answer == "yes":
                verified = await self._session.verify_mode(self._zone.zone, self._mode)
                self._outcomes[self._mode] = ("verified" if verified else
                                              "accepted_physical_yes_readback_unconfirmed")
            elif answer == "no":
                self._outcomes[self._mode] = "accepted_physical_no"
            else:
                self._outcomes[self._mode] = "accepted_unresolved"
            if self._colour_changing is False and self._outcomes.get(self._mode) == "verified":
                self._brightness_mode = self._mode
                return await self.async_step_dimming_prepare()
            self._mode_index += 1
            if self._mode_index < len(self._modes):
                if self._mode not in DYNAMIC_MODES and self._modes[self._mode_index] in DYNAMIC_MODES:
                    return await self.async_step_dynamic_intro()
                return await self._send_current_mode()
            if self._colour_changing is False:
                return await self._finish_zone()
            return await self.async_step_dimming_prepare()
        description = MODE_DESCRIPTIONS.get(
            self._mode, f"The target light is visibly {self._mode.lower()}."
        )
        stage, position, total = mode_progress(self._mode, self._modes)
        placeholders = {**self._zone_context(), "mode": self._mode,
                        "stage": str(stage), "stage_name": "Dynamic effects" if stage == 2 else "Static colours and ON",
                        "expected": description, "test": str(position),
                        "tests": str(total), "api_result": self._mode_error or "Accepted"}
        question = f"Did the zone {self._zone.zone} light turn {self._mode.lower()}?"
        if self._mode == "ON":
            question = f"Did the zone {self._zone.zone} light turn on?"
        elif self._mode in DYNAMIC_MODES:
            question = f"Did the zone {self._zone.zone} light show the {self._mode.lower().replace('_', ' ')} effect?"
        if self._mode_error:
            question += f" (API: {self._mode_error})"
            choices = {"no_output": "No", "retry": "Repeat", "skip": "Unsure", "cancel": "Cancel"}
        else:
            choices = {"yes": "Yes", "no": "No", "retry": "Repeat", "cancel": "Cancel"}
        return self._form("mode_error" if self._mode_error else "mode", choices,
                          question=question, placeholders=placeholders)

    async def async_step_mode_error(self, user_input=None) -> ConfigFlowResult:
        return await self.async_step_mode(user_input)

    async def async_step_dynamic_intro(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        if user_input is not None:
            if self._answer(user_input) == "cancel":
                return await self._cancel()
            return await self._send_current_mode()
        return self._form("dynamic_intro", {"next": "Start dynamic effect tests", "cancel": "Cancel"},
                          placeholders={**self._zone_context(),
                              "verified": str(sum(v == "verified" for v in self._outcomes.values())),
                              "tested": str(len(self._outcomes))})

    async def async_step_dimming_prepare(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        self._scan_modes = scan_plan(self._outcomes, zone_label(self._zone), self._colour_changing is not False)
        if user_input is not None:
            answer = self._answer(user_input)
            if answer == "cancel":
                return await self._cancel()
            if answer == "skip":
                return await self._finish_zone()
            if answer == "scan" and self._scan_modes:
                return await self.async_step_auto_dimming()
        choices = {}
        if self._scan_modes:
            choices["scan"] = "Start automated dimming assessment"
        choices.update({"skip": "Skip dimming — unverified", "cancel": "Cancel"})
        return self._form("dimming_prepare", choices, placeholders={
            **self._zone_context(), "available": ", ".join(self._scan_modes) or "None verified",
        })

    async def async_step_auto_dimming(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        if self._scan_task is None:
            self._scan_task = self._session.manager._spawn(
                self._session.assess_all(self._zone.zone, self._scan_modes, self.async_update_progress),
                "smarttub_auto_brightness",
            )
        if not self._scan_task.done():
            return self.async_show_progress(
                step_id="auto_dimming", progress_action="auto_dimming",
                progress_task=self._scan_task,
                description_placeholders={**self._zone_context(), "mode": ", ".join(self._scan_modes)},
            )
        try:
            self._assessments = await self._scan_task
        except asyncio.CancelledError:
            await self._session.close(cleanup=True)
            return self.async_abort(reason="cancelled")
        except Exception:
            self._scan_error = True
            self._assessments = {}
        finally:
            self._scan_task = None
        if self._expired():
            return self.async_abort(reason="expired")
        return self.async_show_progress_done(next_step_id="dimming_review")

    async def async_step_dimming_review(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        if user_input is not None:
            answer = self._answer(user_input)
            if answer == "cancel":
                return await self._cancel()
            if answer == "retry":
                self._scan_error = False
                self._assessments = {}
                return await self.async_step_auto_dimming()
            if answer == "on_off":
                for result in self._assessments.values():
                    result.update(dimming="unverified", steps=[])
            elif answer == "experimental":
                for result in self._assessments.values():
                    if result.get("recommended_dimming") == "mode_only":
                        result.update(dimming="experimental", steps=[])
            self._physical_review = answer == "physical"
            return await self._finish_zone()
        choices = {
            "physical": "Accept recommended profiles — I observed the reported changes",
            "accept": "Accept recommended profiles — API evidence only",
            "retry": "Repeat automated assessment",
            "on_off": "Do not enable dimming", "cancel": "Cancel",
        }
        if any(r.get("recommended_dimming") == "mode_only" for r in self._assessments.values()):
            choices["experimental"] = "Override mode-only recommendation — attempt unverified brightness (experimental)"
        return self._form("dimming_review", choices, default="accept", placeholders={**self._zone_context(), "mode": ", ".join(self._scan_modes),
            "dimming": assessment_summary(self._assessments),
            "status": "Scan interrupted" if self._scan_error else "API assessment finished",
        })

    @callback
    def async_remove(self) -> None:
        """On closing/aborting the dialog, cancel the scan and clean up."""
        session = getattr(self, "_session", None)
        if session is None or session.closed:
            return
        task = getattr(self, "_scan_task", None)
        if task is not None and not task.done():
            task.cancel()
        session.manager._spawn(session.close(cleanup=True), "smarttub_commissioning_cleanup")

    async def _finish_zone(self):
        profile = build_profile(self._outcomes, {}, False, self._colour_changing)
        reference = next((mode for mode in self._assessments if mode not in DYNAMIC_MODES), None)
        static = self._assessments.get(reference, {})
        profile["brightness_test_mode"] = reference
        profile["dimming"] = static.get("dimming", "unverified")
        profile["steps"] = static.get("steps", [])
        profile["brightness_samples"] = static.get("samples", {})
        profile["physical_dimming"] = self._physical_review
        profile["effect_dimming"] = self._assessments
        profile["dimming_assessment_version"] = 3
        profile["assessment_summary"] = assessment_summary(self._assessments)
        self._profiles.setdefault(str(self._spa.id), {})[str(self._zone.zone)] = profile
        self._summary = profile
        await self._session.reset_all()
        return await self.async_step_boundary()

    async def async_step_boundary(self, user_input=None) -> ConfigFlowResult:
        if self._expired():
            return self.async_abort(reason="expired")
        errors = {}
        if user_input is not None:
            if self._answer(user_input) == "cancel":
                return await self._cancel()
            if not await self._session.verify_off():
                errors["base"] = "lights_not_off"
            elif self._index + 1 < len(self._selected):
                self._index += 1
                return await self._start_zone()
            else:
                # A command may have started during either all-off reading.
                # Leave this zone and its draft intact for a verified retry.
                controller = getattr(self.config_entry, "runtime_data", None)
                if controller is None or controller.commands.get(self._spa.id) is not self._session.manager:
                    return self.async_abort(reason="not_loaded")
                if self._reload_blocked(controller, finishing=self._session):
                    errors["base"] = "lighting_save_busy"
                else:
                    result = self._save_options(
                        controller, {**self.config_entry.options, OPTION_PROFILES: self._profiles}
                    )
                    try:
                        await self._session.close(cleanup=False)
                    except (Exception, asyncio.CancelledError):
                        for manager in controller.commands.values():
                            manager.reload_pending = False
                        raise
                    return result
        return self._form("boundary", {"yes": f"All lights off — continue (zone {self._zone.zone}: {self._summary['assessment_summary']})",
                                      "cancel": "Cancel without saving"}, errors=errors,
                          placeholders={**self._zone_context(),
                              "modes": ", ".join(self._summary["modes"]) or "None verified",
                              "dimming": self._summary["assessment_summary"],
                              "brightness_mode": self._summary["brightness_test_mode"] or "Not tested",
                              "levels": ", ".join(map(str, self._summary["steps"])) or "Not applicable"})
