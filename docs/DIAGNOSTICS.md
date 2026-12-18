# Diagnostics and troubleshooting

[Back to README](../README.md)

## Refresh buttons

Each button reads just the selected spa. Enable any hidden entities on its device page.

- **Refresh spa status** updates operational readings and controls, including freshness.
- **Refresh maintenance reminders** reads the reminders. Reset and snooze actions also refresh only reminders.
- **Refresh advanced diagnostics** updates hardware uptime even when automatic monitoring is off. **Configure → Advanced diagnostics** enables fixed hourly polling. The previous interval setting is removed on upgrade. The enable setting is preserved.

## Cloud communication and spa freshness

API connectivity and last successful communication reflect the most recent operational fullStatus result, not continuous internet reachability or proof the physical spa is online. API response time and the vendor's own online flag are optional diagnostics.

**Last spa status update** shows the spa status timestamp (`lastUpdated`). **Spa status age** is its age in seconds, calculated locally when entities update. **Water temperature last updated** can be much older, especially during idle periods. None of these timestamps, per-field changes (`fieldsLastUpdated`), network updates (`signal.updateAt`) or the vendor's `online` flag is a verified periodic heartbeat.

**Stale response** is a diagnostic problem sensor. It reports the following states.

- **On** means suspected cached data. The status timestamp is at least 60 minutes old and repeated, with supporting evidence from a timestamp moving backwards, an explicit offline report or an unconfirmed write within the past hour. Repeated reads of that suspect timestamp keep the warning active.
- **Off** means a recent, consistent status timestamp. Only a sufficiently fresh report clears the warning.
- **Unknown** covers outages, missing or invalid timestamps, conflicting recent field data and old reports that could reflect normal inactivity. Evidence starts again on reload.

The one-hour threshold is provisional. A quiet spa may go hours without a change. Neither a warning nor a successful API reply establishes physical connectivity. For notifications, trigger on a change to **On** and treat **Unknown** separately from recovery. Check the spa before retrying a command. The warning itself never sends a command or takes controls offline.

Cellular signal strength and quality (percent), operator, country and signal update timestamp use the normal status response. Wi-Fi network name displays the last reported SSID from `fullStatus.lastWifi.ssid`, with `last_connection_timestamp` as an attribute when supplied. This is historical association data, not confirmation of the current Wi-Fi connection. Wi-Fi signal strength provisionally reads `fullStatus.lastWifi.strength` as a percentage, accepting only finite numeric values from 0 to 100. The field and units are not verified on live hardware. Missing, invalid or out-of-range measurements remain unknown; cellular strength is never used as a substitute. No inferred connection technology or active bearer is reported.

Optional module, network and tub-controller uptime sensors use the independent debugStatus endpoint. Uptime is displayed in hours with days/hours/minutes and raw-second attributes.

## Download diagnostics

Go to Settings → Devices & services → SmartTub Enhanced → menu → Download diagnostics.

The diagnostic download includes account-session API request statistics: request counts, successful/failed/interrupted requests, success percentage, average and maximum duration, and known endpoint/outcome labels. The rolling minute buckets cover up to the preceding 24 hours in the current session. Interrupted operations are excluded from the success-rate denominator; HTTP success is not physical confirmation.

Each spa includes operational failures, effective polling interval, freshness evidence and up to 20 classification transitions, last successful maintenance and hardware reads, active confirmation delays, recent command history (up to 100 executions), stage details, last results and commissioned lighting profiles. These statistics and command history reset on reload/restart.

Downloads omit account configuration and include only selected status fields. Review downloaded diagnostics and logs carefully before sharing. Never publish account IDs, spa IDs/serial numbers, credentials, tokens, network identifiers or personal information.

## Common issues

| Symptom | What to check |
| --- | --- |
| Mode rejected during commissioning | Observe actual output, answer No or Unsure if appropriate, or repeat. Do not treat HTTP acceptance or rejection alone as physical proof. |
| Pump reports `write_rejected` | Check the current speed and allow any rate limit to expire. A new request checks the pump again before sending a toggle. |
| Reminder or filtration action failed | Follow the Home Assistant message for sign-in or rate limits. After a timeout, connection loss or server error, check the setting in the app before repeating the action. |
| Command remains unresolved | Check physical equipment and official app; do not blindly retry a toggle. |
| Wi-Fi sensor unknown | The API may not return a last reported SSID or a valid Wi-Fi percentage measurement. Unknown is not proof that Wi-Fi is disconnected. |
| Temperature/rate unknown | Allow valid timestamped heating/cooling observations to accumulate. |
| Energy refresh failed | Check the Home Assistant log and available storage. Pending saves retry on the next refresh. Preserve damaged history and restore a known good backup. |
| No spas found during setup | Check the spa is linked to the account in the SmartTub app. Home Assistant retries discovery automatically. |
| Uptime unknown | Enable diagnostics and refresh, or enable automatic hardware polling. |
| Integration unavailable | Check SmartTub cloud access, HA logs and the last successful communication timestamp. |

Use the GitHub issue tracker with the model, firmware if known, HA/integration versions, expected/observed behaviour and redacted evidence. Do not deliberately trigger physical spa faults to test this integration.
