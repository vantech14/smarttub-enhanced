import asyncio
import base64
import datetime
from email.utils import parsedate_to_datetime
from enum import Enum
from math import ceil
import json
import logging
import re
from typing import List
from time import monotonic

from ..const import POLLING_TIMEOUT, WRITE_SECONDS
from ..pump_model import pump_kind
from ..thermal_tracking import stamp, valid_temperature
from ..telemetry import endpoint_label, error_label

import aiohttp
import dateutil.parser
from inflection import underscore

logger = logging.getLogger(__name__)


def _valid_resource_id(value):
    """Only unambiguous IDs safe for a single resource path segment."""
    return (type(value) is int and value >= 0) or (
        isinstance(value, str)
        and value not in (".", "..")
        and re.fullmatch(r"[A-Za-z0-9_.:-]+", value) is not None
    )


def _equipment(spa, rows, key, factory):
    """Parse optional devices independently, rejecting every copy of duplicate IDs."""
    if not isinstance(rows, list):
        return []
    unique = {}
    for row in rows:
        if not isinstance(row, dict) or not _valid_resource_id(identity := row.get(key)):
            continue
        # The same endpoint can report an ID as 1 or "1". Preserve IDs like
        # "01" since rewriting them would also change the target URL.
        if isinstance(identity, str) and re.fullmatch(r"0|[1-9][0-9]*", identity):
            try:
                identity = int(identity)
            except ValueError:
                continue
            row = {**row, key: identity}
        unique[identity] = row if identity not in unique else None

    devices = []
    for row in unique.values():
        if row is None:
            continue
        try:
            devices.append(factory(spa, **row))
        except (KeyError, TypeError, ValueError, OverflowError):
            # Do not expose an unusable control or log raw device data.
            logger.debug("Skipping malformed %s", factory.__name__)
    return devices


def retry_delay(value, now):
    """Parse Retry-After as delta seconds or an HTTP date."""
    if not value:
        return None
    try:
        if value.strip().isdigit():
            seconds = int(value)
        else:
            seconds = ceil((parsedate_to_datetime(value) - now).total_seconds())
        # Ignore invalid durations that cannot fit a coordinator interval.
        datetime.timedelta(seconds=seconds + 1)
        return max(0, seconds)
    except (ValueError, TypeError, OverflowError):
        return None


