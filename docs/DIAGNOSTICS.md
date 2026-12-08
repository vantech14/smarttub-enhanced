# Diagnostics and troubleshooting

[Back to README](../README.md)

## Native entities

API connectivity and last successful communication reflect the most recent operational fullStatus result, not continuous internet reachability or proof the physical spa is online. API response time and the vendor's own online flag are optional diagnostics.

Cellular signal strength and quality (percent), operator, country and signal update timestamp use the normal status response. Wi-Fi name and signal strength are provisioned but may remain unknown because the Wi-Fi response schema has not been validated. No inferred connection technology or active bearer is reported.

Optional module, network and tub-controller uptime sensors use the independent debugStatus endpoint. Uptime is displayed in hours with days/hours/minutes and raw-second attributes. Enable the relevant entities on the device page, then use **Configure → Advanced diagnostics** for optional automatic polling or enable the Refresh advanced diagnostics button for manual refresh.

## Download diagnostics

Go to Settings → Devices & services → SmartTub Enhanced → menu → Download diagnostics.

The diagnostic download includes account-session API request statistics: request counts, successful/failed/interrupted requests, success percentage, average and maximum duration, and known endpoint/outcome labels. The rolling minute buckets cover up to the preceding 24 hours in the current session. Interrupted operations are excluded from the success-rate denominator; HTTP success is not physical confirmation.

Each spa also includes operational communication information, recent command history (up to 100 executions), stage details, last results and commissioned lighting profiles. These statistics and command history reset on reload/restart.

Common sensitive keys are redacted, but unknown vendor fields can still contain identifying data. Review downloaded diagnostics and logs carefully before sharing. Never publish account IDs, spa IDs/serial numbers, credentials, tokens, network identifiers or personal information.

## Common issues

| Symptom | What to check |
| --- | --- |
| Mode rejected during commissioning | Observe actual output, answer No or Unsure if appropriate, or repeat. Do not treat HTTP acceptance or rejection alone as physical proof. |
| Command remains unresolved | Check physical equipment and official app; do not blindly retry a toggle. |
| Wi-Fi sensor unknown | Wi-Fi response remains provisional. Unknown is not proof that Wi-Fi is disconnected. |
| Temperature/rate unknown | Allow valid timestamped heating/cooling observations to accumulate. |
| Energy today unknown | The cloud may not provide current-day records. |
| Uptime unknown | Enable diagnostics and refresh, or enable automatic hardware polling. |
| Integration unavailable | Check SmartTub cloud access, HA logs and the last successful communication timestamp. |

Use the GitHub issue tracker with the model, firmware if known, HA/integration versions, expected/observed behaviour and redacted evidence. Do not deliberately trigger physical spa faults to test this integration.
