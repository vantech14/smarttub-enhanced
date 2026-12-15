# Cloud polling and local processing

[Back to README](../README.md)

## Background requests per spa

| Request | Fixed normal interval | Nominal requests per day |
| --- | --- | ---: |
| Operational `fullStatus` | 60 seconds | 1,440 |
| Maintenance reminders | 6 hours | 4 |
| Optional hardware `debugStatus` | 60 minutes | 24 |
| Optional daily energy history | 60 minutes | 24 |
| Optional monthly energy history | Approximately 6 hours | 4 |

One operational response supplies temperature, setpoint, heater, filtration, pumps, lights and network data. Freshness and thermal learning use these responses locally. Pump and light endpoints are read during commands or commissioning. A missing thermostat setting can require a separate status read. Fault details are cached for five minutes while the same fault persists.

## Nominal comparison

| Integration | Day | 30 days | 365 days |
| --- | ---: | ---: | ---: |
| Home Assistant SmartTub (Core 2026.12.0) | 2,880 | 86,400 | 1,051,200 |
| Enhanced 1.1.5 | 3,008 | 90,240 | 1,097,920 |
| Enhanced 1.2.0 | 1,496 | 44,880 | 546,040 |

The official integration reads status and reminders every minute. Enhanced 1.1.5 read status twice a minute and hardware every 15 minutes by default when enabled. The new schedule cuts routine requests by **48.1%** and **50.3%** respectively, saving 551,880 requests per year compared with 1.1.5.

These figures assume one healthy idle spa with complete status and history, all optional monitoring enabled and active listeners. They exclude startup, authentication, manual refreshes, faults, commands and commissioning. Scheduling, response times, retries and history gaps affect actual totals. Request counts do not measure server processing costs.

## Failures and recovery

Sign-in has a 15-second timeout. Sign-in and account lookup together have 30 seconds, followed by up to 30 seconds for spa discovery across all pages. Incomplete authentication responses allow setup to retry. Filtration and reminder writes time out after 15 seconds. If a write times out, check the actual setting before retrying. The integration never repeats the write automatically.

Home Assistant schedules each spa and resource independently. After consecutive operational failures the next intervals are 60, 120, 240 and then 300 seconds. Success restores the normal minute interval. A brief failure can retain previous readings only if the next scheduled poll fits within three minutes of the last success. Check **API connectivity** before relying on cached readings. One spa can recover while others continue normally.

**Refresh spa status** can request an earlier read. Concurrent button presses share an in-flight request. Server retry instructions take precedence for the affected spa and resource, including during commands. A 429 without a usable retry delay pauses requests to that resource for a minute. Authentication rejection follows Home Assistant's reauthentication flow on operational reads.

Reminder or hardware failures leave operational controls available. If a first read fails, affected entities appear when that endpoint recovers. The [diagnostic buttons](DIAGNOSTICS.md) can retry each resource separately.

[Commands](COMMANDS.md) · [Energy and thermal learning](ENERGY_AND_TEMPERATURE.md)