class SmartTub:
    """Interface to the SmartTub API."""

    AUTH_URL = "https://api.smarttub.io/idp/signin"
    API_BASE = "https://api.smarttub.io"

    def __init__(self, session: aiohttp.ClientSession = None, telemetry=None):
        self._session = session or aiohttp.ClientSession()
        self.telemetry = telemetry
        self._login_lock = asyncio.Lock()
        self._retry_until = {}
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._id_token: str | None = None
        self._token_expires_at: datetime.datetime | None = None
        self.account_id: str | None = None
        # Store credentials for re-authentication (no refresh endpoint available)
        self._username: str | None = None
        self._password: str | None = None

    def _check_retry(self, resource):
        until, status = self._retry_until.get(resource, (0, None))
        remaining = until - monotonic()
        if remaining > 0:
            raise APIError(
                "SmartTub retry deferred", status=status, retry_after=ceil(remaining), unsent=True
            )
        self._retry_until.pop(resource, None)

    def _check_response(self, resource, response):
        status = response.status
        if status < 400:
            return
        if status in (401, 403) or (resource == "authentication" and status == 400):
            raise LoginFailed("Authentication rejected", status=status)
        delay = retry_delay(response.headers.get("Retry-After"), datetime.datetime.now(datetime.UTC))
        if status == 429 and delay is None:
            delay = 60
        if delay:
            until = max(monotonic() + delay, self._retry_until.get(resource, (0, None))[0])
            self._retry_until[resource] = (until, status)
        raise APIError("SmartTub request failed", status=status, retry_after=delay)

    def _accept_token(self, data):
        """Validate the whole sign-in response before replacing session state."""
        token = data.get("token") if isinstance(data, dict) else None
        if not isinstance(token, dict):
            raise APIError("Missing SmartTub token")
        access = token.get("access_token")
        identity = token.get("id_token")
        lifetime = token.get("expires_in", 86400)
        if (
            not isinstance(access, str) or not re.fullmatch(r"[!-~]+", access)
            or not isinstance(identity, str)
            or type(lifetime) not in (int, float) or lifetime <= 0
        ):
            raise APIError("Invalid SmartTub token")
        try:
            # The ID token supplies the account path. The server authenticates
            # the subsequent request using the separate bearer token.
            header, payload, signature = identity.split(".")
            if not header or not signature:
                raise ValueError
            padded = payload + "=" * (-len(payload) % 4)
            claims = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
            expires_at = datetime.datetime.now() + datetime.timedelta(seconds=lifetime)
        except (ValueError, OverflowError):
            raise APIError("Invalid SmartTub token data") from None
        account_id = claims.get("custom:account_id") if isinstance(claims, dict) else None
        if not _valid_resource_id(account_id) or (
            self.account_id is not None and str(account_id) != self.account_id
        ):
            raise APIError("Missing or mismatched SmartTub account")
        self.account_id = str(account_id)
        self._access_token = access
        self._id_token = identity
        self._refresh_token = token.get("refresh_token")
        self._token_expires_at = expires_at

    async def login(self, username: str, password: str) -> None:
        """Authenticate to SmartTub.

        This method must be called before any useful work can be done.

        username -- the email address for the SmartTub account
        password -- the password for the SmartTub account
        """
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        body = {"username": username, "password": password}

        self._check_retry("authentication")
        began = monotonic()
        status = None
        outcome = "interrupted"
        try:
            async with asyncio.timeout(WRITE_SECONDS), self._session.post(
                self.AUTH_URL, json=body, headers=headers
            ) as response:
                status = response.status
                self._check_response("authentication", response)
                if status != 201:
                    raise APIError("Unexpected authentication response", status=status)
                try:
                    data = await response.json()
                except ValueError:
                    raise APIError("Invalid SmartTub sign-in response") from None
                self._accept_token(data)
                self._username = username
                self._password = password
            outcome = "success"
        except Exception as err:
            outcome = error_label(err)
            raise
        finally:
            if self.telemetry is not None:
                self.telemetry.record("POST authentication", began, outcome, status)

    @property
    def _headers(self):
        return {"Authorization": f"Bearer {self._access_token}"}

    async def _require_login(self):
        """Ensure we have a valid access token, re-authenticating if needed."""
        if not self._access_token:
            raise APIError("Missing SmartTub session", unsent=True)
        if self._token_expires_at and datetime.datetime.now() > self._token_expires_at:
            async with self._login_lock:
                if datetime.datetime.now() <= self._token_expires_at:
                    return
                if self._username and self._password:
                    await self.login(self._username, self._password)
                else:
                    raise LoginFailed("Token expired")

    async def request(self, method, path, body=None):
        """Generic method for making an authenticated request to the API

        This is used by resource objects associated with this API object
        """

        # Include waiting for reauthentication and reading the response body.
        # Shorter deadlines in the command manager and polling still take priority.
        async with asyncio.timeout(POLLING_TIMEOUT if method == "GET" else WRITE_SECONDS):
            return await self._request(method, path, body)

    async def _request(self, method, path, body):
        # Share a cooldown across reads and writes to the same resource,
        # including commands, commissioning and optional coordinators.
        resource = tuple(path.split("?", 1)[0].split("/")[:3])
        self._check_retry(resource)
        await self._require_login()

        began = monotonic()
        status = None
        outcome = "interrupted"
        try:
            r = await self._session.request(
                method, f"{self.API_BASE}/{path}", headers=self._headers, json=body
            )
            status = r.status
            async with r:
                self._check_response(resource, r)
                try:
                    ret = await r.json() if await r.read() else None
                except ValueError:
                    raise APIError("Invalid SmartTub response") from None
            outcome = "success"
            logger.debug("%s %s successful", method, endpoint_label(method, path))
            return ret
        except Exception as err:
            outcome = error_label(err)
            raise
        finally:
            if self.telemetry is not None:
                self.telemetry.record(endpoint_label(method, path), began, outcome, status)

    async def get_account(self) -> "Account":
        """Retrieve the SmartTub account of the authenticated user"""

        if not _valid_resource_id(self.account_id):
            raise APIError("Missing SmartTub account")
        data = await self.request("GET", f"accounts/{self.account_id}")
        if (
            not isinstance(data, dict)
            or not _valid_resource_id(data.get("id"))
            or str(data["id"]) != self.account_id
            or not isinstance(data.get("email"), str) or not data["email"].strip()
        ):
            raise APIError("Incomplete or mismatched SmartTub account")
        account = Account(self, **data)
        logger.debug("SmartTub account retrieved")

        return account


