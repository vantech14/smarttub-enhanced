# Responsive commands, staging and confirmation

[Back to README](../README.md)

SmartTub Enhanced distinguishes a requested state from a confirmed cloud readback. A control can display the latest user target before the hardware has responded; this optimistic display is not proof of execution.

## Heating presets

Choose **Auto**, **Night** or **Day** on the thermostat. Night corresponds to SmartTub’s `ECONOMY` mode. Smart is an app-managed schedule that asks for times and temperatures. The integration does not configure it.

For Home Assistant scheduling, turn off any competing Smart schedule and select **Auto** as the thermostat preset. The HVAC mode stays `heat`. Use `climate.set_temperature` to change the target on a schedule or in response to demand, such as a solar surplus. The spa controls the heater.

This example raises the target at 16:00 and lowers it at 22:00. Replace the entity ID in both places and adjust the times and temperatures for your spa. The example uses Celsius. It skips a change if you have switched away from Auto.

```yaml
alias: Spa heating schedule
triggers:
  - trigger: time
    at: "16:00:00"
    id: warm
  - trigger: time
    at: "22:00:00"
    id: setback
conditions:
  - condition: state
    entity_id: climate.spa_thermostat
    attribute: preset_mode
    state: "auto"
actions:
  - action: climate.set_temperature
    target:
      entity_id: climate.spa_thermostat
    data:
      temperature: "{{ 38 if trigger.id == 'warm' else 35 }}"
```

**Upgrading** — Update dashboard controls, `climate.set_preset_mode` calls and preset conditions from `none` to `auto` and from `eco` to `night`. Keep `day` as it is. Review uses of `ready` individually because there is no direct equivalent.

## Command lifecycle

1. Publish the requested state.
2. Debounce rapid changes per device; retain the latest queued target.
3. Serialize writes separately in the lighting, pump and thermostat configuration queues for each spa.
4. Establish a fresh preflight readback and avoid redundant writes.
5. Send the command once and start readback immediately. Wait one second between reads for the first five seconds, two seconds until 15 seconds, then five seconds.
6. Stop as soon as two consecutive observations match. For staged commands, confirm each step before the next.
7. Publish the result and reconcile uncertain state without blindly repeating toggles.

The default debounce is 3 seconds (configurable 0–5 seconds). Confirmation is 30 seconds by default (configurable 15–60 seconds); multi-stage commands may need longer. Each write has a 15-second timeout. Individual reads have a five-second timeout within the confirmation window. Changes to command timing reload the integration and are blocked when commands, commissioning or unresolved writes are outstanding.

Confirmation runs independently of the one-minute operational poll. Revision and guard checks reduce the risk that an older full-status response overwrites a newer targeted confirmation.

If a pump or lighting command times out, two consecutive fresh status polls reporting the expected step can clear `previous_write_unresolved` and unblock settings. The readings must agree, refer to the same equipment and carry a status timestamp at or after the write. Missing, offline, stale or conflicting reports break the sequence. The original failure stays in command history.

Recovery sends no commands. For example, if a two-speed pump reaches Low late during a request for High, recovery stops at Low. Check the actual state before making another selection.

## Thermostat

Temperature and heat-mode changes use the same debounce and confirmation settings as pumps and lights. The climate entity displays the requested setting as soon as Home Assistant queues it. It sends one absolute configuration PATCH after reading the current setting, then waits for two consecutive matching readings from the same endpoint. The integration prefers `fullStatus` and uses `/status` when `fullStatus` omits the setting.

If confirmation expires, the displayed setting returns to its last confirmed value. The integration takes an additional `/status` reading for diagnostics and requests a coordinator refresh in the background. Two consecutive regular polls without suspected stale data that report the same value from the same endpoint can resolve an uncertain thermostat setting and reopen integration settings. The command history keeps the original timeout result. A newer explicit absolute request also reconciles the earlier write before sending its own. Each command attempt sends at most one write.

Temperature targets are rounded to one decimal place within the 18.5–40 °C range. The water temperature and heater action come from the operational coordinator. Automations that depend on a confirmed command can check the climate entity's `temperature_command` and `heat_mode_command` attributes. Downloaded diagnostics include the readback values, errors, and timings.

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
