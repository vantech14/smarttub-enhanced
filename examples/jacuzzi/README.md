# Jacuzzi J-375 dashboard

[Back to SmartTub Enhanced](../../README.md) · [View YAML](view.yaml) · [Schedule helpers](helpers.yaml) · [Jacuzzi Heater automation](heater.yaml)

> **Two frontend cards are required for this view.** Install both through HACS (Dashboard category) or Home Assistant Marketplace before importing the view. Neither card is required to run SmartTub Enhanced or the automation.

| Install | Used for |
| --- | --- |
| [Stack In Card](https://github.com/custom-cards/stack-in-card) · `custom:stack-in-card` | Groups each panel into a single card |
| [Button Card](https://github.com/custom-cards/button-card) · `custom:button-card` | Coloured section headings |

Reload the browser or reopen the Companion app after installation. If a custom element is missing, check that both frontend resources are loaded. All other cards and helpers use built-in Home Assistant features.

## 1. Match the view to your spa

Install [SmartTub Enhanced](../../docs/INSTALLATION.md) v1.2.5 or later. Open [view.yaml](view.yaml) and use **Raw** to copy it. This is one complete Sections view with six panels. It contains no other garden controls.

- In **Developer Tools → States**, find your thermostat and compare its ID with `climate.jacuzzi_j_375_thermostat`. Replace `jacuzzi_j_375_` in the view and both automation targets with the matching prefix. Check individual IDs too, especially pump IDs, light zones and the four reset buttons. Each reset button has both an entity and an action target. They must match.
- This spa has two single-speed jet switches. For a two-speed pump use its select entity in an Entities card and remove the switch tile and toggle actions. Use read-only status for circulation or other unsupported pumps. Remove any missing lights or unsupported brightness controls.
- Enable energy monitoring and advanced diagnostics if wanted, or remove those panels. Some thermal estimates need observation time. Remove the Wi-Fi network name row before sharing a live dashboard or screenshots.
- **No schedule needed?** Remove the entire stack headed “Jacuzzi Schedule” and skip steps 3 and 4. The other five panels work independently.

## 2. Add the view

Back up your dashboard. Open **Edit dashboard → Add view**, choose Sections and open the view's YAML editor. Replace that view's YAML with the edited [view.yaml](view.yaml) and save. If using the dashboard raw configuration editor instead, append the view as one list item under the existing `views:` key, indenting its contents accordingly. Keep your other views.

Check the thermostat, status and reminder days first. A filtration edit changes the real spa schedule. Wait for confirmation before making another edit. Reset a reminder only after performing the relevant maintenance. The reset confirmation prompts are part of the view.

## 3. Optional schedule helpers

The schedule uses two toggles, two time-only helpers and two number helpers. Use existing helpers if their IDs match [helpers.yaml](helpers.yaml). Avoid duplicate definitions.

For a new setup, save [helpers.yaml](helpers.yaml) as `/config/packages/jacuzzi_schedule.yaml` and enable packages in `configuration.yaml` if needed. Merge the line into your existing `homeassistant:` block and keep any existing package setup.

```yaml
homeassistant:
  packages: !include_dir_named packages
```

Check configuration and restart Home Assistant. Alternatively, create the six helpers under **Settings → Devices & services → Helpers** using the same IDs and ranges. New toggles default to off and restore their previous state after restart.

**Check units first.** These examples use Celsius and 18.5–40 °C in 0.5 °C steps. Match your thermostat's displayed unit, range and step. For Fahrenheit, change both number helpers to the corresponding Fahrenheit settings. The automation passes numbers directly without conversion.

## 4. Optional heater automation

Keep both toggles off during setup. In **Settings → Automations & scenes**, create an empty automation, choose **Edit in YAML**, paste [heater.yaml](heater.yaml) with your thermostat ID in both places, and save. Use one copy only.

| Schedule | Example local time | Target |
| --- | --- | --- |
| Auto On | 16:00 | 38 °C |
| Auto Off | 22:00 | 35 °C |

Choose two different times and suitable temperatures before enabling either toggle. Each runs independently at its next scheduled time if its target is numeric. **Auto Off sets the second temperature. It does not switch the heater off.** Disabling a toggle skips that event and leaves the previous target in place.

Select **Auto** on the spa for Home Assistant scheduling and avoid overlapping SmartTub Smart schedules. The supplied automation changes the target in any preset and leaves that preset unchanged. To restrict it to Auto, replace `conditions: []` with the following, using your thermostat ID.

```yaml
conditions:
  - condition: state
    entity_id: climate.jacuzzi_j_375_thermostat
    attribute: preset_mode
    state: "auto"
```

To test, set one timer a few minutes ahead with a safe target and enable only that toggle. Check the automation trace and confirm the setpoint in the SmartTub app. Restore your preferred target and times afterwards. Manually running the actions skips the time trigger IDs used by the automation.
