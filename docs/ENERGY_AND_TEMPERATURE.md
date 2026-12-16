# Energy and temperature performance

[Back to README](../README.md)

Open **Settings → Devices & services → SmartTub Enhanced → Configure → Energy and temperature performance**. Enable energy monitoring and/or thermal learning independently. Both are opt-in.

## Energy sensors

| Sensor | Reporting period |
| --- | --- |
| Estimated energy yesterday | Previous UTC day |
| Estimated energy last 7 days | Last seven completed UTC days |
| Estimated energy last 14 days | Last fourteen completed UTC days |
| Estimated energy this month | Current UTC calendar month |
| Estimated energy last month | Previous UTC calendar month |
| Estimated energy this year | Current UTC calendar year |
| Cumulative estimated energy | Completed monitored days since activation |
| Energy last updated | Timestamp of last successful daily energy retrieval |

Daily summaries cover completed UTC days only. The current-day sensor is removed because current-day reporting has not been verified; existing dashboards and automations referencing it must be updated.

The energyUsage endpoint is separate from operational fullStatus. The daily query is scheduled hourly and monthly history approximately every six hours; startup, errors and gap recovery can produce additional requests. Energy requests reuse the authenticated session. No user-adjustable conversion factor or polling interval is offered.

Each hourly refresh can request one additional window of up to 31 days for gaps older than the rolling 14 days. The ledger saves where to search next, even when a window returns no readings. The search wraps back to earlier gaps after checking later dates. A missing day stays unknown until the API supplies it, and a repeated reading for the same date replaces the previous value.

The integration verifies the saved ledger on disk before publishing a changed cumulative total or advancing the history search. If verification fails, the energy refresh fails and the next refresh retries the pending save first. Pending records are held in memory. A restart before recovery resumes from the last saved ledger and may require fetching missing days again.

On startup, the integration creates a new ledger only when the file is absent. If the existing file is damaged, belongs to a different storage key or has an unsupported format, energy monitoring leaves it untouched and reports an error. Other spa controls remain available. Preserve the file and restore a known good backup before resuming energy monitoring.

The fixed conversion factor is 22, empirically matching daily and monthly app values on the development J-375. App estimates are based on 240 V and UTC periods. Other models/regions require validation. These are estimates, not utility meter readings. Missing days are not zero; a rolling total is unknown unless all necessary daily records are present.

## Home Assistant Energy Dashboard

Use only **Cumulative estimated energy** as the energy consumption source, for example as an individual device in the Energy Dashboard. Do not add the overlapping daily/weekly/monthly summaries as independent consumption sources.

The cumulative sensor uses kWh, device class energy and state class total to allow signed corrections rather than false meter resets. Its local persistent ledger replaces records by date and starts at the first full UTC day after activation. Previous period summaries may appear immediately but pre-activation consumption is not added to the cumulative ledger. A stored ledger using a different conversion factor is rejected, not silently rescaled.

Completed-day records arrive with delay; Energy Dashboard consumption is attributed when the sensor updates, not automatically backdated to the actual consumption hour/day. Historical statistics import, live power/current and equipment-specific energy breakdown are not implemented. Live Energy Dashboard integration still requires validation.

## Temperature and setpoint

The dedicated water temperature and setpoint sensors read `fullStatus`. The climate entity can also retrieve the setpoint from `/status` when `fullStatus` omits it. The optional temperature-update timestamp is a diagnostic entity.

The thermostat's configured target remains a target even when lowered to avoid heating. The reported heater action, not the climate entity's always-heat HVAC mode, determines thermal learning.

## Historical thermal learning

The integration learns from distinct water-temperature timestamps received through successful operational fullStatus responses. It retains the reference across heater transitions and unchanged readings, accepting changes of at least 0.5°C over intervals of 15 minutes to 48 hours. Status and water timestamps must be valid and no more than 48 hours old for learning; suspected stale responses, inconsistent timestamps, explicit offline reports, failed polls, long poll gaps and restarts break continuity. Missing legacy online or heater fields do not by themselves prevent observation.

Positive heating rates are net temperature rises with observed active-heating evidence. Positive cooling rates are net temperature falls without significant intervening observed heating. Passive warming is excluded from heating ETA learning; cooling with unknown heater state represents net cooling, not verified passive cooling. Mixed heating intervals can underestimate the true active heating rate. One credible interval provides a provisional rate, with the median of recent valid intervals used over a rolling 14-day history (bounded to the latest 1,024 observations). Existing stored rates remain compatible. No new API polling is needed.

Existing sensor attributes and downloadable diagnostics expose reference temperature/time, observation and rejection counts, last interval heater evidence and provisional-rate indicators.

| Sensor | Meaning |
| --- | --- |
| Water heating rate | Historically observed °C/hour gain |
| Water cooling rate | Historically observed °C/hour loss |
| Estimated time to setpoint | Minutes based on learned heating rate and remaining temperature rise |
| Estimated ready time | Expected timestamp while a positive estimate exists |

Rates start unknown and can remain unknown if water temperature does not change. Both historical rates remain available during the opposite heater state while enough valid history remains. Stored observations survive reloads and restarts, but measurement intervals do not bridge downtime. Existing HA recorder history is not imported.

Time to setpoint is estimated as remaining temperature rise divided by the learned heating rate. A positive countdown requires heater ON, a water reading no older than 90 minutes and spa status no older than one hour. If water already meets or exceeds the target and status is within an hour and the water reading within six hours, the duration is zero and no ready timestamp is supplied. Older cached values do not establish a live ETA. If the heater is OFF below target, the estimate is unknown.

Heating conditions, outdoor temperature, cover position, water use and power availability can change the actual time. The calculation is an estimate, not a scheduler or guarantee. It does not modify the setpoint or operate the heater.