class Account:
    def __init__(self, api: SmartTub, **properties):
        self._api = api
        self.id = properties["id"]
        self.email = properties["email"]
        self.properties = properties

    async def get_spas(self):
        """Require a consistent inventory before creating devices or importing history."""
        path = f"spas?ownerId={self.id}"
        ids = {}
        page = 0
        total = None
        pages = None
        while True:
            result = await self._api.request("GET", path if not page else f"{path}&page={page}")
            if not isinstance(result, dict) or not isinstance(result.get("content"), list):
                raise APIError("Invalid spa inventory")
            rows = result["content"]
            if (
                result.get("number", page) != page
                or result.get("numberOfElements", len(rows)) != len(rows)
                or (page and not rows)
            ):
                raise APIError("Incomplete spa inventory")
            # Subsequent pages must agree with the inventory we started reading.
            if page == 0:
                pages = result.get("totalPages", 1)
                if type(pages) is not int or pages < 0 or (rows and not pages):
                    raise APIError("Invalid spa page count")
            elif result.get("totalPages", pages) != pages:
                raise APIError("Inconsistent spa page count")
            if "totalElements" in result:
                count = result["totalElements"]
                if type(count) is not int or count < 0 or (total is not None and total != count):
                    raise APIError("Inconsistent spa inventory")
                total = count
            for row in rows:
                spa_id = row.get("id") if isinstance(row, dict) else None
                if not _valid_resource_id(spa_id) or str(spa_id) in ids:
                    raise APIError("Invalid or duplicated spa identifier")
                ids[str(spa_id)] = spa_id
            if page + 1 >= pages:
                if result.get("last") is False or (total is not None and len(ids) != total):
                    raise APIError("Incomplete spa inventory")
                break
            if not rows or result.get("last") is True or (total is not None and len(ids) >= total):
                raise APIError("Inconsistent spa pagination")
            page += 1
        return await asyncio.gather(*(self.get_spa(key) for key in ids.values()))

    async def get_spa(self, spa_id: str):
        data = await self._api.request("GET", f"spas/{spa_id}")
        if (
            not isinstance(data, dict)
            or not _valid_resource_id(data.get("id"))
            or str(data["id"]) != str(spa_id)
        ):
            raise APIError("Incomplete or mismatched spa details")
        # Display metadata is optional on older controllers. Never invent an ID.
        for key, fallback in (("brand", "SmartTub"), ("model", "Spa")):
            if not isinstance(data.get(key), str) or not data[key].strip():
                data = {**data, key: fallback}
        return Spa(self._api, self, **data)

    def __str__(self):
        return f"<Account {self.email}>"


