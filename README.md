# SmartTub Enhanced

<!-- ha-marketplace:exclude-start -->
[![Open SmartTub Enhanced in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=vantech14&repository=smarttub-enhanced&category=integration)
[![Download the latest SmartTub Enhanced ZIP](https://img.shields.io/badge/Download_latest_ZIP-087F5B?style=for-the-badge&logo=github&logoColor=white)](https://github.com/vantech14/smarttub-enhanced/releases/latest/download/smarttub_enhanced.zip)

**Install with Marketplace** · Open the integration in My Home Assistant, add the custom repository if prompted, then install the release. For a manual install, [follow the ZIP instructions](docs/INSTALLATION.md#manual-installation).
<!-- ha-marketplace:exclude-end -->

[![Latest GitHub release](https://img.shields.io/github/v/release/vantech14/smarttub-enhanced?label=Release)](https://github.com/vantech14/smarttub-enhanced/releases/latest)
[![ZIP downloads for the latest release](https://img.shields.io/github/downloads/vantech14/smarttub-enhanced/latest/smarttub_enhanced.zip.svg?displayAssetName=false&label=Latest%20ZIP%20downloads&color=0078A8)](https://github.com/vantech14/smarttub-enhanced/releases/latest)
[![ZIP downloads across all releases](https://img.shields.io/github/downloads/vantech14/smarttub-enhanced/smarttub_enhanced.zip.svg?displayAssetName=false&label=Total%20ZIP%20downloads&color=0078A8)](https://github.com/vantech14/smarttub-enhanced/releases)

These are GitHub download counts for `smarttub_enhanced.zip`. Marketplace installs and updates use this file from v1.2.3 onward. Counts can lag and include repeat downloads. Opening Marketplace and using **Code → Download ZIP** do not count.

[![Hassfest on main](https://github.com/vantech14/smarttub-enhanced/actions/workflows/hassfest.yaml/badge.svg?branch=main)](https://github.com/vantech14/smarttub-enhanced/actions/workflows/hassfest.yaml?query=branch%3Amain)
[![HACS validation on main](https://github.com/vantech14/smarttub-enhanced/actions/workflows/validate.yaml/badge.svg?branch=main)](https://github.com/vantech14/smarttub-enhanced/actions/workflows/validate.yaml?query=branch%3Amain)

[![Command regression tests on main](https://github.com/vantech14/smarttub-enhanced/actions/workflows/command-tests.yaml/badge.svg?branch=main)](https://github.com/vantech14/smarttub-enhanced/actions/workflows/command-tests.yaml?query=branch%3Amain)
[![Thermal regression tests on main](https://github.com/vantech14/smarttub-enhanced/actions/workflows/thermal-tests.yaml/badge.svg?branch=main)](https://github.com/vantech14/smarttub-enhanced/actions/workflows/thermal-tests.yaml?query=branch%3Amain)

<img src="custom_components/smarttub_enhanced/brand/icon.png" alt="SmartTub Enhanced logo" width="160">

**More control, better feedback and greater insight into your SmartTub-connected spa, directly from Home Assistant.**

SmartTub Enhanced is an independent custom integration providing advanced lighting control, intelligent equipment discovery, responsive controls, energy monitoring and heating and cooling performance analysis for SmartTub-connected spas.

Designed around the capabilities of your individual spa, the integration provides native Home Assistant entities for monitoring, control and automation.

## Installation

- Home Assistant Core 2026.12.0 or later.
- A SmartTub-compatible spa.
- An active SmartTub account with working cloud connectivity.

[Installation, migration and upgrade instructions](docs/INSTALLATION.md)

## Jacuzzi dashboard and heater schedule

**[Dashboard setup and YAML downloads](https://github.com/vantech14/smarttub-enhanced/tree/main/examples/jacuzzi)** · [Dashboard view](examples/jacuzzi/view.yaml) · [Heater automation](examples/jacuzzi/heater.yaml) · [Schedule helpers](examples/jacuzzi/helpers.yaml)

**Required for the example dashboard only** — Install both **Stack In Card** and **Button Card** through HACS or Marketplace before adding the view. SmartTub Enhanced itself and the heater automation work without either card.

The J-375 example includes controls, scheduling, temperature trends, energy estimates, filtration, maintenance resets and diagnostics. Match the entity IDs to your spa before use.

## 💡 Advanced lighting control

SmartTub Enhanced includes a guided lighting commissioning wizard that identifies the actual capabilities of your spa rather than relying on generic lighting profiles.

- Automatic discovery of lighting zones.
- Independent commissioning of individual zones.
- Static colour and dynamic effect discovery.
- Automated brightness and dimming assessment.
- Continuous, stepped and restricted brightness control.
- Identification of effects that do not support dimming.
- Individual capability profiles for each lighting zone.
- Native Home Assistant lighting controls.

The commissioning process combines physical user confirmation with automated API verification to establish which lighting functions your spa supports.

[Lighting guide](docs/LIGHTING.md) · [Commissioning guide](docs/COMMISSIONING.md)

## 🌊 Pump control

Automatic discovery of installed pumps and their reported capabilities.

- Single-speed pump on/off control.
- Two-speed pump selection: Off, Low and High.
- Read-only monitoring of circulation pumps and unknown speed capabilities.
- Intelligent pump command handling.
- Confirmation of requested pump states.

**Two-speed hardware feedback:** Two-speed control uses the documented Off → Low → High → Off switching sequence, with confirmation after each API toggle. This feature has not yet been physically validated against the SmartTub cloud API. If you own a SmartTub-connected two-speed model (for example, Jacuzzi J-235, J-245 or a PowerPro swim spa) and pump control does not work as expected, please [open a GitHub issue](https://github.com/vantech14/smarttub-enhanced/issues/new) with your model/year, reported pump capability and redacted diagnostics. Successful hardware test reports are welcome too. Test while supervising the spa before using speed control in automations.

[Pump control guide](docs/PUMPS.md)

## ⚡ Responsive controls and command confirmation

SmartTub Enhanced separates requested equipment states from confirmed cloud-reported states, providing improved responsiveness and visibility of pending commands.

- Immediate visual feedback.
- Independent lighting and pump command queues.
- Configurable command debounce and confirmation timing.
- Immediate command readback, slowing from 1 to 2 to 5 seconds while confirmation is pending.
- Command failure and confirmation indicators.
- Protection against unnecessary or repeated toggle commands.
- Command history and diagnostic information.

[Command handling guide](docs/COMMANDS.md)

## 🌡️ Temperature and thermal performance

Monitor and control your spa temperature while learning how your individual spa heats and cools over time.

- Native thermostat controls.
- Water temperature and target temperature sensors.
- Heater activity monitoring.
- Learned heating and cooling rates.
- Estimated time to reach target temperature.
- Estimated ready time.
- Persistent 14-day thermal performance history.

Thermal performance calculations are based on observed temperature changes and reported heater activity.

## 🔋 Energy monitoring

Optional energy monitoring provides insight into estimated spa electricity consumption.

- Previous day's energy consumption.
- Seven-day and fourteen-day consumption.
- Monthly and annual consumption.
- Cumulative energy sensor for the Home Assistant Energy Dashboard.
- Persistent energy history.

Energy consumption is estimated from available SmartTub data and should not be considered equivalent to a dedicated electricity meter.

[Energy and thermal monitoring guide](docs/ENERGY_AND_TEMPERATURE.md)

## 🔧 Filtration and maintenance

- Under **Configuration**, choose a primary filtration start from 00:00 to 23:00 in spa time and a duration of 2–24 hours. Supplemental filtration offers Away, Frequent and Infrequent. Controls appear when the spa reports the corresponding settings.
- Change one setting at a time and wait for confirmation. If the cloud has not confirmed an edit, check the app before trying again. The existing cycle sensors show activity separately from the schedule.
- Maintenance reminders retain their `days` and `snoozed` attributes. For an inactive, unsnoozed reminder reporting zero days with a valid start date and interval, Home Assistant estimates the remaining days locally. Active warnings take priority.
- Individual reset buttons restart ProClear and Refresh Water at 180 days, ClearRay at 365 days and Filter Clean at its reported interval. Use them only after maintenance and when those intervals suit your spa. Reset ClearRay only after replacing the UV bulb. A button sends one reset, checks the cloud and blocks repeat presses for 60 seconds. If confirmation fails, refresh the reminders before trying again.
- Heating presets are **Auto**, **Night** and **Day**. The SmartTub app’s **Smart** schedule is unsupported. For scheduled or demand-based heating, leave the spa on **Auto** and [automate the target temperature in Home Assistant](docs/COMMANDS.md#heating-presets).
- Equipment fault monitoring.
- Supported cover status monitoring.

Available functionality depends on the equipment and capabilities reported by your spa.

## 📊 Diagnostics

Monitor the health, connectivity and performance of your SmartTub connection.

- Cloud connectivity.
- Last successful cloud communication, last spa status update and spa status age.
- **Stale response** warning for suspected outdated spa data.
- API response times.
- Cellular signal strength and quality.
- Network operator information and last reported Wi-Fi SSID with connection timestamp (when available).
- Hardware and controller uptime.
- Recent command history.
- Downloadable diagnostic information.

Status refreshes every minute and backs off during outages. Reminders refresh every six hours. Optional hardware and energy polling run hourly. With all monitoring enabled, the nominal idle total is **1,496 requests per spa per day**, about **48% fewer** than Home Assistant's built-in SmartTub integration.

Use **Refresh spa status**, **Refresh maintenance reminders** or **Refresh advanced diagnostics** to update just one area. A successful cloud request can return cached data. Check the spa itself before acting on a failed command or a freshness warning.

[Diagnostics guide](docs/DIAGNOSTICS.md) · [Polling architecture](docs/POLLING.md)

## Installation and migration

SmartTub Enhanced operates independently using the `smarttub_enhanced` integration domain.

Installation is available through the Home Assistant Marketplace as a custom repository or through manual installation.

Existing SmartTub and SmartTub Enhanced V1.0.x users should follow the migration instructions before installing. Retain the disabled original integration until migration has been verified, and do not operate both integrations against the same spa simultaneously.

[Full installation, migration and rollback guide](docs/INSTALLATION.md)

## Compatibility and feedback

SmartTub Enhanced is developed and physically tested using a Jacuzzi J-375. Feedback from owners of other SmartTub-connected spas is welcomed.

Available features may vary depending on spa model, installed equipment, controller and firmware.

When reporting issues, please include your spa model, integration version, Home Assistant version and relevant diagnostic information. Remove all personal information, credentials and account identifiers before sharing.

[Report an issue or suggest a feature](https://github.com/vantech14/smarttub-enhanced/issues)

## Documentation

- [Installation and migration](docs/INSTALLATION.md)
- [Lighting control](docs/LIGHTING.md)
- [Lighting commissioning](docs/COMMISSIONING.md)
- [Pump control](docs/PUMPS.md)
- [Command handling](docs/COMMANDS.md)
- [Energy and temperature monitoring](docs/ENERGY_AND_TEMPERATURE.md)
- [Diagnostics](docs/DIAGNOSTICS.md)
- [Polling architecture](docs/POLLING.md)
- [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md)
- [Security reporting](SECURITY.md)

## Acknowledgements

Special thanks to **[Matt Zimmerman (@mdz)](https://github.com/mdz)**, the original developer of [python-smarttub](https://github.com/mdz/python-smarttub) and original codeowner of the [Home Assistant SmartTub integration](https://www.home-assistant.io/integrations/smarttub/).

Thanks also to the Home Assistant contributors and maintainers whose work made this project possible.

SmartTub Enhanced is licensed under Apache 2.0. The embedded python-smarttub library retains its original MIT licence and copyright notice.

[Licences and upstream source attribution](docs/UPSTREAM.md)

## ☕ Support development

SmartTub Enhanced is a free, open-source community project. If you find it useful and would like to support ongoing development, testing and documentation, you can buy me a coffee.

All contributions are entirely optional, and all integration features remain available to everyone.

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/vantech14)

## Important notice

> [!WARNING]
> SmartTub Enhanced is unofficial software provided **AS IS**, without warranty.
>
> It controls physical spa equipment through a cloud API and must not be relied upon for safety-critical functions or as a substitute for the manufacturer's controls, protective devices or supervision.
>
> Users are responsible for ensuring the integration is suitable for their equipment, verifying its correct operation, and ensuring that all commands, automations and equipment are used safely and in accordance with the manufacturer's operating instructions.
>
> Read the [Apache License 2.0](LICENSE) and [installation instructions](docs/INSTALLATION.md) before installing or using the integration.
