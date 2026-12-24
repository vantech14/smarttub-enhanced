"""Serialize edits and require cloud readback before reusing a schedule."""

from time import monotonic

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import ATTR_STATUS, DOMAIN

PRIMARY = "primary_filtration"
SECONDARY = "secondary_filtration"


def settings(status, group):
    """Only allow full, recognized configurations."""
    cycle = getattr(status, group, None)
    if cycle is None or cycle.mode is None or getattr(status, "online", None) is False:
        return None
    if group == SECONDARY:
        return {"mode": cycle.mode}
    if None in (cycle.cycle, cycle.duration, cycle.start_hour):
        return None
    return dict(cycle=cycle.cycle, duration=cycle.duration, start_hour=cycle.start_hour, mode=cycle.mode)


class FiltrationWriter:
    """One per spa, shared by service actions and selectors."""

    def __init__(self):
        self.busy = False
        self.pending = {}

    async def apply(self, coordinator, group, *, interactive=False, **changes):
        if self.busy:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="filtration_pending")
        self.busy = True
        try:
            if interactive:
                await coordinator.async_manual_refresh()
            status = coordinator.data[ATTR_STATUS]
            current = settings(status, group)
            if not coordinator.last_update_success or not current:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="incomplete_filtration"
                )
            if group in self.pending:
                expected, until = self.pending[group]
                if current != expected and monotonic() < until:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN, translation_key="filtration_pending"
                    )
                del self.pending[group]
            target = {**current, **changes}
            if interactive and target == current:
                return
            cycle = getattr(status, group)
            # Even a timeout can mean the controller received the command.
            self.pending[group] = (target, monotonic() + 60)
            if group == PRIMARY:
                await cycle.set(**target)
            else:
                await cycle.set_mode(target["mode"])
            if interactive:
                await coordinator.async_confirm_filtration()
            else:
                await coordinator.async_request_refresh()
            if settings(coordinator.data[ATTR_STATUS], group) == target and coordinator.last_update_success:
                del self.pending[group]
            elif interactive:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="filtration_pending"
                )
        finally:
            self.busy = False
