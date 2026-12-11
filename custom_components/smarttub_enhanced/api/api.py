import asyncio
import base64
import datetime
from email.utils import parsedate_to_datetime
from enum import Enum
from math import ceil
import json
import logging
from typing import List
from time import monotonic

from ..thermal_tracking import stamp
from ..telemetry import endpoint_label, error_label

import aiohttp
import dateutil.parser
from inflection import underscore

logger = logging.getLogger(__name__)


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
            raise APIError("SmartTub retry deferred", status=status, retry_after=ceil(remaining))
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
            async with self._session.post(
                self.AUTH_URL, json=body, headers=headers
            ) as response:
                status = response.status
                self._check_response("authentication", response)
                if status != 201:
                    raise APIError("Unexpected authentication response", status=status)
                try:
                    data = await response.json()
                    token_data = data["token"]
                    self._access_token = token_data["access_token"]
                    self._refresh_token = token_data.get("refresh_token")
                    self._id_token = token_data.get("id_token")
    
                    # Extract account_id from ID token
                    if self._id_token:
                        parts = self._id_token.split(".")
                        if len(parts) > 1:
                            payload_b64 = parts[1]
                            # Fix Base64 padding
                            padded = payload_b64 + "=" * (-len(payload_b64) % 4)
                            decoded_bytes = base64.b64decode(padded)
                            jwt_data = json.loads(decoded_bytes)
                            self.account_id = jwt_data.get("custom:account_id")
    
                    expires_in = token_data.get("expires_in", 86400)
                    self._token_expires_at = datetime.datetime.now() + datetime.timedelta(
                        seconds=expires_in
                    )
    
                    # Store credentials for re-authentication when token expires
                    self._username = username
                    self._password = password
    
                    logger.debug("SmartTub login successful")
    
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise APIError(
                        "Login successful but response format was unexpected"
                    ) from exc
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
            raise RuntimeError("not logged in")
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
                ret = await r.json() if await r.read() else None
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

        j = await self.request("GET", f"accounts/{self.account_id}")
        account = Account(self, **j)
        logger.debug("SmartTub account retrieved")

        return account


class Account:
    def __init__(self, api: SmartTub, **properties):
        self._api = api
        self.id = properties["id"]
        self.email = properties["email"]
        self.properties = properties

    async def get_spas(self):
        return await asyncio.gather(
            *[
                self.get_spa(spa["id"])
                for spa in (await self._api.request("GET", f"spas?ownerId={self.id}"))[
                    "content"
                ]
            ]
        )

    async def get_spa(self, spa_id: str):
        return Spa(self._api, self, **await self._api.request("GET", f"spas/{spa_id}"))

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
        return SpaState(self, **await self.request("GET", "status"))

    async def get_pumps(self) -> List["SpaPump"]:
        return [
            SpaPump(self, **pump_info)
            for pump_info in (await self.request("GET", "pumps"))["pumps"]
        ]

    async def get_lights(self) -> List["SpaLight"]:
        return [
            SpaLight(self, **light_info)
            for light_info in (await self.request("GET", "lights"))["lights"]
        ]

    async def get_errors(self) -> List["SpaError"]:
        return [
            SpaError(self, **error_info)
            for error_info in (await self.request("GET", "errors"))["content"]
        ]

    async def get_reminders(self) -> List["SpaReminder"]:
        # API returns both 'reminders' and 'filters', both seem to be identical
        return [
            SpaReminder(self, **reminder_info)
            for reminder_info in (await self.request("GET", "reminders"))["reminders"]
        ]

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
        self._prop("errorCode")
        self._prop(
            "fieldsLastUpdated",
            constructor=lambda d: {
                k: stamp(v) for k, v in d.items()
            } if isinstance(d, dict) else {},
        )
        self._prop("flowSwitch")
        self._prop("heatMode", constructor=lambda x: Spa.HeatMode[x])
        self._prop("heater")
        self._prop("highTemperatureLimit")
        self._prop("lastUpdated", constructor=stamp)
        self._prop("lights")  # seems to be None even when there are lights?
        self._prop("location")
        self._prop(
            "locks",
            constructor=lambda x: {
                k: SpaLock(self.spa, kind=k, state=v) for k, v in x.items()
            },
        )
        self._prop("online")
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
        if json_key in self.properties:
            if constructor is None:
                setattr(self, instance_variable_name, self.properties[json_key])
            else:
                # if value is None, skip constructor
                if self.properties[json_key] is None:
                    setattr(self, instance_variable_name, None)
                else:
                    setattr(
                        self,
                        instance_variable_name,
                        constructor(self.properties[json_key]),
                    )
        else:
            setattr(self, instance_variable_name, None)

    def __str__(self):
        return f"<{self.__class__.__name__}: {self.properties}>"


