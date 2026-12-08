# SmartTub Enhanced

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/vantech14)

**More control, better feedback and greater insight into your SmartTub-connected spa, directly from Home Assistant.**

SmartTub Enhanced is an independent custom integration that extends the existing Home Assistant SmartTub integration. It is designed for owners who want more than basic remote control: lighting that reflects the capabilities of their actual spa, reliable pump commands, useful energy estimates and intelligent temperature monitoring.

The project started with a Jacuzzi J-375, where the available lighting effects, brightness behaviour and remote command feedback did not always match the physical spa. Rather than assume that every SmartTub controller behaves identically, the enhanced integration discovers equipment and helps users commission their own lighting capabilities.

> [!WARNING]
> SmartTub Enhanced is unofficial software provided **AS IS**, without warranty. It controls physical spa equipment through a cloud API and must not be relied upon for safety-critical functions or as a substitute for the manufacturer's controls, protective devices or supervision. Users are responsible for ensuring the integration is suitable for their equipment, verifying its correct operation, and ensuring that all commands, automations and equipment are used safely and in accordance with the manufacturer's operating instructions. Read the [Apache License 2.0](LICENSE) and [installation instructions](docs/INSTALLATION.md) before installing or using the integration.

<!-- ha-marketplace:exclude-start -->
## Install SmartTub Enhanced

