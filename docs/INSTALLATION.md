# Installation, upgrade and rollback

[Back to README](../README.md)

The declared minimum is Home Assistant Core 2026.12.0. SmartTub Enhanced requires working SmartTub cloud credentials and a compatible spa. Additional model and future HA version compatibility must be tested.

## Before installing

Create a complete Home Assistant backup and ensure independent configuration filesystem access. Record existing SmartTub entity IDs. Do not delete the existing SmartTub config entry: this custom integration uses the same domain (`smarttub`) and is intended to replace the built-in implementation, not coexist as a second entry.

## Marketplace custom repository

1. Create a full Home Assistant backup. If SmartTub is already set up, record its entity IDs and keep the existing entry under **Settings → Devices & services**.
2. Open **Settings → Marketplace → Add from link** and paste `https://github.com/vantech14/smarttub-enhanced`.
3. Connect GitHub if prompted and select **Integration** if asked for the repository type.
4. Open SmartTub Enhanced, install a published release and accept the built-in integration replacement warning if shown. Restart Home Assistant after replacing the built-in integration.
5. After restart, check that your existing SmartTub entry and entities are working. Only add SmartTub if you don't already have an entry.

The repository includes the `hacs.json` metadata that Marketplace requires. Marketplace installation and migration have not yet been validated end to end for this release. See the [Home Assistant Marketplace guide](https://www.home-assistant.io/integrations/marketplace/#custom-repositories) for details.

## Manual installation

1. Download and extract the chosen GitHub release or pinned development archive.
2. Move any existing /config/custom_components/smarttub directory outside custom_components and retain it for rollback.
3. Copy the complete new custom_components/smarttub directory, including its api and translations subdirectories, into /config/custom_components.
4. Restart Home Assistant fully and check logs for custom_components.smarttub errors.
5. Verify discovery and existing entity IDs before enabling unattended automation.

Do not merge files from different releases.

## Initial configuration and migration

Open Configure to select Lighting commissioning, Command timing and confirmation, Advanced diagnostics, or Energy and temperature performance. See the corresponding guides in the README.

Existing configuration and lighting unique IDs are preserved in the implementation. Circulation pumps become read-only binary sensors and reported two-speed pumps become select entities; their previous switch IDs may become unavailable. Some old unsupported diagnostics are removed. From 1.0.1, the Estimated energy today sensor is also removed from the entity registry for this config entry; update any dashboard or automation that references it. Review dashboards, automations and effect-name comparisons after migration.

Verify pumps briefly and only with water at the proper level. Confirm light effects and thermostat state via the official app/physical controls. Never run a pump dry or induce faults for testing. Test energy estimates against the app and allow sufficient time for thermal history.

## Rollback

- **Marketplace install:** Restore the full Home Assistant backup you made before installation. Do not use **Delete and uninstall** to switch back: Marketplace may require removing the integration setup, which can also remove its devices and entities. An in-place uninstall that preserves the setup has not been verified.
- **Manual install:** Move the enhanced `custom_components/smarttub` directory outside `custom_components`, or restore the complete prior custom version, then restart Home Assistant. With no custom version installed, Core should load the built-in integration. If the setup or entity IDs don't recover, restore the pre-install backup.

Do not edit `.storage` by hand.

## Development validation

Use Python compatible with the target HA version. The repository contains offline calculation and command tests, a packaging/syntax check at tools/validate_baseline.py, and upstream test snapshots requiring Home Assistant's test infrastructure. These checks are not a substitute for live testing on the target spa. See the changelog for test status.
