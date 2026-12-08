# Responsive commands, staging and confirmation

[Back to README](../README.md)

SmartTub Enhanced distinguishes a requested state from a confirmed cloud readback. A control can display the latest user target before the hardware has responded; this optimistic display is not proof of execution.

## Command lifecycle

1. Publish the requested state.
2. Debounce rapid changes per device; retain the latest queued target.
3. Serialize writes separately in the lighting and pump queues for each spa.
4. Establish a fresh preflight readback and avoid redundant writes.
5. Send the command, with targeted reads roughly every second during confirmation.
6. Require two matching observations. For staged commands, confirm each step before the next.
7. Publish the result and reconcile uncertain state without blindly repeating toggles.

The default debounce is 3 seconds (configurable 0–5 seconds). Confirmation is 30 seconds by default (configurable 15–60 seconds); multi-stage commands may need longer. Requests and reads also have bounded timeouts. Changes to command timing reload the integration and are blocked when commands, commissioning or unresolved writes are outstanding.

Regular full-status polling continues. Revision and guard checks reduce the risk that an older full-status response overwrites a newer targeted confirmation.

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
