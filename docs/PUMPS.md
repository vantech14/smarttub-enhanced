# Pump discovery and staged speed control

[Back to README](../README.md) · [Command confirmation](COMMANDS.md)

SmartTub Enhanced uses the pump's reported type and speed capability, not a hardcoded list of pump numbers.

| API-reported type/capability | Entity |
| --- | --- |
| JET or BLOWER, ONE_SPEED | On/off switch |
| JET or BLOWER, TWO_SPEED | Off / Low / High select |
| CIRCULATION | Read-only running binary sensor |
| Other recognised types or unknown speed capability | Read-only running binary sensor |

There is one entity per discovered pump. The original API parser may reject completely unrecognised raw types or states; this is not universal support for arbitrary hardware.

## Single-speed pumps

The vendor endpoint toggles a pump rather than setting an absolute state. The integration performs a fresh targeted read first, compares the current and requested state, and only sends a toggle when necessary. It requires matching readback before confirming the command. An accepted response or timeout is not proof of physical operation.

## Two-speed pumps

The provisional speed cycle is:

**OFF → LOW → HIGH → OFF**

| Starting state | Selected target | Intended staged sequence |
| --- | --- | --- |
| Off | Low | Off → Low |
| Off | High | Off → Low → High |
| Low | Off | Low → High → Off |
| Low | High | Low → High |
| High | Low | High → Off → Low |
| High | Off | High → Off |

Each step sends one toggle and confirms its expected intermediate state before proceeding. At most two toggles are issued for one target. A new requested target can supersede the earlier one. The worker stops on an unconfirmed step, hardware capability change or ambiguous intermediate write outcome rather than automatically toggling again.

**This sequence still requires physical validation on real two-speed hardware.** Intermediate states can run briefly, so it is not a direct speed-setting API. Do not use an unvalidated speed cycle in unattended automation. This is individual pump speed staging, not multi-pump staging or automatic heater/filtration control.

## Circulation pumps

The circulation pump is monitored rather than controlled as a user switch. It may operate for automatic filtration or heating. Use supported filtration settings for their intended purpose, not direct overrides of the circulation pump.

## Upgrade and safe operation

Single-speed switch unique IDs are retained. A previously exposed two-speed switch can become a select, and a circulation switch can become a binary sensor. Entity domains and IDs may therefore differ; review dashboards and automations. Old registry records may remain unavailable for rollback.

Inspect command attributes and diagnostic history when troubleshooting. Never run a pump dry, bypass manufacturer safety systems or induce a physical fault for testing.
