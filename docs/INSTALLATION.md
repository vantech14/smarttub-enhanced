# Installation, upgrade and rollback

[Back to README](../README.md)

The declared minimum is Home Assistant Core 2026.12.0. SmartTub Enhanced requires working SmartTub cloud credentials and a compatible spa. Additional model and future HA version compatibility must be tested.

## Before installing

Create a complete Home Assistant backup and ensure independent configuration filesystem access. Record existing SmartTub entity IDs. Do not delete the existing SmartTub config entry: this custom integration uses the same domain (`smarttub`) and is intended to replace the built-in implementation, not coexist as a second entry.

## HACS custom repository

After a GitHub release is published:

1. Open HACS and select Custom repositories from its menu.
2. Add https://github.com/vantech14/smarttub-enhanced as category Integration.
3. Download the desired release and restart Home Assistant.
4. Keep any existing SmartTub entry. If no entry exists, add SmartTub Enhanced under Settings → Devices & services.

HACS metadata is present, but end-to-end HACS installation still requires validation. The repository is not yet in the default catalogue.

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

Remove the enhanced custom component (or restore the entire prior custom version), then restart HA. If HACS installed it, remove the custom integration files through HACS rather than deleting the configuration entry. Without a custom component, Home Assistant Core should resume loading the built-in SmartTub component. If entity registry or configuration migration causes problems, restore the pre-installation backup. Do not edit .storage by hand.

## Development validation

Use Python compatible with the target HA version. The repository contains offline calculation and command tests, a packaging/syntax check at tools/validate_baseline.py, and upstream test snapshots requiring Home Assistant's test infrastructure. These checks are not a substitute for live testing on the target spa. See the changelog for test status.
