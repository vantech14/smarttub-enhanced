"""Entity actions for SmartTub Enhanced."""

import probatio

from homeassistant.components.binary_sensor import DOMAIN as BINARY_SENSOR_DOMAIN
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.const import ENTITY_MATCH_ALL
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceNotSupported
from homeassistant.helpers import config_validation as cv, service, target
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import DATA_DOMAIN_PLATFORM_ENTITIES
from homeassistant.helpers.typing import VolDictType

from . import api as smarttub
from .binary_sensor import SmartTubReminder
from .const import DOMAIN, SmartTubService, SmartTubServiceArgument
from .sensor import SmartTubPrimaryFiltrationCycle, SmartTubSecondaryFiltrationCycle

RESET_REMINDER_SCHEMA: VolDictType = {
    probatio.Required(SmartTubServiceArgument.DAYS): probatio.All(
        probatio.Coerce(int), probatio.Range(min=30, max=365)
    )
}
SNOOZE_REMINDER_SCHEMA: VolDictType = {
    probatio.Required(SmartTubServiceArgument.DAYS): probatio.All(
        probatio.Coerce(int), probatio.Range(min=10, max=120)
    )
}
SET_PRIMARY_FILTRATION_SCHEMA = probatio.All(
    probatio.AtLeastOne(
        SmartTubServiceArgument.DURATION, SmartTubServiceArgument.START_HOUR
    ),
    cv.make_entity_service_schema(
        {
            probatio.Optional(SmartTubServiceArgument.DURATION): probatio.All(
                int, probatio.Range(min=1, max=24)
            ),
            probatio.Optional(SmartTubServiceArgument.START_HOUR): probatio.All(
                int, probatio.Range(min=0, max=23)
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

            await service.batched_entity_service_call(hass, candidates, apply, call)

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