class Spa:
    HeatMode = Enum("HeatMode", "ECONOMY DAY AUTO READY REST")
    TemperatureFormat = Enum("TemperatureFormat", "FAHRENHEIT CELSIUS")
    EnergyUsageInterval = Enum("EnergyUsageInterval", "DAY MONTH")

    def __init__(self, api: SmartTub, account: Account, **properties):
        self._api = api
        self.account = account
        self.id = properties["id"]
        self.brand = properties["brand"]
        self.model = properties["model"]
        self.properties = properties

        self.name = f"{self.brand} {self.model}"

    async def request(self, method, resource: str, body=None):
        return await self._api.request(method, f"spas/{self.id}/{resource}", body)

    async def _wait_for_state_change(
        self, check_func, timeout=10, get_status_method=None
    ):
        """Wait for a state change to be reflected in the API.

        Args:
            check_func: A function that takes a SpaState and returns True if the desired state is reached
            timeout: Maximum time to wait in seconds
            get_status_method: A method to call to get the current state if needed

        Returns:
            The final SpaState after the change is complete

        Raises:
            RuntimeError if the state change is not reflected within the timeout period
        """
        start_time = datetime.datetime.now().timestamp()
        # Use the provided method if available, otherwise use default get_status
        status_method = get_status_method if get_status_method else self.get_status
        while True:
            state = await status_method()
            if check_func(state):
                return state

            if datetime.datetime.now().timestamp() - start_time > timeout:
                raise RuntimeError("State change not reflected within timeout period")

            await asyncio.sleep(0.5)

    async def get_status(self) -> "SpaState":
        """Query the status of the spa."""
        status = await self.request("GET", "status")
        if not isinstance(status, dict):
            raise APIError("Invalid spa status response")
        return SpaState(self, **status)

    async def _get_list(self, resource, field):
        """Distinguish a missing endpoint payload from an empty collection."""
        payload = await self.request("GET", resource)
        if not isinstance(payload, dict) or not isinstance(payload.get(field), list):
            raise APIError(f"Invalid {resource} response")
        return payload[field]

    async def get_pumps(self) -> List["SpaPump"]:
        return _equipment(self, await self._get_list("pumps", "pumps"), "id", SpaPump)

    async def get_lights(self, *, strict: bool = False) -> List["SpaLight"]:
        rows = await self._get_list("lights", "lights")
        lights = _equipment(self, rows, "zone", SpaLight)
        if strict and len(lights) != len(rows):
            raise APIError("Incomplete or ambiguous light inventory")
        return lights

    async def get_errors(self) -> List["SpaError"]:
        rows = await self._get_list("errors", "content")
        errors = []
        for row in rows:
            try:
                errors.append(SpaError(self, **row))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        if rows and not errors:
            raise APIError("Malformed fault details")
        return errors

    async def get_reminders(self) -> List["SpaReminder"]:
        # API returns both 'reminders' and 'filters', both seem to be identical
        rows = await self._get_list("reminders", "reminders")
        return _equipment(self, rows, "id", SpaReminder)

    async def get_status_full(self) -> "SpaStateFull":
        """Retrieves the state of lights and pumps in addition to what get_status does."""
        full_status = await self.request("GET", "fullStatus")
        try:
            return SpaStateFull(self, full_status)
        except Exception:
            logger.error("Failed to parse SmartTub fullStatus response")
            raise

    async def get_debug_status(self) -> dict:
        return (await self.request("GET", "debugStatus"))["debugStatus"]

    async def get_energy_usage(
        self,
        interval: EnergyUsageInterval,
        start_date: datetime.date,
        end_date: datetime.date,
    ) -> list:
        body = {
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
            "interval": interval.name,
        }
        return (await self.request("POST", "energyUsage", body))["buckets"]

    async def set_heat_mode(self, mode: HeatMode):
        body = {"heatMode": mode.name}
        await self.request("PATCH", "config", body)
        await self._wait_for_state_change(lambda state: state.heat_mode == mode)

    async def set_temperature(self, temp_c: float):
        body = {
            # responds with 500 if given more than 1 decimal point
            "setTemperature": round(temp_c, 1)
        }
        await self.request("PATCH", "config", body)
        await self._wait_for_state_change(
            lambda state: state.set_temperature == round(temp_c, 1)
        )

    async def toggle_clearray(self):
        await self.request("POST", "clearray/toggle")
        # No need to wait for state change as this is a toggle operation

    async def set_temperature_format(self, temperature_format: TemperatureFormat):
        body = {"displayTemperatureFormat": temperature_format.name}
        await self.request("POST", "config", body)
        await self._wait_for_state_change(
            lambda state: state.display_temperature_format == temperature_format.name
        )

    async def set_date_time(
        self, date: datetime.date = None, time: datetime.time = None
    ):
        """Set the spa date, time, or both"""

        if date is None and time is None:
            raise ValueError("at least one of date or time must be specified")
        config = {}
        if date is not None:
            config["date"] = date.isoformat()
        if time is not None:
            config["time"] = time.isoformat("minutes")
        body = {"dateTimeConfig": config}
        await self.request("POST", "config", body)
        # No need to wait for state change as this is a one-time operation

    def __str__(self):
        return f"<Spa {self.id}>"


