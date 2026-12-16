"""Entity actions for SmartTub Enhanced."""

from aiohttp import ClientError
import probatio

from homeassistant.components.binary_sensor import DOMAIN as BINARY_SENSOR_DOMAIN
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.const import ENTITY_MATCH_ALL
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceNotSupported
from homeassistant.helpers import config_validation as cv, service, target
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import DATA_DOMAIN_PLATFORM_ENTITIES
from homeassistant.helpers.typing import VolDictType

from . import api as smarttub
from .binary_sensor import SmartTubReminder
from .const import DOMAIN, SmartTubService, SmartTubServiceArgument
from .sensor import SmartTubPrimaryFiltrationCycle, SmartTubSecondaryFiltrationCycle


def _integer(value):
    """Filtration requires an integer. Booleans are also instances of int."""
    if type(value) is not int:
        raise probatio.Invalid("Expected a whole number")
    return value


def _days(value):
    """Keep whole-valued reminder templates compatible without truncation."""
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            raise probatio.Invalid("Expected a whole number of days") from None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return _integer(value)


RESET_REMINDER_SCHEMA: VolDictType = {
    probatio.Required(SmartTubServiceArgument.DAYS): probatio.All(
        _days, probatio.Range(min=30, max=365)
    )
}
SNOOZE_REMINDER_SCHEMA: VolDictType = {
    probatio.Required(SmartTubServiceArgument.DAYS): probatio.All(
        _days, probatio.Range(min=10, max=120)
    )
}
SET_PRIMARY_FILTRATION_SCHEMA = probatio.All(
    probatio.AtLeastOne(
        SmartTubServiceArgument.DURATION, SmartTubServiceArgument.START_HOUR
    ),
    cv.make_entity_service_schema(
        {
            probatio.Optional(SmartTubServiceArgument.DURATION): probatio.All(
                _integer, probatio.Range(min=1, max=24)
            ),
            probatio.Optional(SmartTubServiceArgument.START_HOUR): probatio.All(
                _integer, probatio.Range(min=0, max=23)
            ),
        },
    ),
)
SET_SECONDARY_FILTRATION_SCHEMA: VolDictType = {
    probatio.Required(SmartTubServiceArgument.MODE): probatio.In(
        {
            mode.name.lower()
            for mode in smarttub.SpaSecondaryFiltrationCycle.SecondaryFiltrationMode
        }
    ),
}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Validate all requested entities before dispatching any writes."""

    def register(action, platform, entity_type, method, schema):
        async def handle(call: ServiceCall) -> None:
            def candidates() -> dict[str, Entity]:
                # Resolve on every call, including after an entry reload.
                platform_entities = hass.data.get(DATA_DOMAIN_PLATFORM_ENTITIES, {}).get(
                    (platform, DOMAIN), {}
                )
                compatible = {
                    key: entity for key, entity in platform_entities.items()
                    if isinstance(entity, entity_type)
                }
                # HA normally drops missing/unavailable targets. A mixed explicit
                # request must fail as a whole before any compatible spa is changed.
                # Device/area/all targets implicitly include unrelated sensors.
                selection = target.TargetSelection(call.data)
                if selection.entity_ids and ENTITY_MATCH_ALL not in selection.entity_ids:
                    selected = target.async_extract_referenced_entity_ids(hass, selection)
                    for key in selected.referenced:
                        if key not in compatible or not compatible[key].available:
                            raise ServiceNotSupported(DOMAIN, action, key)
                return compatible

            try:
                await service.batched_entity_service_call(hass, candidates, apply, call)
            except (TimeoutError, ClientError, smarttub.APIError) as err:
                status = getattr(err, "status", None)
                if isinstance(err, TimeoutError):
                    key = "action_timeout"
                elif isinstance(err, smarttub.LoginFailed) or status in (401, 403):
                    key = "action_auth_failed"
                elif status == 429:
                    key = "action_rate_limited"
                elif isinstance(err, ClientError):
                    key = "action_connection_error"
                else:
                    key = "action_failed"
                # A transport error may include request URLs or private identifiers.
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key=key) from None

        async def apply(entities: list[Entity], call: ServiceCall) -> None:
            for entity in entities:
                if isinstance(entity, (SmartTubPrimaryFiltrationCycle, SmartTubSecondaryFiltrationCycle)):
                    entity.validate_filtration_config()
            await service.async_handle_entity_calls(
                method,
                [(entity, dict(call.data)) for entity in entities],
                context=call.context,
            )

        hass.services.async_register(
            DOMAIN, action, handle,
            cv.make_entity_service_schema(schema) if isinstance(schema, dict) else schema,
        )

    register(
        SmartTubService.SNOOZE_REMINDER, BINARY_SENSOR_DOMAIN, SmartTubReminder,
        "async_snooze", SNOOZE_REMINDER_SCHEMA,
    )
    register(
        SmartTubService.RESET_REMINDER, BINARY_SENSOR_DOMAIN, SmartTubReminder,
        "async_reset", RESET_REMINDER_SCHEMA,
    )
    register(
        SmartTubService.SET_PRIMARY_FILTRATION, SENSOR_DOMAIN, SmartTubPrimaryFiltrationCycle,
        "async_set_primary_filtration", SET_PRIMARY_FILTRATION_SCHEMA,
    )
    register(
        SmartTubService.SET_SECONDARY_FILTRATION, SENSOR_DOMAIN, SmartTubSecondaryFiltrationCycle,
        "async_set_secondary_filtration", SET_SECONDARY_FILTRATION_SCHEMA,
    )
