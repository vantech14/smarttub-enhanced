# Responsive commands, staging and confirmation

[Back to README](../README.md)

SmartTub Enhanced distinguishes a requested state from a confirmed cloud readback. A control can display the latest user target before the hardware has responded; this optimistic display is not proof of execution.

## Command lifecycle

1. Publish the requested state.
2. Debounce rapid changes per device; retain the latest queued target.
3. Serialize writes separately in the lighting, pump and thermostat configuration queues for each spa.
4. Establish a fresh preflight readback and avoid redundant writes.
5. Send the command, with targeted reads roughly every second during confirmation.
6. Require two matching observations. For staged commands, confirm each step before the next.
7. Publish the result and reconcile uncertain state without blindly repeating toggles.

The default debounce is 3 seconds (configurable 0–5 seconds). Confirmation is 30 seconds by default (configurable 15–60 seconds); multi-stage commands may need longer. Requests and reads also have bounded timeouts. Changes to command timing reload the integration and are blocked when commands, commissioning or unresolved writes are outstanding.

Regular full-status polling continues. Revision and guard checks reduce the risk that an older full-status response overwrites a newer targeted confirmation.

## Thermostat (V1.1.4 DEV)

Temperature and heat-mode changes use the same debounce and confirmation settings as pumps and lights. The climate entity displays the latest requested target immediately; this is not proof the spa accepted it. The queue sends one absolute configuration PATCH after a fresh preflight, then requires two matching `fullStatus` readings (the same endpoint as normal Home Assistant polling). If confirmation expires, `/status` is sampled for diagnostics only, and the displayed target returns to the latest confirmed reading. The ordinary coordinator is refreshed after completion or failure. Rapid temperature changes are coalesced before the write. No automatic repeat writes are made; a subsequent explicit target may reconcile a prior uncertain write using stable readback. Temperature targets remain within the existing 18.5–40 °C limits, with one decimal place; actual water temperature and heater state are never optimistic. Check the climate entity's `temperature_command` and `heat_mode_command` attributes or downloaded diagnostics for requested/confirmed values, errors and timings. A Home Assistant service call now queues the command rather than waiting for physical confirmation, so automations requiring confirmed execution must check the actual result.

### Temperature failure notifications

An unconfirmed temperature command creates a persistent notification in Home Assistant's Notifications panel, including commands started by automations. It reports the requested target, last target observed during the command, available alternative endpoint readback, and failure details. A mismatched cloud response is not proof that the spa rejected the request; check the physical spa and official app before retrying. There is one notification per spa and configuration entry; a later failure replaces it, and a successful command does not dismiss it. Dismiss the notification manually after reviewing it. Notifications are not mobile push alerts and may not survive a Home Assistant restart. Heat-mode, pump and lighting failures retain their existing diagnostic behaviour.

## Staged operation

- Single-speed pumps use a fresh read before a single toggle.
- Reported two-speed pumps use a provisional Off → Low → High → Off cycle, confirming each intermediate state. See [pump guide](PUMPS.md).
- Lights use the verified payload and confirmation strategy for the selected mode. Certain profiles activate an effect before applying brightness. Mode-only profiles do not claim exact brightness confirmation. See [lighting guide](LIGHTING.md).

## Dynamic icons and attributes

| Icon | Command status |
| --- | --- |
| mdi:timer-sand | Debouncing |
| mdi:tray-full | Queued |
| mdi:sync | Awaiting confirmation |
| mdi:alert-circle-outline | Failed or unresolved |
| Normal device icon | No active command indication |

A dashboard's explicit icon override can hide these indicators.

Useful attributes include `command_pending`, `command_status`, `requested_state`, `in_flight_state`, `confirmed_state`, `last_command_result`, `last_write_seconds`, `last_confirmation_seconds`, `previous_write_unresolved` and lighting-stage information.

A write may have reached the spa even if the HTTP result was lost. An ambiguous pump toggle is never retried blindly; readback must reconcile its expected state before a new write is considered. If a command cannot be confirmed, check the official app and physical equipment. Do not assume that a normal icon or a cleared pending flag proves success.

The last 100 executed commands are available in the diagnostic download, not every coalesced user gesture. These records reset on integration reload or restart. There is no global pending-command entity.