class SpaState:
    CycleStatus = Enum("CycleStatus", "INACTIVE ACTIVE")

    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.properties = properties.copy()
        self._prop("ambientTemperature")
        self._prop("blowoutCycle", constructor=lambda x: self.CycleStatus[x])
        self._prop("cleanupCycle", constructor=lambda x: self.CycleStatus[x])
        self._prop("current")
        self._prop("date", constructor=dateutil.parser.isoparse)
        self._prop("demoMode")
        self._prop("dipSwitches")
        self._prop("displayTemperatureFormat")
        self._prop("error")
        self._prop("errorCode", constructor=lambda v: v if type(v) is int and v >= 0 else None)
        self._prop(
            "fieldsLastUpdated",
            constructor=lambda d: {
                k: stamp(v) for k, v in d.items()
            } if isinstance(d, dict) else {},
        )
        self._prop("flowSwitch")
        self._prop("heatMode", constructor=lambda x: Spa.HeatMode[x])
        self._prop("heater", constructor=lambda v: v if isinstance(v, str) else None)
        self._prop("highTemperatureLimit")
        self._prop("lastUpdated", constructor=stamp)
        self._prop("lights")  # seems to be None even when there are lights?
        self._prop("location")
        self._prop(
            "locks",
            constructor=lambda x: {
                k: SpaLock(self.spa, kind=k, state=v) for k, v in x.items()
            } if isinstance(x, dict) else {},
        )
        self._prop("online", constructor=lambda v: v if type(v) is bool else None)
        self._prop("ozone")
        self._prop(
            "primaryFiltration",
            constructor=lambda p: SpaPrimaryFiltrationCycle(self.spa, **p),
        )
        self._prop(
            "secondaryFiltration",
            constructor=lambda p: SpaSecondaryFiltrationCycle(self.spa, **p),
        )
        self._prop("setTemperature")
        self._prop("state")
        self._prop("time", constructor=datetime.time.fromisoformat)
        self._prop("timeFormat")
        self._prop("timeSet")  # ?
        self._prop("timezone")  # ?
        self._prop("uv")
        self._prop("uvOnDemand")
        self._prop("versions")
        self._prop("water", constructor=lambda p: SpaWaterState(self.spa, **p))
        self._prop("watercare")

    def _prop(
        self,
        json_key,
        instance_variable_name=None,
        constructor=None,
    ):
        """Set an instance variable corresponding to the specified JSON property

        Arguments:
            json_key -- a key in the self.properties map
            instance_variable_name -- the name of the variable to set
            constructor -- a callable which accepts the raw value as an argument, and returns an appropriate internal representation (e.g. enum)
        """

        if instance_variable_name is None:
            instance_variable_name = underscore(json_key)
        value = self.properties.get(json_key)
        if value is not None and constructor is not None:
            try:
                value = constructor(value)
            except (KeyError, TypeError, ValueError, OverflowError):
                # Unknown enum values or malformed optional fields invalidate
                # only the affected measurement, never the entire spa.
                value = None
        setattr(self, instance_variable_name, value)

    def __str__(self):
        return f"<{self.__class__.__name__}: {self.properties}>"


class SpaStateFull(SpaState):
    def __init__(self, spa: Spa, state: dict):
        if not isinstance(state, dict):
            raise APIError("Invalid fullStatus response")
        super().__init__(spa, **state)
        rows = state.get("lights")
        self.lights = _equipment(spa, rows, "zone", SpaLight)
        self.lights_complete = isinstance(rows, list) and len(self.lights) == len(rows)
        self.pumps = _equipment(spa, state.get("pumps"), "id", SpaPump)
        self.sensors = _equipment(spa, state.get("sensors"), "address", SpaSensor)


class SpaWaterState(SpaState):
    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.properties = properties.copy()

        self._prop("temperature", constructor=valid_temperature)
        self._prop("temperatureLastUpdated", constructor=stamp)


