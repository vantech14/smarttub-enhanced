"""Optimistic command queue and independent targeted confirmation cache."""

import asyncio
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
import math
from time import monotonic
from typing import Any

from .const import DEFAULT_MAX_TEMP, DEFAULT_MIN_TEMP, WRITE_SECONDS
from .freshness import Freshness
from .pump_model import next_speed, pump_kind
from .thermal_tracking import stamp

_LOGGER = logging.getLogger(__name__)
POLL_SECONDS = 1.0
CONFIRM_SECONDS = 30.0
READ_SECONDS = 5.0
DEBOUNCE_SECONDS = 3.0
OPTION_DEBOUNCE = "command_debounce_seconds"
OPTION_CONFIRM = "command_confirmation_seconds"
UNCONFIRMED = ("write_unconfirmed", "confirmation_timeout", "unexpected_readback")
FAILURES = ("preflight_failed", "previous_unconfirmed", "write_rejected", *UNCONFIRMED)
FULL_GUARD_SECONDS = 5.0
KINDS = ("pumps", "lights", "config")
CONFIG_TEMPERATURE = "setTemperature"
CONFIG_HEAT_MODE = "heatMode"
CONFIG_HEAT_MODES = {"AUTO": "auto", "ECONOMY": "night", "DAY": "day"}
CONFIG_KEYS = (CONFIG_TEMPERATURE, CONFIG_HEAT_MODE)

type ConfigValue = float | str
type ConfigReading = tuple[ConfigValue, str]


def confirmation_delay(elapsed: float) -> float:
    """Time between readbacks, measured from the start of this stage."""
    if elapsed < 5:
        return POLL_SECONDS
    return 2.0 if elapsed < 15 else 5.0


@dataclass
class Request:
    key: Any
    target: Any
    ready: float
    submitted: float = field(default_factory=monotonic)
    light_method: str = "combined"
    pump_identity: tuple[str, str] | None = None
    pump_start: str | None = None
    write_started_at: datetime | None = None
    poll_match: Any = None

    def matches_pump(self, pump) -> bool:
        """A queued toggle must still refer to the same type and capability."""
        return (
            pump is not None
            and pump.id == self.key
            and (pump.type.name, pump.speed) == self.pump_identity
        )