[![Open in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=vantech14&repository=smarttub-enhanced&category=integration)

Click the button to open SmartTub Enhanced in your own Home Assistant Marketplace and add it as a custom repository if prompted. Review the [installation and migration guide](docs/INSTALLATION.md), then select the published release to install.
<!-- ha-marketplace:exclude-end -->

## Acknowledgements

Special thanks to **[Matt Zimmerman (@mdz)](https://github.com/mdz)**, the original developer of [python-smarttub](https://github.com/mdz/python-smarttub) and the original codeowner of the [Home Assistant SmartTub integration](https://www.home-assistant.io/integrations/smarttub/). His work made this project possible.

Thanks also to the Home Assistant contributors and maintainers. SmartTub Enhanced builds on their work; it does not replace or claim authorship of the original projects. The Home Assistant-derived code is licensed under Apache 2.0, and the embedded python-smarttub library retains its MIT licence and original copyright notice. See [upstream sources and attribution](docs/UPSTREAM.md).

> **Release status:** Version 1.0.0 is the first public-release version, based on the 0.8.3 build confirmed working by the maintainer on a Jacuzzi J-375. Support for other models and controller generations is not yet comprehensively validated. This is a cloud-dependent community integration, not an official Jacuzzi, SmartTub or Home Assistant product.

## What can SmartTub Enhanced do?

| Feature | What it means for you |
| --- | --- |
| Guided lighting commissioning | Discover the colours, effects and brightness control that actually work on each lighting zone. |
| Individual lighting profiles | Configure interior, exterior and other discovered zones independently, with appropriate controls for each. |
| Intelligent dimming | Learn sampled continuous ranges, discrete brightness steps, restricted ranges and effects that only support mode selection. |
| Pump discovery and speed selection | Present switches for single-speed jets/blowers, selectors for reported two-speed pumps, and read-only circulation status. |
| Confirmed remote commands | Show requested state immediately while separately checking what the cloud reports back. Avoid blindly repeating toggle commands. |
| Thermostat and filtration | Retain temperature targets, heating presets, heater activity, filtration controls and maintenance reminders. |
| Energy estimates | View daily, weekly, monthly and annual consumption, with a dedicated cumulative energy sensor. |
| Heating and cooling performance | Learn how quickly your own spa heats and cools, and estimate the time needed to reach its temperature target. |
| Diagnostics | Monitor cloud communication, cellular signal and hardware uptime; inspect API performance and recent command history. |

## Lighting: commission your spa, not a generic model

Different controllers and lighting zones may support different colours, effects and brightness levels. A static colour can respond to dimming even when a dynamic effect does not. A white-only exterior zone may offer only a few discrete levels.

The commissioning wizard lets you choose all discovered lighting zones or one individual zone. It guides you through actual physical observations and automated API verification, then saves a capability profile for each selected zone.

| Stage | What happens |
| --- | --- |
| Preparation | Select zones, turn all lights off and verify the all-off baseline. Identify whether the zone supports colour changes. |
| 1 — Static colours and ON | The wizard tests available steady modes, asks whether the expected light appeared, and checks reported mode and intensity. White-only zones follow a shorter path. |
| 2 — Dynamic effects | Test changing-colour effects individually. Confirm what you actually see, repeat a test or record rejected/unresolved effects. |
| 3 — Automated dimming | Assess a representative verified steady mode and every verified dynamic effect. The wizard tests common brightness levels first, explores intermediate values where supported and checks repeatability. **PLEASE BE PATIENT:** leave the wizard open until the assessment finishes. |
| 4 — Review and all-off | Review the recommended capability results, confirm all lights are off between zones and save the selected profiles. |

The wizard does not assume that a successful HTTP response proves the light changed. Supported effects need physical confirmation and matching API readback. The automated dimming scan uses settled, repeated observations and compares targeted lighting data with full status. Users can review the evidence before accepting the recommendations.

### Lighting control after commissioning

The resulting profile determines the native Home Assistant controls:

| Dimming classification | Behaviour |
| --- | --- |
| Continuous | Brightness is adjustable across the successfully sampled range. |
| Stepped | Requests are mapped to the next confirmed reachable brightness step. |
| Restricted | Brightness is limited to the supported sampled range. |
| Mode only | Select the effect or turn it on/off; direct brightness adjustment is not treated as verified. |
| Unverified | Do not advertise unsupported dimming. Recommission if necessary. |

For example, on the development J-375, a white exterior zone was observed to support discrete brightness levels while interior static colours could dim across a wider range. These are observations from one spa, not fixed settings applied to everybody.

The effect list contains only verified modes after commissioning. Native effect labels are human-readable, and interior/exterior names are taken from the reported zone type. Actual reported intensity is retained in the `actual_brightness_pct` attribute, even if a particular active effect cannot be dimmed remotely. Home Assistant frontend behaviour may vary for mode-only effects.

Existing physical links between zones are respected, not overridden. Persistent last-light-state memory, arbitrary RGB/colour-temperature control and spa-side lighting timers are not added by this project.

[Full lighting guide](docs/LIGHTING.md) · [Step-by-step commissioning guide](docs/COMMISSIONING.md)

## Pumps: discover the equipment and control it appropriately

A pump is not necessarily a simple on/off device. SmartTub Enhanced reads the reported pump type and speed capability and creates an appropriate Home Assistant entity for each discovered pump.

| Reported equipment | Home Assistant control |
| --- | --- |
| Single-speed jet or blower | On/off switch |
| Two-speed jet or blower | Off / Low / High selector |
| Circulation pump | Read-only running status |
| Recognised pump with unknown speed capability | Read-only running status |

The vendor API provides a toggle command rather than an absolute pump speed command. The integration reads the current pump state before writing, then checks that the expected state has been reported.

For reported two-speed equipment, it is designed to progress through **Off → Low → High → Off**, using at most two individually confirmed toggles to reach a selected target. For example, Off to High requires confirmation of Low before a second toggle is issued. The speed cycle is provisional until tested on actual two-speed hardware. An intermediate speed may run briefly, and the sequence stops if its expected state cannot be confirmed.

This is staged speed control of an individual pump, not a system for staging multiple pumps or controlling filtration automatically.

[Pump discovery and staged control](docs/PUMPS.md)

## Responsive controls with confirmation

Cloud-controlled equipment can take time to respond. SmartTub Enhanced separates the user's requested state from the latest confirmed state.

1. Update the Home Assistant control optimistically so the requested state is visible immediately.
2. Coalesce rapid changes during the configurable debounce period.
3. Queue commands independently for lighting and pumps on each spa.
4. Read the current equipment state before sending a write; avoid unnecessary writes when already confirmed.
5. Use fast targeted API polling to confirm the requested result. Two matching observations are required.
6. Reconcile failures or ambiguous results through readback instead of blindly repeating a pump toggle.

| Control icon | Meaning |
| --- | --- |
| Hourglass | Debouncing |
| Tray | Queued |
| Sync arrows | Awaiting confirmation |
| Alert circle | Failed or unresolved command |
| Normal equipment icon | No active command indication |

The default debounce is three seconds and the confirmation timeout is 30 seconds per confirmation step. These are configurable in **Command timing and confirmation**. Multi-stage operations may take longer. Native icon overrides can hide the dynamic icons.

Attributes expose requested, in-flight and confirmed state, last result, timing and unresolved-write information. This is cloud readback, not an independent physical position or electrical feedback sensor.

[Command handling and staging](docs/COMMANDS.md)

## Temperature, energy and maintenance

Control the temperature target and available heating presets through the native climate entity. Dedicated water-temperature and setpoint sensors make dashboarding and historical graphing easier. Primary and secondary filtration settings, maintenance reminder actions, fault status and supported cover sensors are also available through the inherited integration functionality.

### Learn how your spa heats and cools

Enable **Energy and temperature performance → Learn heating and cooling performance** to start recording valid thermal observations.

- Separate historically learned heating and cooling rates in °C/h.
- Distinct, timestamped water temperature samples, classified by actual reported heater activity.
- A rolling 14-day learning history persisted locally across restarts.
- Estimated minutes to setpoint and expected ready time when the heater is active and the history is sufficient.

The configured target is the same one shown by the climate entity. Lowering it to avoid heating does not distort the historical heating rate. Rates remain unknown until enough valid temperature changes are observed; the estimate is not a promise that heating will continue uninterrupted. Learning starts when enabled rather than importing existing recorder history.

### Understand energy use

Enable energy monitoring to access estimated energy yesterday, the last seven and fourteen completed days, this month, last month and this year.

A separate **Cumulative estimated energy** sensor is designed for the Home Assistant Energy Dashboard. The persistent date-keyed ledger begins with the first full UTC day after monitoring is enabled, avoiding double-counting and allowing corrections to recent daily records.

Energy estimates use a fixed conversion factor verified against the SmartTub app on the development J-375. They are based on 240 V and UTC reporting periods, not a revenue-grade electricity meter. Other spa models need validation. Missing records are not treated as zero. A current-day energy sensor is not exposed because current-day reporting has not been verified. The cumulative sensor updates when completed-day data arrives, not in real time.

[Energy and thermal monitoring guide](docs/ENERGY_AND_TEMPERATURE.md)

## Diagnostics and efficient cloud polling

The integration reuses the authenticated HTTP session and the existing full-status response wherever possible. Normal status refreshes every 30 seconds; optional daily energy history is queried hourly, monthly history every six hours, and optional hardware uptime diagnostics on an independently configurable interval. Local temperature calculations make no extra API requests.

Available diagnostics include API connectivity and last successful communication, optional response time, cellular signal strength and quality, network operator and country, signal update time, module/network/controller uptime and a manual hardware refresh button. Provisional Wi-Fi name/strength entities may remain unknown.

Downloadable diagnostics include account-session API statistics and per-spa command history (up to the last 100 executed commands), rather than pretending an accepted request proves physical execution. Inspect and redact diagnostic downloads before sharing.

[Diagnostics guide](docs/DIAGNOSTICS.md) · [Polling architecture](docs/POLLING.md)

## Installation

**Home Assistant Core 2026.12.0 or later is the declared minimum.** Later versions and different spa models may need additional compatibility testing. A SmartTub account with working cloud access to the spa is required.

SmartTub Enhanced uses the existing `smarttub` integration domain. It replaces the built-in component while installed and is not intended to run as a second integration beside it.

### Marketplace custom repository

1. Create a full Home Assistant backup. If SmartTub is already set up, record its entity IDs and keep the existing entry under **Settings → Devices & services**.
2. Open **Settings → Marketplace → Add from link** and paste `https://github.com/vantech14/smarttub-enhanced`.
3. Connect GitHub if prompted and select **Integration** if asked for the repository type.
4. Open SmartTub Enhanced, install a published release and accept the built-in integration replacement warning if shown. Restart Home Assistant after replacing the built-in integration.
5. After restart, check that your existing SmartTub entry and entities are working. Only add SmartTub if you don't already have an entry.
6. Open **Configure** to commission lights, adjust command timing and enable optional monitoring.

The repository includes the `hacs.json` metadata that Marketplace requires. Marketplace installation and migration have not yet been validated end to end for this release.

### Manual installation

Download the chosen release archive, extract it and copy the complete `custom_components/smarttub` directory into your Home Assistant configuration's `custom_components` directory. Replace older custom versions as a complete directory, never merge files from different versions. Restart Home Assistant.

[Detailed installation, upgrade and rollback instructions](docs/INSTALLATION.md)

## Compatibility and community feedback

The initial physical development platform is a Jacuzzi J-375. Other SmartTub-compatible spas, lighting layouts, pump types and firmware combinations are welcome for testing. Do not assume every feature is available on every spa.

If reporting a problem, include manufacturer/model, approximate year, Home Assistant and integration versions, the affected entity, expected and actual behaviour, and relevant redacted diagnostic evidence. For lighting, include the zone and commissioned mode; for pumps, include reported speed capability and the requested/confirmed state.

Do not publish credentials, tokens, serial numbers, account identifiers, personal information or unredacted diagnostic files.

[Report issues or suggest improvements](https://github.com/vantech14/smarttub-enhanced/issues) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security reporting](SECURITY.md) · [Licences and source attribution](docs/UPSTREAM.md)

## Support development

SmartTub Enhanced is a free, open-source community project. If you find it useful and would like to support ongoing development, testing and documentation, you can [buy me a coffee](https://buymeacoffee.com/vantech14). Contributions are entirely optional; all integration features remain available to everyone.

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/vantech14)