class SpaPrimaryFiltrationCycle(SpaState):
    PrimaryFiltrationMode = Enum("PrimaryFiltrationMode", "NORMAL NANO_MODE ECO_MODE")

    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.properties = properties.copy()

        self._prop("cycle", constructor=lambda v: v if _valid_resource_id(v) else None)
        self._prop("duration", constructor=lambda v: v if type(v) is int and 1 <= v <= 24 else None)
        self._prop("lastUpdated", constructor=stamp)
        self._prop("mode", constructor=lambda x: self.PrimaryFiltrationMode[x])
        self._prop("startHour", constructor=lambda v: v if type(v) is int and 0 <= v <= 23 else None)
        self._prop("status", constructor=lambda x: self.CycleStatus[x])

    async def set(self, cycle=None, duration=None, mode=None, start_hour=None):
        body = {
            "primaryFiltrationConfig": {
                "cycle": cycle if cycle is not None else self.cycle,
                "duration": duration if duration is not None else self.duration,
                "mode": mode.name if mode is not None else self.mode.name,
                "startHour": start_hour if start_hour is not None else self.start_hour,
            }
        }
        await self.spa.request("PATCH", "config", body)


class SpaSecondaryFiltrationCycle(SpaState):
    SecondaryFiltrationMode = Enum(
        "SecondaryFiltrationMode", "AWAY FREQUENT INFREQUENT"
    )

    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.properties = properties.copy()

        self._prop("lastUpdated", constructor=stamp)
        self._prop("mode", constructor=lambda x: self.SecondaryFiltrationMode[x])
        self._prop("status", constructor=lambda x: self.CycleStatus[x])

    async def set_mode(self, mode: SecondaryFiltrationMode):
        body = {"secondaryFiltrationConfig": mode.name}
        await self.spa.request("PATCH", "config", body)


class SpaPump:
    PumpState = Enum("PumpState", "OFF LOW HIGH")
    PumpType = Enum("PumpType", "BLOWER CIRCULATION JET UNKNOWN")

    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.id = properties["id"]
        speed = properties.get("speed")
        self.speed = speed if isinstance(speed, str) else None
        self.state = self.PumpState[properties["state"]]
        kind = properties.get("type")
        self.type = self.PumpType.__members__.get(
            kind if isinstance(kind, str) else None, self.PumpType.UNKNOWN
        )
        self.properties = properties

    async def toggle(self):
        if pump_kind(self) == "binary_sensor":
            raise ValueError("Pump is read-only")
        # For toggle, we need to wait for the state to change from its current state
        current_state = self.state
        await self.spa.request("POST", f"pumps/{self.id}/toggle")
        await self.spa._wait_for_state_change(
            lambda state: any(
                pump.state != current_state
                for pump in state.pumps
                if pump.id == self.id
            ),
            get_status_method=self.spa.get_status_full,
        )

    def __str__(self):
        return f"<SpaPump {self.id}: {self.type.name}={self.state.name}>"


class SpaLight:
    LightMode = Enum(
        "LightMode",
        "PURPLE ORANGE RED YELLOW GREEN AQUA BLUE WHITE AMBER HIGH_SPEED_COLOR_WHEEL HIGH_SPEED_WHEEL LOW_SPEED_WHEEL FULL_DYNAMIC_RGB AUTO_TIMER_EXTERIOR PARTY COLOR_WHEEL OFF ON UNKNOWN",
    )

    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.zone = properties["zone"]

        color = properties.get("color")
        if not isinstance(color, dict):
            color = {}
        self.red = color.get("red")
        self.green = color.get("green")
        self.blue = color.get("blue")
        self.white = color.get("white")

        self.intensity = properties["intensity"]
        if type(self.intensity) not in (int, float) or not 0 <= self.intensity <= 100:
            raise ValueError("Invalid light intensity")
        # Treat equivalent JSON numbers equally without rounding fractional readings.
        if isinstance(self.intensity, float) and self.intensity.is_integer():
            self.intensity = int(self.intensity)
        # Preserve the raw mode for diagnostics; never offer UNKNOWN as a command.
        self.raw_mode = properties.get("mode")
        self.mode = self.LightMode.__members__.get(
            self.raw_mode if isinstance(self.raw_mode, str) else None, self.LightMode.UNKNOWN
        )
        self.properties = properties

    async def set_mode(self, mode: LightMode, intensity: int):
        assert (intensity == 0) == (mode == self.LightMode.OFF)

        body = {
            "intensity": intensity,
            "mode": mode.name,
        }
        await self.spa.request("PATCH", f"lights/{self.zone}", body)
        await self.spa._wait_for_state_change(
            lambda state: any(
                light.mode == mode and light.intensity == intensity
                for light in state.lights
                if light.zone == self.zone
            ),
            get_status_method=self.spa.get_status_full,
        )

    async def turn_off(self):
        await self.set_mode(self.LightMode.OFF, 0)

    def __str__(self):
        return f"<SpaLight {self.zone}: {self.mode.name} (R {self.red}/G {self.green}/B {self.blue}/W {self.white}) @ {self.intensity}>"


