# Guided lighting commissioning

[Back to README](../README.md)

SmartTub Enhanced discovers actual lighting zones from the cloud. Commissioning determines what the zone can do remotely, using your physical observations and verified API readback. A saved profile is specific to that spa and zone; a model name does not establish its capabilities.

## Before starting

Open **Settings → Devices & services → SmartTub Enhanced → Configure → Lighting commissioning**. Choose every lighting zone on one spa, or a single zone. Pause competing lighting automations and avoid operating the official app or physical panel during automated tests, except when the wizard asks for physical all-off verification.

Turn all lights on the selected spa off using the official app. Verify this physically and confirm in the wizard. Two matching all-off API observations are required before test writes begin. Interior zones are tested first when identified, followed by other zones and exterior zones.

The wizard checks every zone on the spa even when testing just one. A missing, duplicate or malformed zone prevents all-off verification and saving. Valid lights can still appear in Home Assistant. Wait for a complete spa update and reopen Configure if the zone list changed. If cleanup cannot be confirmed, check every light in the app and at the spa.

The wizard asks whether each zone can change colour. Choose No for white-only lighting; this tests ON and, if needed, WHITE without cycling through colours or dynamic modes. Yes or Not sure follows the full mode discovery sequence.

## Stage 1 — Static colours and ON

Each test switches the target zone off, waits briefly and sends the requested mode at full intensity. Observe the actual target zone before answering.

- Yes: the expected colour/output is visible; the wizard additionally requires matching reported mode and positive intensity.
- No: the expected output was not observed.
- Repeat: perform that test again.
- Cancel: leave without saving the new profile.

An API rejection opens an error-specific form with No, Repeat, Unsure and Cancel choices. HTTP 400 means a command was rejected, not that the hardware is necessarily incapable of the effect. A rejected or unresolved test is not a verified supported mode. Do not choose Yes simply because the request was accepted.

## Stage 2 — Dynamic effects

The six candidates are Fast Wheel, Slow Wheel, Colour Loop, Dynamic RGB, Party and Colour Wheel. Observe each effect individually; a changing-colour mode and a steady colour are not interchangeable. Not every mode is supported on every controller. The generic ON command is tested separately from effects; exterior timer mode is not commissioned.

## Stage 3 — Automated dimming assessment

The scan selects one representative verified steady mode (preferring RED or exterior ON as applicable) and every verified dynamic mode. It does not require manually entering a brightness range.

**PLEASE BE PATIENT.** The assessment may take several minutes or longer depending on the number of modes and API responsiveness. Leave the wizard open and do not operate the lights until review.

The scan activates and verifies each mode, then probes 100%, 66%, 33%, 1% and 50%. Where changes are observed, additional intermediate levels and exact recall tests investigate ranges, discrete steps and repeatability. It uses a fresh same-mode baseline, settled repeated targeted readback and corroboration against full status. Unchanged requests may be observed for up to 20 seconds; errors or contradictory evidence remain uncertain.

The scan treats whole percentages such as 66 and 66.0 as the same reading. Fractional percentages are never rounded to verify a brightness level.

The resulting classifications are continuous (sampled), stepped, restricted, mode-only recommended, or unverified. Repeated unchanged brightness commands can justify mode-only control, but do not prove that the physical panel cannot dim. Confirmed intermediate or discrete steps are based on repeatable API evidence, not assumed generic brightness percentages.

At review, accept the recommended profiles with physical observation or API evidence only, repeat the scan, disable dimming, or explicitly choose experimental brightness attempts for recommended mode-only effects. Experimental control is not verified support.

## Stage 4 — Review, all-off and save

After each zone, the wizard requests all lights off and checks the all-off state before advancing. Confirm that all lights are physically off. After the final selected zone, save the profiles and allow the integration to reload. No initially illuminated state is restored.

Saving reloads every spa on the same configuration entry. If a command is pending or unresolved on any of them, the wizard keeps your draft open. Once the command is resolved, retry before the session expires. The wizard checks that the lights are off again before saving.

The resulting effect list contains verified modes. A zone with no verified on-mode cannot be turned on through the commissioned profile until recommissioned. Previously saved profiles remain until new results are saved.

## Cancellation and limitations

The selected spa's normal HA light commands are blocked while commissioning owns the session; other clients are not locked out. Pumps and thermostat continue independently. Closing/cancelling the wizard, unloading the integration or the inactivity watchdog attempts all-off cleanup when test writes began. Abrupt shutdown or connectivity loss can prevent cleanup. Always check the physical lights and official app after an interrupted test.

Native physical linkage between zones is not removed. Do not infer independent hardware simply because there are separate entities. Profile evidence is available in diagnostics; redact before sharing.

[Lighting controls and profiles](LIGHTING.md)
