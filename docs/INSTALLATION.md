# Installation, migration and rollback

[Back to README](../README.md)

Requires Home Assistant Core 2026.12.0 or later and a compatible SmartTub account. The independent integration lives at `custom_components/smarttub_enhanced` and has domain `smarttub_enhanced`. V1.0.x uses `smarttub`; do not treat this domain change as an ordinary in-place update.

## Testing the development branch

Back up Home Assistant first. For an existing Enhanced 1.1.x or 1.2.x installation, download the [development archive](https://github.com/vantech14/smarttub-enhanced/archive/refs/heads/development.zip), replace the complete `/config/custom_components/smarttub_enhanced` directory and restart. Keep the existing configuration entry. Check entity IDs, lighting profiles and history. Development builds may show the same version as the latest release. Record the commit you tested and review [remaining work](DEVELOPMENT.md#remaining-work).

When upgrading from 1.1.x, the hourly hardware option replaces the interval selector. If you roll back to 1.1.5, restore your preferred hardware interval.

For a new installation or a migration from the built-in integration or Enhanced 1.0.x, follow the instructions below using the development archive in place of the release archive.

## Before migrating an existing installation

1. Make a complete Home Assistant backup. Record the existing entity IDs, device and area assignments, dashboards, automations, energy dashboard sources and relevant configuration.
2. Disable the existing SmartTub entry for the same account under Settings → Devices & services. **Do not delete it**: the migration flow can read its settings and history. Disable automations that could operate the spa during migration.
3. If using the old custom override, keep a copy of its directory outside custom_components for rollback. A separate domain does not remove that old directory automatically.

## Install the latest release

New users can add the repository through Home Assistant Marketplace as a custom integration, or install manually. The independent domain avoids overriding the built-in SmartTub integration and is intended to simplify future Marketplace catalogue submission. Default catalogue acceptance is not guaranteed.

### Home Assistant Marketplace

1. [Open SmartTub Enhanced in My Home Assistant](https://my.home-assistant.io/redirect/marketplace_repository/?owner=vantech14&repository=smarttub-enhanced&category=integration). If prompted, add `https://github.com/vantech14/smarttub-enhanced` as a custom repository in the **Integration** category.
2. Select the release and install it. Restart Home Assistant if prompted.
3. For a new installation, open **Settings → Devices & services → Add integration**, select **SmartTub Enhanced** and sign in. For an update, keep the existing entry.

Marketplace reads the selected release's `hacs.json`. Through v1.2.2 it uses the repository source archive. From v1.2.3 it uses the same `smarttub_enhanced.zip` as the README download button. If a newly published release is missing its ZIP, wait for the packaging workflow to finish before retrying.

For existing V1.0.x users, manual migration is the verified installation approach on the maintainer's J-375. Marketplace upgrades across the domain change have not been validated end to end. Do not delete the legacy config entry before importing.

### Manual installation

1. Download `smarttub_enhanced.zip` from the [latest GitHub release](https://github.com/vantech14/smarttub-enhanced/releases/latest) and extract it to a temporary folder.
2. Locate the folder containing `manifest.json` and `__init__.py`. For packaged releases after v1.2.2, these files are at the root of the ZIP. For v1.2.2 and GitHub source archives, open `custom_components/smarttub_enhanced` inside the extracted files. Copy that folder's **contents** into `/config/custom_components/smarttub_enhanced/`, including all subfolders. Check that the manifest is at `/config/custom_components/smarttub_enhanced/manifest.json`.
3. Restart HA. Under Settings → Devices & services, add **SmartTub Enhanced** and enter the same SmartTub account credentials.
4. If one matching disabled legacy entry is found, choose whether to copy its settings and history. The default is No; select Yes to import. The source is left untouched. The new entry copies the legacy options and imports available energy/thermal stores into its own namespace, without overwriting an existing destination store.
5. Check that the integration loads, the correct spa is discovered, and imported profiles, energy totals and thermal rates are as expected. If import fails, keep the previous entry and inspect the logs; do not delete the original data.

The import checks the spa list and reads each new history file back from disk before marking the import complete. If discovery or verification fails, setup can retry. It leaves the legacy files untouched and skips existing valid copies.

## Entity IDs and automation migration

The independent domain registers new device and entity registry entries. Disabling the old integration does not release its registered entity IDs. Home Assistant may therefore create new entity IDs ending in `_2` or another numeric suffix. The migration wizard warns about this even when settings and history are imported successfully. Automatic entity/device reassignment, area migration, dashboard updates and recorder/statistics migration are **not implemented**. Keep the old entry disabled, map each new entity to its old equivalent, and update dashboards or automations manually. After successful verification and with a backup, inspect the new integration's entities under Settings → Devices & services → SmartTub Enhanced. If you want to retain the original IDs, first free them (for example by renaming the corresponding disabled legacy entities), then rename the new entities to the original IDs. Alternatively, update dashboard and automation references to the new IDs. Check Energy Dashboard sources, recorder/statistics continuity and custom actions separately. Keep the old entry disabled for rollback until migration is fully verified; do not delete it before importing and checking the stored data.

Standard light, switch, climate and select actions are unchanged. Custom SmartTub actions now use `smarttub_enhanced.set_primary_filtration`, `smarttub_enhanced.set_secondary_filtration`, `smarttub_enhanced.reset_reminder` and `smarttub_enhanced.snooze_reminder`. Update custom action references before re-enabling automations.

Target the corresponding primary or secondary filtration sensor for each filtration action. For reset and snooze, select reminder binary sensors. If an explicitly selected entity is unavailable or incompatible, the action rejects the entire selection before sending any changes.

Use whole numbers for duration (1–24 hours), start hour (0–23), snooze (10–120 days) and reset (30–365 days). Check templates for fractional values and booleans before upgrading.

## Test and rollback

Verify equipment briefly and safely with proper water level, using the manufacturer's controls to confirm results. Never run pumps dry or induce faults. Confirm lighting commissioning profiles, pump control, thermostat, filtration, reminders, diagnostic entities and the cumulative ledger. Do not run both integrations against the same spa.

To roll back, disable the new entry first, restore the prior custom component if necessary, restart and re-enable the old entry. The original options and history are not intentionally changed by the import. Restore the full backup if registry or recorder changes need reversal.

## Validation and limitations

The maintainer reported successful manual setup and migration on a Jacuzzi J-375, with some entity IDs requiring manual correction. Full regression testing, rollback and Marketplace upgrades from the older domain have not been independently validated. The independent domain can be evaluated for default catalogue submission; acceptance is not guaranteed.