class SpaReminder:
    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.id = properties["id"]
        self.name = properties["name"]
        self.remaining_days = properties["remainingDuration"]
        if not isinstance(self.name, str) or not self.name.strip() or type(self.remaining_days) is not int:
            raise ValueError("Invalid reminder data")
        self.snoozed = properties.get("snoozed")
        self.state = properties.get("state")
        self.last_updated = stamp(properties.get("lastUpdated"))

        self.start_date = stamp(properties.get("startDate"))
        self.duration_days = properties.get("durationDays")
        self.has_schedule = any(properties.get(k) is not None for k in ("startDate", "durationDays"))

    def deadline(self, now):
        """Use only a complete, already started schedule with a zero cloud count."""
        if (
            self.remaining_days != 0 or self.state != "INACTIVE"
            or self.snoozed is not False or self.start_date is None
            or self.start_date > now or type(self.duration_days) is not int
            or not 1 <= self.duration_days <= 365
        ):
            return None
        try:
            return self.start_date + datetime.timedelta(days=self.duration_days)
        except OverflowError:
            return None

    def days_at(self, now):
        if (deadline := self.deadline(now)) is not None:
            return max(0, ceil((deadline - now).total_seconds() / 86400))
        return self.remaining_days

    async def snooze(self, days: int):
        body = {"remainingDuration": days}
        await self.spa.request("PATCH", f"reminders/{self.id}", body)

    async def reset(self, days: int):
        body = {"remainingDuration": days, "reset": True}
        await self.spa.request("PATCH", f"reminders/{self.id}", body)

    def __str__(self):
        return f"<SpaReminder {self.id}: {self.state}/{self.remaining_days}/{self.snoozed}>"


class SpaError:
    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.code = properties["code"]
        self.title = properties["title"]
        self.description = properties["description"]
        self.created_at = stamp(properties["createdAt"])
        self.updated_at = stamp(properties["updatedAt"])
        if type(self.code) is not int or self.created_at is None or self.updated_at is None:
            raise ValueError("Invalid fault details")
        self.active = properties["active"]
        self.error_type = properties["errorType"]

    def __str__(self):
        return f"<SpaError {self.title}>"


class SpaLock:
    CODE = "0772"

    def __init__(self, spa: Spa, kind: str, state: str):
        self.spa = spa
        self.kind = kind
        self.state = state

    async def lock(self):
        if self.state != "LOCKED":
            await self.spa.request(
                "POST",
                "lock",
                {
                    "type": self.kind.upper(),
                    "code": self.CODE,
                },
            )

    async def unlock(self):
        if self.state != "UNLOCKED":
            await self.spa.request(
                "POST",
                "unlock",
                {
                    "type": self.kind.upper(),
                    "code": self.CODE,
                },
            )

    def __str__(self):
        return f"<SpaLock {self.kind}: {self.state}>"


class SpaSensor:
    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.address = properties["address"]
        self.name = properties["name"]
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Invalid sensor name")
        self.type = properties.get("type")
        self.subType = properties.get("subType")

        magnet = properties.get("magnet")
        self.magnet = magnet if type(magnet) is bool else None
        self.pressure = properties.get("pressure")
        self.motion = properties.get("motion")
        self.fill_drain = properties.get("fill_drain")

    def __str__(self):
        return f"<SpaSensor {self.name} ({self.type})"


class APIError(RuntimeError):
    """Expose only safe response metadata to coordinators and telemetry."""

    authentication_failed = False

    def __init__(self, message="SmartTub request failed", *, status=None, retry_after=None, unsent=False):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        # Only explicit refusals or a locally prevented request are conclusive.
        # Timeouts, server failures and unreadable success responses may follow a write.
        self.request_rejected = (
            unsent or self.authentication_failed or status in (400, 401, 403, 404, 405, 410, 422, 429)
        )


class LoginFailed(APIError):
    authentication_failed = True
