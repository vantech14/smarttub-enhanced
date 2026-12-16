# Pump discovery and staged speed control

[Back to README](../README.md) · [Command confirmation](COMMANDS.md)

SmartTub Enhanced uses the pump's reported type and speed capability, not a hardcoded list of pump numbers.

| API-reported type/capability | Entity |
| --- | --- |
| JET or BLOWER, ONE_SPEED | On/off switch |
| JET or BLOWER, TWO_SPEED | Off / Low / High select |
| CIRCULATION | Read-only running binary sensor |
| Unknown or missing type or speed capability | Read-only running binary sensor |

Discovery requires a unique pump ID and a recognised state (Off, Low or High). The integration skips ambiguous or unusable records and checks again on later polls. If a pump disappears or changes capability, its previous control becomes unavailable. A later valid report can restore the entity or expose it on the appropriate platform.

## Checks before a toggle

Both pump types use a toggle endpoint. Before sending a command, the integration reads the pump state. If it conflicts with the cached state or a repeated request would reverse the last confirmed target, it checks again.

For example, the startup poll may show Off while two subsequent pump readings show the pump running. This could reflect a manual start or stale cloud data. Before sending an Off toggle, the integration checks `fullStatus` once. This protection applies to the first request after startup and to repeated requests.

The snapshot must be newer than the conflicting poll or command confirmation and agree with the two pump readings on ID, type, speed capability and state. A separate pump update timestamp, when present, must also be newer. An offline report, missing status timestamp or conflicting response stops the command with `preflight_failed`. Check the panel and `last_readback_error` before trying again.

This check adds no routine polling. After a reload, the first accepted poll establishes a new baseline. Cloud readings alone cannot prove physical operation.

## Rejected commands

If SmartTub explicitly rejects a toggle, the command stops with `write_rejected`. The integration keeps the last observed speed, including any confirmed intermediate speed. It never retries automatically. Check the panel and allow any rate limit to expire. A new request requires two consistent pump readings before another toggle can be sent. A timeout or server failure still requires confirmation of the outstanding step.

## Single-speed pumps

A single-speed switch sends at most one toggle per command. After a write, two consecutive readings must match the target.

## Two-speed pumps

The speed cycle assumed by Enhanced is consistent with the physical controls documented in the [Jacuzzi swim spa owner's manual](https://fliphtml5.com/iiho/gund/2026_Jacuzzi_Swim_Spa_Collection_Owners_Manual_Eng/). The [J-235](https://www.jacuzzi.com/en-gb/J-235-FY26.html) and [J-245](https://www.jacuzzi.com/en-gb/J-245.html) product specifications also identify two-speed primary pumps. These references establish that the hardware exists, not that every SmartTub controller follows the same cloud API sequence.

The assumed cycle is:

**OFF → LOW → HIGH → OFF**

| Starting state | Selected target | Intended staged sequence |
| --- | --- | --- |
| Off | Low | Off → Low |
| Off | High | Off → Low → High |
| Low | Off | Low → High → Off |
| Low | High | Low → High |
| High | Low | High → Off → Low |
| High | Off | High → Off |

Each step sends one toggle and requires two consecutive readings of the expected speed. The starting speed can linger while the cloud catches up. If the API reports a third speed, omits the pump or changes its type or capability, the sequence stops immediately with `unexpected_readback`. Further requests must first confirm the outstanding step.

The integration sends at most two toggles for one target. A new target can supersede the earlier one. A timeout or ambiguous intermediate write stops the sequence. Check the physical controls and official app before trying again.

**The literal `TWO_SPEED` API capability and cloud toggle sequence still require physical validation on real two-speed hardware.** If the API returns an unrecognised speed capability, the pump remains read-only when its type and state can be parsed. Owners of two-speed SmartTub-connected spas are encouraged to [open a GitHub issue](https://github.com/vantech14/smarttub-enhanced/issues/new) with their spa model/year, reported pump capability and redacted diagnostics if control fails; successful test reports are also welcome. Intermediate states can run briefly, so it is not a direct speed-setting API. Do not use an unvalidated speed cycle in unattended automation. This is individual pump speed staging, not multi-pump staging or automatic heater/filtration control.

## Circulation pumps

The circulation pump is monitored rather than controlled as a user switch. It may operate for automatic filtration or heating. Use supported filtration settings for their intended purpose, not direct overrides of the circulation pump.

## Upgrade and safe operation

Single-speed switch unique IDs are retained. A previously exposed two-speed switch can become a select, and a circulation switch can become a binary sensor. Entity domains and IDs may therefore differ; review dashboards and automations. Old registry records may remain unavailable for rollback.

Inspect command attributes and diagnostic history when troubleshooting. Never run a pump dry, bypass manufacturer safety systems or induce a physical fault for testing.