class CommandManager:
    """One queue per spa/endpoint; serialize writes and share endpoint readbacks."""

    def __init__(self, spa, notify, spawn, *, debounce=None, confirmation=None, refresh=None, temperature_failure=None):
        self.spa = spa
        self._notify = notify
        self._spawn = spawn
        self._refresh = refresh
        self._temperature_failure = temperature_failure
        self.confirmed = {kind: {} for kind in KINDS}
        # Polls and reads for other pumps can overwrite the shared state cache.
        self._last_pump_targets: dict[Any, tuple[bool | str, datetime]] = {}
        self._pump_baselines: dict[Any, tuple[bool | str, datetime]] = {}
        self._recheck_pumps: set[Any] = set()
        self._latest_pump_status_at: datetime | None = None
        self._revision = {kind: 0 for kind in KINDS}
        self._guard_until = {kind: 0.0 for kind in KINDS}
        self._queue = {kind: {} for kind in KINDS}
        self._pending = {kind: {} for kind in KINDS}
        self._tasks = {}
        self._active = {kind: {} for kind in KINDS}
        self._uncertain = {kind: {} for kind in KINDS}
        self._config_recovery: dict[str, ConfigReading] = {}
        self._wake = {kind: asyncio.Event() for kind in KINDS}
        self.debounce = debounce
        self.confirmation = confirmation
        if confirmation is not None and (
            type(confirmation) not in (int, float) or not 0 < confirmation <= 60
        ):
            self.confirmation = CONFIRM_SECONDS
        self.results = {}
        self.details = {}
        self.history = deque(maxlen=100)
        self.commissioning = None
        self.reload_pending = False
        self.confirmation_delays: dict[str, float] = {}
        self.last_unconfirmed_at: datetime | None = None

    def snapshot(self):
        """Capture revisions before the fullStatus HTTP request."""
        return self._revision.copy()

    def _accept_full(self, kind, revision):
        return (
            not (kind == "lights" and self.commissioning is not None)
            and self._revision[kind] == revision[kind]
            and not self._pending[kind]
            and monotonic() >= self._guard_until[kind]
        )

    def reset_poll_recovery(self):
        """A failed or suspect poll breaks consecutive recovery evidence."""
        self._config_recovery.clear()
        for kind in ("pumps", "lights"):
            for step in self._uncertain[kind].values():
                step.poll_match = None

    def observe_full(self, kind, values, revision, *, observed_at=None):
        """Replace the inventory only when a full snapshot is safe to accept."""
        if self._accept_full(kind, revision):
            self.confirmed[kind] = dict(values)
            if kind == "pumps":
                if observed_at is not None:
                    self._latest_pump_status_at = observed_at
                # Even the first command after startup can be contradicted by
                # stale /pumps data. Keep this independent of targeted reads.
                baseline_at = observed_at or datetime.now(UTC)
                self._pump_baselines = {
                    key: (self._state(kind, item), baseline_at)
                    for key, item in self.confirmed[kind].items()
                }
            self._reconcile_equipment(kind, observed_at)
        else:
            for step in self._uncertain[kind].values():
                step.poll_match = None
        return dict(self.confirmed[kind])

    def _reconcile_equipment(self, kind, observed_at):
        """Resolve only the outstanding step. Never resume a staged command."""
        unresolved = self._uncertain[kind]
        for key, step in list(unresolved.items()):
            item = self.confirmed[kind].get(key)
            if (
                observed_at is None or step.write_started_at is None
                or observed_at < step.write_started_at
                or (kind == "pumps" and not step.matches_pump(item))
                or not self._matches(kind, step)
            ):
                step.poll_match = None
                continue
            actual = self._state(kind, item)
            if step.poll_match != actual:
                step.poll_match = actual
                continue
            if kind == "pumps":
                self._remember_pump_target(step)
            # Preserve the original command result and history for diagnostics.
            del unresolved[key]

    async def async_observe_config(self, state, revision) -> None:
        """Refresh thermostat settings and reconcile ambiguous writes during polling."""
        if not self._accept_full("config", revision):
            return
        values = self._config_values(state)
        readings: dict[str, ConfigReading] = {
            key: (value, "fullStatus") for key, value in values.items()
        }
        missing = set(CONFIG_KEYS) - readings.keys()
        if missing:
            try:
                fallback = await self._get_status_config()
            except Exception as err:
                _LOGGER.debug("SmartTub thermostat fallback read failed: %s", self._error_label(err))
            else:
                readings.update({key: (fallback[key], "status") for key in missing if key in fallback})
        if self._accept_full("config", revision):
            self._reconcile_polled_config(readings)

    def _reconcile_polled_config(self, readings: dict[str, ConfigReading]) -> None:
        unresolved = self._uncertain["config"]
        for key in CONFIG_KEYS:
            reading = readings.get(key)
            if key in unresolved:
                previous = self._config_recovery.pop(key, None)
                if reading is None:
                    continue
                if reading != previous:
                    self._config_recovery[key] = reading
                    continue
                unresolved.pop(key)
            if reading is not None:
                self.confirmed["config"][key] = reading[0]

    @staticmethod
    def _config_values(state) -> dict[str, ConfigValue]:
        """Extract thermostat settings from a status response."""
        values: dict[str, ConfigValue] = {}
        raw = getattr(state, "set_temperature", None)
        if raw is not None and not isinstance(raw, bool):
            try:
                value = float(raw)
            except (TypeError, ValueError, OverflowError):
                pass
            else:
                if math.isfinite(value):
                    values[CONFIG_TEMPERATURE] = value
        mode = getattr(state, "heat_mode", None)
        name = getattr(mode, "name", mode)
        if isinstance(name, str):
            values[CONFIG_HEAT_MODE] = name
        return values

    async def _get_status_config(self) -> dict[str, ConfigValue]:
        async with asyncio.timeout(READ_SECONDS):
            return self._config_values(await self.spa.get_status())

    def actual(self, kind, key):
        return self.confirmed[kind][key]

    @staticmethod
    def _state(kind, item):
        if kind == "pumps":
            if pump_kind(item) == "select":
                return item.state.name
            return item.state.name != "OFF"
        if kind == "config":
            return item
        return (item.mode, item.intensity)

    def displayed(self, kind, key):
        request = self._pending[kind].get(key)
        if request is not None:
            return request.target
        if kind == "config":
            return self.confirmed[kind].get(key)
        return self._state(kind, self.actual(kind, key))

    @staticmethod
    def _serializable(kind, target):
        if target is None:
            return None
        if kind == "lights":
            return {"mode": target[0].name, "brightness_pct": target[1]}
        return target

    def status(self, kind, key):
        pending = self._pending[kind].get(key)
        active = self._active[kind].get(key)
        if pending is not None:
            if active is not None:
                return "queued" if active is not pending else "awaiting_confirmation"
            return "debouncing" if pending.ready > monotonic() else "queued"
        outcome = self.results.get(f"{kind}:{key}", "idle")
        if outcome in FAILURES or outcome == "cancelled":
            return "failed"
        return "confirmed" if outcome in ("confirmed", "already_confirmed", "confirmed_after_write_error", "confirmed_mode_only") else "idle"

    def entity_attributes(self, kind, key):
        status = self.status(kind, key)
        pending = self._pending[kind].get(key)
        active = self._active[kind].get(key)
        details = self.details.get(f"{kind}:{key}", {})
        confirmed = self.confirmed[kind].get(key)
        return {
            "command_pending": pending is not None,
            "command_status": status,
            "requested_state": self._serializable(kind, pending.target) if pending else details.get("requested"),
            "in_flight_state": self._serializable(kind, active.target) if active else None,
            "confirmed_state": self._serializable(kind, self._state(kind, confirmed)) if confirmed is not None else None,
            "last_command_result": self.results.get(f"{kind}:{key}", "idle"),
            "last_write_seconds": details.get("write_seconds"),
            "last_confirmation_seconds": details.get("confirmation_seconds"),
            "last_readback_error": details.get("readback_error"),
            "lighting_command_stage": details.get("stage"),
            "lighting_mode_only_fallback": details.get("mode_only_fallback", False),
            "lighting_command_stages": details.get("stages"),
            "full_status_readback": details.get("full_status_actual"),
            "status_endpoint_readback": details.get("status_endpoint_actual"),
            "status_endpoint_error": details.get("status_endpoint_error"),
            "discarded_target": details.get("discarded_target"),
            "previous_write_unresolved": key in self._uncertain[kind],
        }

    def icon(self, kind, key, normal):
        return {"debouncing": "mdi:timer-sand", "queued": "mdi:tray-full",
                "awaiting_confirmation": "mdi:sync", "failed": "mdi:alert-circle-outline"}.get(
                    self.status(kind, key), normal)

    @property
    def pending_count(self):
        return sum(len(items) for items in self._pending.values())

    @property
    def unresolved_commands(self) -> list[str]:
        """Return the settings with a write still awaiting stable readback."""
        return [f"{kind}:{key}" for kind, items in self._uncertain.items() for key in items]

    @staticmethod
    def _normalize_config_target(key, target):
        if key == CONFIG_TEMPERATURE:
            if (
                isinstance(target, bool)
                or not isinstance(target, (int, float))
                or not DEFAULT_MIN_TEMP <= target <= DEFAULT_MAX_TEMP
            ):
                raise ValueError(
                    f"Target temperature must be between {DEFAULT_MIN_TEMP:g} "
                    f"and {DEFAULT_MAX_TEMP:g} degrees Celsius"
                )
            return round(float(target), 1)
        if key != CONFIG_HEAT_MODE or target not in CONFIG_HEAT_MODES:
            raise ValueError("Unsupported thermostat setting")
        return target

    def submit(self, kind, key, target, *, light_method="combined"):
        """Publish requested state before starting any network operation."""
        if self.reload_pending:
            raise ValueError("SmartTub configuration reload pending")
        if kind in ("pumps", "lights") and key not in self.confirmed[kind]:
            raise ValueError("Equipment is unavailable")
        if kind == "lights" and self.commissioning is not None:
            raise ValueError("Lighting commissioning is active")
        if kind == "config":
            target = self._normalize_config_target(key, target)
        current = self._pending[kind].get(key)
        if current is not None and current.target == target and current.light_method == light_method:
            return
        if kind == "pumps":
            pump = self.actual(kind, key)
            category = pump_kind(pump)
            if category == "switch" and type(target) is not bool:
                raise ValueError("Single-speed pump requires a boolean target")
            if category == "select" and target not in ("OFF", "LOW", "HIGH"):
                raise ValueError("Two-speed pump requires OFF, LOW or HIGH")
            if category not in ("switch", "select"):
                raise ValueError("Pump is read-only")
        ready = monotonic() + (DEBOUNCE_SECONDS if self.debounce is None else self.debounce)
        request = Request(key, target, ready, light_method=light_method)
        if kind == "pumps":
            request.pump_identity = (pump.type.name, pump.speed)
        self._revision[kind] += 1
        self._queue[kind][key] = request
        self._pending[kind][key] = request
        self.results[f"{kind}:{key}"] = "pending"
        self._wake[kind].set()
        self._notify()
        task = self._tasks.get(kind)
        if task is None or task.done():
            self._tasks[kind] = self._spawn(self._run(kind), f"smarttub_{kind}_commands")

    async def _fetch(self, kind):
        """Read targeted state without publishing an unverified preflight sample."""
        async with asyncio.timeout(READ_SECONDS):
            if kind == "pumps":
                values = await self.spa.get_pumps()
            elif self.commissioning is not None:
                values = await self.spa.get_lights(strict=True)
            else:
                values = await self.spa.get_lights()
        key_name = "id" if kind == "pumps" else "zone"
        return {getattr(item, key_name): item for item in values}

    def _remember_pump_target(self, request: Request) -> None:
        confirmed = (request.target, datetime.now(UTC))
        self._last_pump_targets[request.key] = confirmed
        self._pump_baselines[request.key] = confirmed
        self._recheck_pumps.discard(request.key)

    def _pump_conflict_at(self, request: Request, sample) -> datetime | None:
        """Find the newest evidence contradicted by a proposed toggle."""
        actual = self._state("pumps", sample)
        if actual == request.target:
            return None
        baseline, at = self._pump_baselines.get(request.key, (None, None))
        conflict = at if actual != baseline else None
        target, confirmed_at = self._last_pump_targets.get(request.key, (None, None))
        if target == request.target and (conflict is None or confirmed_at > conflict):
            return confirmed_at
        return conflict

    async def _verify_pump_change(self, request: Request, sample, confirmed_at: datetime) -> None:
        """Two identical /pumps reads can both predate a poll or confirmed target."""
        detail = self.details[f"pumps:{request.key}"]
        try:
            async with asyncio.timeout(READ_SECONDS):
                full = await self.spa.get_status_full()
        except Exception as err:
            detail["readback_error"] = self._error_label(err)
            raise
        # Assess this read independently, without publishing an unrelated
        # inventory or advancing the operational coordinator's recovery state.
        freshness = Freshness()
        freshness.observe(full.properties, datetime.now(UTC))
        item = next((pump for pump in full.pumps if pump.id == request.key), None)
        same_pump = request.matches_pump(item)
        if same_pump:
            detail["full_status_actual"] = self._state("pumps", item)
        at = freshness.status_at
        # A newer overall timestamp can reflect an unrelated spa setting.
        fields = full.properties.get("fieldsLastUpdated")
        pumps_at = stamp(fields["pumps"]) if isinstance(fields, dict) and "pumps" in fields else at
        if (
            freshness.stale is not False or freshness.online is False
            or at is None or at <= confirmed_at
            or pumps_at is None or not confirmed_at < pumps_at <= at
            or (self._latest_pump_status_at is not None and at < self._latest_pump_status_at)
            or not same_pump or item.state.name != sample.state.name
        ):
            detail["readback_error"] = "No newer fullStatus confirming pump change"
            raise ValueError("Unverified pump change")

    async def _read(self, kind, *, pump_preflight: Request | None = None):
        """Read pumps or lights and update their targeted state."""
        fresh = await self._fetch(kind)
        if pump_preflight is not None:
            key = pump_preflight.key
            previous = self.confirmed[kind].get(key)
            first = fresh.get(key)
            conflict_at = self._pump_conflict_at(pump_preflight, first) if first is not None else None
            if pump_preflight.matches_pump(first) and (
                previous is None or previous.state.name != first.state.name
                or conflict_at is not None or key in self._recheck_pumps
            ):
                await self._pause(kind, monotonic())
                fresh = await self._fetch(kind)
                second = fresh.get(key)
                if (
                    pump_preflight.matches_pump(second)
                    and self._state(kind, second) != pump_preflight.target
                ):
                    if first.state.name != second.state.name:
                        raise ValueError("Inconsistent pump preflight")
                    if conflict_at is not None and self._pending[kind].get(key) is pump_preflight:
                        await self._verify_pump_change(pump_preflight, second, conflict_at)
        self.confirmed[kind].update(fresh)
        self._revision[kind] += 1
        self._guard_until[kind] = monotonic() + FULL_GUARD_SECONDS
        self._notify()
        return fresh

    def _matches(self, kind, request):
        item = self.confirmed[kind].get(request.key)
        if item is None:
            return False
        if kind == "lights" and request.target[1] == 0:
            return item.intensity == 0
        if kind == "lights" and request.light_method in ("mode_only", "combined_mode"):
            return item.mode == request.target[0] and item.intensity > 0
        return self._state(kind, item) == request.target

    @staticmethod
    def _error_label(err):
        """Return exception type and HTTP status only; never URLs or bodies."""
        candidates = (err, err.__cause__, err.__context__, *err.args)
        for candidate in candidates:
            status = getattr(candidate, "status", None)
            if type(status) is int and 100 <= status <= 599:
                return f"{type(err).__name__} HTTP {status}"
        return type(err).__name__

    async def _pause(self, kind, began, retry_after=0):
        delay = max(confirmation_delay(monotonic() - began), retry_after or 0)
        self.confirmation_delays[kind] = delay
        try:
            await asyncio.sleep(delay)
        finally:
            self.confirmation_delays.pop(kind, None)

    async def _confirm(self, kind, request, *, stable_actual=False, mode_only=False):
        """Bounded read-only reconciliation; require two consecutive fresh matches."""
        began = monotonic()
        detail = self.details[f"{kind}:{request.key}"]
        count = 0
        previous = None
        try:
            async with asyncio.timeout(CONFIRM_SECONDS if self.confirmation is None else self.confirmation):
                while True:
                    retry_after = None
                    try:
                        fresh = await self._read(kind)
                    except Exception as err:
                        detail["readback_error"] = self._error_label(err)
                        retry_after = getattr(err, "retry_after", None)
                        if getattr(err, "authentication_failed", False):
                            return False
                        count = 0
                    else:
                        item = fresh.get(request.key)
                        actual = self._state(kind, item) if item is not None else None
                        detail["actual"] = self._serializable(kind, actual)
                        if kind == "pumps" and request.pump_identity is not None:
                            # The starting speed can linger while the cloud catches up.
                            # Any third speed or changed hardware invalidates this step,
                            # even if later samples would have matched.
                            if not request.matches_pump(item):
                                detail["unexpected_readback"] = "pump missing or capability changed"
                            elif request.pump_start is not None and actual not in (
                                request.pump_start, request.target
                            ):
                                detail["unexpected_readback"] = "unexpected pump speed"
                            if "unexpected_readback" in detail:
                                detail["readback_error"] = detail["unexpected_readback"]
                                return False
                        if stable_actual:
                            count = (count + 1 if actual == previous else 1) if item is not None else 0
                            previous = actual
                        elif mode_only:
                            matches = item is not None and item.mode == request.target[0] and item.intensity > 0
                            count = (count + 1 if actual == previous else 1) if matches else 0
                            previous = actual
                        elif item is not None and self._matches(kind, request):
                            count += 1
                        else:
                            count = 0
                        if count >= 2:
                            if kind == "pumps":
                                self._remember_pump_target(request)
                            return True
                    await self._pause(kind, began, retry_after)
        except TimeoutError:
            return False
        finally:
            detail["confirmation_seconds"] = round(monotonic() - began, 3)

    async def _execute(self, kind, request):
        if kind == "config":
            return await self._execute_config(request)

        # A fresh pump read is mandatory: toggle is not an absolute set command.
        # A light read also establishes a baseline and safely avoids duplicates.
        unresolved = self._uncertain[kind].get(request.key)
        try:
            # Outstanding writes already require two matching reconciliation reads.
            preflight = request if kind == "pumps" and unresolved is None else None
            fresh = await self._read(kind, pump_preflight=preflight)
            if request.key not in fresh:
                return "preflight_failed", "missing device"
            if kind == "pumps" and not request.matches_pump(fresh[request.key]):
                return "preflight_failed", "pump type or capability changed"
        except Exception as err:
            if kind == "pumps" and self._pending[kind].get(request.key) is not request:
                return "superseded", None
            return "preflight_failed", self._error_label(err)
        if unresolved is not None:
            unresolved.poll_match = None
            # A new explicit request is not permission to blindly repeat an
            # ambiguous earlier write. Establish its expected state first.
            # Light writes are absolute, so an explicit new request may recover
            # after stable readback. Toggles must match the old target.
            if not await self._confirm(kind, unresolved, stable_actual=kind == "lights"):
                return "previous_unconfirmed", "previous write remains unresolved"
            self._uncertain[kind].pop(request.key, None)
            fresh = self.confirmed[kind]
        item = fresh[request.key]
        self.details[f"{kind}:{request.key}"]["actual"] = self._serializable(kind, self._state(kind, item))
        outcome = self._preflight_outcome(kind, request, item)
        if outcome is not None:
            return outcome
        if kind == "lights":
            return await self._execute_light(request)
        return await self._execute_pump(request)

    def _preflight_outcome(self, kind, request, item):
        """Return an outcome if the requested action can finish without a write."""
        if kind == "pumps" and not request.matches_pump(item):
            return "preflight_failed", "pump missing or capability changed"
        if self._matches(kind, request):
            if kind == "pumps":
                self._remember_pump_target(request)
            return "already_confirmed", None

        # If a newer same-device request arrived during the preflight, do not
        # send a stale command. The worker will process the latest queued target.
        if self._pending[kind].get(request.key) is not request:
            return "superseded", None
        return None

    async def _execute_pump(self, request):
        """Send a pump command and verify the resulting state."""
        if isinstance(request.target, str):
            return await self._execute_speed(request)
        return await self._toggle_pump(request)

    async def _toggle_pump(self, request):
        """Attempt one toggle. A rejected POST needs a new explicit request."""
        write_error = None
        began = monotonic()
        request.write_started_at = datetime.now(UTC)
        try:
            async with asyncio.timeout(WRITE_SECONDS):
                await self.spa.request("POST", f"pumps/{request.key}/toggle")
        except Exception as err:
            write_error = self._error_label(err)
            if getattr(err, "request_rejected", False):
                self._recheck_pumps.add(request.key)
                return "write_rejected", write_error
            # An ambiguous failure can mean the physical command arrived.
            # Never repeat a toggle automatically. Reconcile via reads only.
        finally:
            self.details[f"pumps:{request.key}"]["write_seconds"] = round(monotonic() - began, 3)
        if await self._confirm("pumps", request):
            return ("confirmed_after_write_error" if write_error else "confirmed"), write_error
        return self._unconfirmed_pump(request, write_error)

    def _unconfirmed_pump(self, step, write_error):
        self._uncertain["pumps"][step.key] = step
        problem = self.details[f"pumps:{step.key}"].get("unexpected_readback")
        if problem:
            return "unexpected_readback", write_error or problem
        return ("write_unconfirmed" if write_error else "confirmation_timeout"), write_error

    async def _read_config_status(self, key: str, detail: dict[str, Any]) -> ConfigValue | None:
        """Capture an alternate endpoint reading for a setting."""
        try:
            value = (await self._get_status_config()).get(key)
        except Exception as err:
            detail["status_endpoint_error"] = self._error_label(err)
            return None
        if value is not None:
            detail["status_endpoint_actual"] = value
        return value

    async def _read_config(self, key: str, detail: dict[str, Any]) -> ConfigReading | None:
        """Record a thermostat observation before accepting it as confirmed."""
        async with asyncio.timeout(READ_SECONDS):
            value = self._config_values(await self.spa.get_status_full()).get(key)
        source = "fullStatus"
        if value is None:
            value = await self._read_config_status(key, detail)
            source = "status"
        else:
            detail["full_status_actual"] = value
        self._guard_until["config"] = monotonic() + FULL_GUARD_SECONDS
        if value is not None:
            detail["actual"], detail["actual_source"] = value, source
            return value, source
        return None

    async def _confirm_config(
        self, request: Request, detail: dict[str, Any], *, stable_actual: bool = False
    ) -> bool:
        """Accept two consecutive readings of the same value from one endpoint."""
        began = monotonic()
        previous = None
        try:
            async with asyncio.timeout(CONFIRM_SECONDS if self.confirmation is None else self.confirmation):
                while True:
                    retry_after = None
                    try:
                        reading = await self._read_config(request.key, detail)
                    except Exception as err:
                        detail["readback_error"] = self._error_label(err)
                        retry_after = getattr(err, "retry_after", None)
                        if getattr(err, "authentication_failed", False):
                            return False
                        previous = None
                    else:
                        if reading is None:
                            detail["readback_error"] = detail.get("status_endpoint_error", "missing thermostat setting")
                            previous = None
                        elif not stable_actual and reading[0] != request.target:
                            previous = None
                        elif reading == previous:
                            self.confirmed["config"][request.key] = reading[0]
                            return True
                        else:
                            previous = reading
                    await self._pause("config", began, retry_after)
        except TimeoutError:
            return False
        finally:
            detail["confirmation_seconds"] = round(monotonic() - began, 3)

    async def _execute_config(self, request: Request) -> tuple[str, str | None]:
        """Reconcile an earlier write, then send and verify one absolute setting."""
        key = request.key
        detail = self.details[f"config:{key}"]
        confirmed = self.confirmed["config"]
        unresolved = self._uncertain["config"]
        self._config_recovery.pop(key, None)
        try:
            reading = await self._read_config(key, detail)
        except Exception as err:
            return "preflight_failed", self._error_label(err)
        if reading is None:
            return "preflight_failed", detail.get("status_endpoint_error", "missing thermostat setting")
        if key in unresolved:
            if not await self._confirm_config(request, detail, stable_actual=True):
                return "previous_unconfirmed", "previous write remains unresolved"
            unresolved.pop(key)
        else:
            confirmed[key] = reading[0]
        if confirmed[key] == request.target:
            return "already_confirmed", None
        if self._pending["config"].get(key) is not request:
            return "superseded", None

        began = monotonic()
        write_error = None
        try:
            async with asyncio.timeout(WRITE_SECONDS):
                await self.spa.request("PATCH", "config", {key: request.target})
        except Exception as err:
            write_error = self._error_label(err)
        detail["write_seconds"] = round(monotonic() - began, 3)
        if await self._confirm_config(request, detail):
            return ("confirmed_after_write_error" if write_error else "confirmed"), write_error
        # Capture the final alternate reading for diagnostics only.
        await self._read_config_status(key, detail)
        unresolved[key] = request
        return ("write_unconfirmed" if write_error else "confirmation_timeout"), write_error

    async def _compare_full_status(self, key, detail):
        """Diagnostic comparison only; do not merge a conflicting snapshot."""
        try:
            async with asyncio.timeout(READ_SECONDS):
                state = await self.spa.get_status_full()
                item = next((light for light in state.lights if light.zone == key), None)
            actual = self._state("lights", item) if item is not None else None
            detail["full_status_actual"] = self._serializable("lights", actual)
            return actual
        except Exception as err:
            detail["full_status_error"] = self._error_label(err)
            return None

    async def _light_step(self, parent, target, stage, *, mode_only=False, omit_intensity=False):
        """One absolute write followed by two matching readings, never a toggle."""
        kind = "lights"
        detail = self.details[f"{kind}:{parent.key}"]
        step = Request(parent.key, target, parent.ready,
                       light_method="mode_only" if mode_only else "combined")
        mode, intensity = target
        body = {"mode": mode.name} if omit_intensity else {"mode": mode.name, "intensity": intensity}
        detail["stage"] = stage
        self._notify()
        write_error = None
        began = monotonic()
        step.write_started_at = datetime.now(UTC)
        try:
            async with asyncio.timeout(WRITE_SECONDS):
                await self.spa.request("PATCH", f"lights/{parent.key}", body)
        except Exception as err:
            write_error = self._error_label(err)
        elapsed = round(monotonic() - began, 3)
        detail["write_seconds"] = round((detail.get("write_seconds") or 0) + elapsed, 3)
        ok = await self._confirm(kind, step, mode_only=mode_only)
        detail.setdefault("stages", []).append({
            "stage": stage, "payload": body,
            "actual": detail.get("actual"), "write_error": write_error,
            "write_seconds": elapsed, "confirmation_seconds": detail.get("confirmation_seconds"),
            "confirmed": ok,
        })
        if not ok:
            await self._compare_full_status(parent.key, detail)
        return ok, write_error, step

    async def _execute_light(self, request):
        """No forced OFF; use only commissioned payload and confirmation semantics."""
        kind = "lights"
        key = request.key
        mode, level = request.target
        current = self._state(kind, self.actual(kind, key))
        method = request.light_method
        if level > 0 and method == "staged" and (current[0] != mode or current[1] == 0):
            ok, error, step = await self._light_step(request, request.target, "activate_effect",
                                                     mode_only=True, omit_intensity=True)
            if not ok:
                self._uncertain[kind][key] = step
                return ("write_unconfirmed" if error else "confirmation_timeout"), error
            if self._pending[kind].get(key) is not request:
                return "superseded", None
            if self._matches(kind, request):
                return ("confirmed_after_write_error" if error else "confirmed"), error
        if self._pending[kind].get(key) is not request:
            return "superseded", None
        mode_confirmation = level > 0 and method in ("mode_only", "combined_mode")
        ok, error, step = await self._light_step(
            request, request.target, "activate_effect" if mode_confirmation else "direct",
            mode_only=mode_confirmation, omit_intensity=level > 0 and method == "mode_only",
        )
        if ok:
            return ("confirmed_after_write_error" if error else "confirmed"), error
        if (method == "legacy_fallback" and level > 0 and (current[0] != mode or current[1] == 0)
                and not error and self._pending[kind].get(key) is request):
            detail = self.details[f"{kind}:{key}"]
            actual = self._state(kind, self.actual(kind, key))
            if (not detail.get("readback_error") and actual[0] == mode and actual[1] > 0
                    and detail.get("full_status_actual") == self._serializable(kind, actual)
                    and await self._confirm(kind, step, mode_only=True)):
                observed = self._state(kind, self.actual(kind, key))
                if (not detail.get("readback_error")
                        and await self._compare_full_status(key, detail) == observed):
                    detail["mode_only_fallback"] = True
                    detail["brightness_not_confirmed"] = observed != request.target
                    return ("confirmed" if observed == request.target else "confirmed_mode_only"), None
        self._uncertain[kind][key] = step
        return ("write_unconfirmed" if error else "confirmation_timeout"), error

    async def _execute_speed(self, request):
        """Reach a requested speed with at most two individually verified toggles.

        The OFF -> LOW -> HIGH -> OFF sequence is provisional. Never continue
        if the observed intermediate state does not match the expected step.
        """
        kind = "pumps"
        for _ in range(2):
            if self._pending[kind].get(request.key) is not request:
                return "superseded", None
            pump = self.confirmed[kind].get(request.key)
            if not request.matches_pump(pump):
                return "preflight_failed", "pump type changed"
            if pump.state.name == request.target:
                return "confirmed", None
            expected = next_speed(pump.state.name)
            step = Request(
                request.key, expected, request.ready,
                pump_identity=request.pump_identity, pump_start=pump.state.name,
            )
            outcome, write_error = await self._toggle_pump(step)
            if expected == request.target or outcome not in ("confirmed", "confirmed_after_write_error"):
                return outcome, write_error
            if outcome == "confirmed_after_write_error":
                # Intermediate step reached but write result was ambiguous:
                # do not start another toggle automatically.
                return "write_unconfirmed", write_error
        return "confirmation_timeout", "speed cycle did not reach target"

    def _record_execution(self, kind, request, began, outcome, error):
        detail = deepcopy(self.details.get(f"{kind}:{request.key}", {}))
        self.history.append({
            "completed_at": datetime.now(UTC).isoformat(),
            "kind": kind, "device": str(request.key), "result": outcome,
            "error": error, "queue_seconds": round(began - request.submitted, 3),
            "execution_seconds": round(monotonic() - began, 3),
            **detail,
        })

    def _handle_failure(self, kind, request, outcome, error):
        # A newer absolute config request or light OFF can reconcile before writing.
        queued = self._queue[kind].get(request.key)
        preserve = queued is not None and (
            kind == "config" or (kind == "lights" and queued.target[1] == 0)
        )
        discarded = None if preserve else self._queue[kind].pop(request.key, None)
        if not preserve:
            self._pending[kind].pop(request.key, None)
        detail = self.details[f"{kind}:{request.key}"]
        detail["discarded_target"] = self._serializable(kind, discarded.target) if discarded else None
        _LOGGER.warning(
            "SmartTub %s command not confirmed: %s (%s); device=%s "
            "target=%s actual=%s write_seconds=%s confirmation_seconds=%s "
            "readback_error=%s discarded_target=%s stages=%s full_status=%s full_status_error=%s",
            kind, outcome, error or "no matching readback", request.key,
            detail["requested"], detail["actual"], detail["write_seconds"],
            detail["confirmation_seconds"], detail["readback_error"], detail["discarded_target"],
            detail.get("stages"), detail.get("full_status_actual"), detail.get("full_status_error"),
        )

    def _finish_request(self, kind, request, began, outcome, error):
        self._active[kind].pop(request.key, None)
        if outcome in FAILURES:
            self._handle_failure(kind, request, outcome, error)
        if outcome in UNCONFIRMED:
            self.last_unconfirmed_at = datetime.now(UTC)
        self._record_execution(kind, request, began, outcome, error)
        if (
            kind == "config" and request.key == CONFIG_TEMPERATURE
            and outcome in FAILURES and self._temperature_failure is not None
        ):
            try:
                self._temperature_failure(deepcopy(self.history[-1]))
            except Exception as err:
                _LOGGER.warning(
                    "SmartTub temperature failure notification could not be created: %s",
                    self._error_label(err),
                )
        if error:
            _LOGGER.debug(
                "SmartTub %s command result: %s (%s), device=%s",
                kind, outcome, error, request.key,
            )
        if self._pending[kind].get(request.key) is request:
            self._pending[kind].pop(request.key)
        if request.key not in self._pending[kind]:
            self.results[f"{kind}:{request.key}"] = outcome
        self._revision[kind] += 1
        self._notify()

    async def _refresh_after_config(self):
        try:
            await self._refresh()
        except Exception as err:
            _LOGGER.debug("SmartTub thermostat refresh failed: %s", self._error_label(err))

    async def _run(self, kind):
        try:
            while self._queue[kind]:
                request = min(self._queue[kind].values(), key=lambda item: item.ready)
                delay = request.ready - monotonic()
                if delay > 0:
                    self._wake[kind].clear()
                    try:
                        await asyncio.wait_for(self._wake[kind].wait(), timeout=delay)
                    except TimeoutError:
                        pass
                    continue
                self._queue[kind].pop(request.key)
                self._active[kind][request.key] = request
                began = monotonic()
                previous = self.confirmed[kind].get(request.key)
                self.details[f"{kind}:{request.key}"] = {
                    "requested": self._serializable(kind, request.target),
                    "light_method": request.light_method if kind == "lights" else None,
                    "previous_cached_state": self._serializable(kind, self._state(kind, previous)) if previous is not None else None,
                    "actual": None, "write_seconds": None, "confirmation_seconds": None,
                    "readback_error": None,
                }
                self._notify()
                try:
                    outcome, error = await self._execute(kind, request)
                except asyncio.CancelledError:
                    self._record_execution(kind, request, began, "cancelled", None)
                    raise
                self._finish_request(kind, request, began, outcome, error)
                if kind == "config" and self._refresh is not None and not self._queue[kind]:
                    self._spawn(self._refresh_after_config(), "smarttub_thermostat_refresh")
        finally:
            # Config-entry background tasks are cancelled on unload.
            self._queue[kind].clear()
            self._active[kind].clear()
            for key in self._pending[kind]:
                self.results[f"{kind}:{key}"] = "cancelled"
            self._pending[kind].clear()
            self._revision[kind] += 1
            self._notify()
