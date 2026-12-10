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

The fixed conversion factor is 22, empirically matching daily and monthly app values on the development J-375. App estimates are based on 240 V and UTC periods. Other models/regions require validation. These are estimates, not utility meter readings. Missing days are not zero; a rolling total is unknown unless all necessary daily records are present.

## Home Assistant Energy Dashboard

Use only **Cumulative estimated energy** as the energy consumption source, for example as an individual device in the Energy Dashboard. Do not add the overlapping daily/weekly/monthly summaries as independent consumption sources.

The cumulative sensor uses kWh, device class energy and state class total to allow signed corrections rather than false meter resets. Its local persistent ledger replaces records by date and starts at the first full UTC day after activation. Previous period summaries may appear immediately but pre-activation consumption is not added to the cumulative ledger. A stored ledger using a different conversion factor is rejected, not silently rescaled.

Completed-day records arrive with delay; Energy Dashboard consumption is attributed when the sensor updates, not automatically backdated to the actual consumption hour/day. Historical statistics import, live power/current and equipment-specific energy breakdown are not implemented. Live Energy Dashboard integration still requires validation.

## Temperature and setpoint

Water temperature and temperature setpoint are available as dedicated measurement sensors from the same status data used by the climate entity. The optional temperature-update timestamp is a diagnostic entity.

The thermostat's configured target remains a target even when lowered to avoid heating. The reported heater action, not the climate entity's always-heat HVAC mode, determines thermal learning.

## Historical thermal learning

The integration samples distinct water-temperature timestamps during observed heater ON and OFF segments. Successful operational fullStatus responses supply observations; legacy online fields may be absent. Explicit offline reports, missing/stale spa status or water timestamps, invalid heater states and failed polls break learning continuity. The status and water age limits and maximum sample interval are six hours; a successful cloud response alone does not establish physical spa connectivity. Positive heating ETA still requires a water reading within 90 minutes. Existing rate sensors expose learning status and rejection counters; downloadable diagnostics include the same information.

Positive heating rates are learned from rising temperature while the heater is ON. Positive cooling rates represent falling temperature while OFF. Each accepted interval spans at least 15 minutes; at least two intervals and 30 minutes of valid combined evidence are required before a rate appears. The median of the recent valid intervals is used over a rolling 14-day history (bounded to the latest 1,024 observations). No new API polling is needed.

| Sensor | Meaning |
| --- | --- |
| Water heating rate | Historically observed °C/hour gain |
| Water cooling rate | Historically observed °C/hour loss |
| Estimated time to setpoint | Minutes based on learned heating rate and remaining temperature rise |
| Estimated ready time | Expected timestamp while a positive estimate exists |

Rates start unknown and can remain unknown if water temperature does not change. Both historical rates remain available during the opposite heater state while enough valid history remains. Stored observations survive reloads and restarts, but measurement intervals do not bridge downtime. Existing HA recorder history is not imported.

Time to setpoint is estimated as remaining temperature rise divided by the learned heating rate. A positive countdown requires fresh observations and heater ON. If the current temperature already meets or exceeds the target, the duration is zero and no ready timestamp is supplied. If the heater is OFF below target, the estimate is unknown.

Heating conditions, outdoor temperature, cover position, water use and power availability can change the actual time. The calculation is an estimate, not a scheduler or guarantee. It does not modify the setpoint or operate the heater.
