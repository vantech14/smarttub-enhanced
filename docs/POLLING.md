# Cloud polling and local processing

[Back to README](../README.md)

| Request | Nominal interval | Routine requests/day/spa |
| --- | --- | ---: |
| fullStatus | 30 seconds | 2,880 |
| Maintenance reminders | 6 hours | 4 |
| Optional debugStatus uptime | 15 minutes when enabled (5/15/30/60 configurable) | 96 at default enabled interval |
| Optional daily energy history | 60 minutes | 24 |
| Optional monthly energy history | Approximately 6 hours | 4 |

With all optional monitoring enabled at the stated intervals, the nominal total is about 3,008 requests/day/spa. Scheduling, startup, faults, manual refreshes, command confirmation, errors and gap recovery change the actual count. Disabled/no-listener coordinators may not poll periodically.

Operational status contains temperature, setpoint, heater, pumps, lights and cellular/Wi-Fi metadata together. Exposing more sensors from that response does not introduce another API call. Historical thermal calculations run locally from successful operational snapshots.

Independent coordinators isolate reminder, hardware and energy updates from the routine operational coordinator. Optional hardware and energy failures do not prevent normal control from loading. Initial operational and reminder discovery are required for setup. Brief operational failures can retain last-known data under the stale-poll policy.

The shared aiohttp HTTP session and bearer token are reused across endpoints. Reauthentication occurs at startup/reload or when the token expires, not every 30 seconds. TCP/TLS connection reuse depends on server and client connection pooling; this is cloud polling, not a permanent live push connection.

Fault metadata is fetched on active error-code changes, cached for five minutes and retried on transient failure. Current status remains authoritative for fault presence. Targeted pump/light reads occur during command confirmation and commissioning, independent of routine cadence.

[Commands](COMMANDS.md) · [Energy and thermal learning](ENERGY_AND_TEMPERATURE.md)