class SpaStateFull(SpaState):
    def __init__(self, spa: Spa, state: dict):
        super().__init__(spa, **state)
        self.lights = [
            SpaLight(spa, **light_props)
            for light_props in (self.properties.get("lights") or [])
        ]
        self.pumps = [
            SpaPump(spa, **pump_props)
            for pump_props in (self.properties.get("pumps") or [])
        ]
        self.sensors = [
            SpaSensor(spa, **sensor_props)
            for sensor_props in self.properties.get("sensors", [])
        ]


class SpaWaterState(SpaState):
    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.properties = properties.copy()

        self._prop("temperature")
        self._prop("temperatureLastUpdated", constructor=stamp)


class SpaPrimaryFiltrationCycle(SpaState):
    PrimaryFiltrationMode = Enum("PrimaryFiltrationMode", "NORMAL NANO_MODE ECO_MODE")

    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.properties = properties.copy()

        self._prop("cycle")
        self._prop("duration")
        self._prop("lastUpdated", constructor=dateutil.parser.isoparse)
        self._prop("mode", constructor=lambda x: self.PrimaryFiltrationMode[x])
        self._prop("startHour")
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

        self._prop("lastUpdated", constructor=dateutil.parser.isoparse)
        self._prop("mode", constructor=lambda x: self.SecondaryFiltrationMode[x])
        self._prop("status", constructor=lambda x: self.CycleStatus[x])

    async def set_mode(self, mode: SecondaryFiltrationMode):
        body = {"secondaryFiltrationConfig": mode.name}
        await self.spa.request("PATCH", "config", body)


class SpaPump:
    PumpState = Enum("PumpState", "OFF LOW HIGH")
    PumpType = Enum("PumpType", "BLOWER CIRCULATION JET")

    def __init__(self, spa: Spa, **properties):
        self.spa = spa
        self.id = properties["id"]
        self.speed = properties["speed"]
        self.state = self.PumpState[properties["state"]]
        self.type = self.PumpType[properties["type"]]
        self.properties = properties

    async def toggle(self):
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

        color = properties["color"]
        self.red = color["red"]
        self.green = color["green"]
        self.blue = color["blue"]
        self.white = color["white"]

        self.intensity = properties["intensity"]
        # Preserve the raw mode for diagnostics; never offer UNKNOWN as a command.
        self.raw_mode = properties.get("mode")
        self.mode = self.LightMode.__members__.get(self.raw_mode, self.LightMode.UNKNOWN)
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
        self.snoozed = properties["snoozed"]
        self.state = properties["state"]
        self.last_updated = None

        last_updated_str = properties.get("lastUpdated")
        if last_updated_str is not None:
            self.last_updated = dateutil.parser.isoparse(last_updated_str)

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
        self.created_at = dateutil.parser.isoparse(properties["createdAt"])
        self.updated_at = dateutil.parser.isoparse(properties["updatedAt"])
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
        self.type = properties["type"]
        self.subType = properties["subType"]

        self.magnet = properties["magnet"]
        self.pressure = properties["pressure"]
        self.motion = properties["motion"]
        self.fill_drain = properties["fill_drain"]

    def __str__(self):
        return f"<SpaSensor {self.name} ({self.type})"


class APIError(RuntimeError):
    """Expose only safe response metadata to coordinators and telemetry."""

    def __init__(self, message="SmartTub request failed", *, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class LoginFailed(APIError):
    authentication_failed = True
