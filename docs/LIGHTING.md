# Lighting controls and capability profiles

[Back to README](../README.md) · [Commission your lighting](COMMISSIONING.md)

The integration discovers lighting zones using the vendor API. Reported interior and exterior types receive descriptive names; duplicate types are numbered and unknown types use the zone number. Existing light unique IDs remain unchanged.

Commissioning creates zone-specific profiles instead of assuming a model has a fixed set of features. Uncommissioned zones retain legacy control behaviour; this is not a guarantee that all advertised effects work. Previously saved manual profiles remain readable.

## After commissioning

If a saved zone profile is unreadable, you can still turn that zone off and recommission it. Missing dimming evidence limits brightness control. Other zones keep their valid profiles. The wizard writes replacement settings only when you save.

If a whole spa's saved profiles are unreadable, repairing one zone keeps every other affected zone restricted until you recommission it. This includes zones that were offline during the repair. Saving a profile for one spa leaves other spas' profiles untouched.

Verified colours and effects appear in the native effect selector. White-only profiles have no effects selector. This integration does not provide arbitrary RGB or colour-temperature sliders.

| Profile | Brightness handling |
| --- | --- |
| Continuous | Sampled commands match across the tested range. |
| Stepped | Requests map upward to the next verified remotely reachable step (or the highest step). |
| Restricted | Clamp requested nonzero brightness to the verified sampled minimum/maximum. |
| Mode only | Activate the verified effect and monitor actual reported brightness, without claiming direct dimming. |
| Unverified | Treat dimming as unsupported until more evidence is collected. |
| Experimental | Explicit opt-in to attempt brightness commands for a mode-only recommendation; not verified. |

The representative steady-mode assessment applies to other supported steady modes. Every verified dynamic mode is assessed independently. A continuous classification is sampled evidence, not exhaustive proof. An effect can change the active colour mode to on/off while the overall zone still advertises brightness capability; frontend sliders may remain visible depending on the card.

The development J-375 demonstrated a white exterior zone with observed 33%, 66% and 100% levels. A different spa may have different or no dimming steps. The learned profile, not that example, controls mapping.

## Command staging and readback

A dimmable effect normally uses a combined mode/intensity command. Where commissioning has verified mode-only activation, an effect can be activated first and brightness adjusted as a separate confirmed stage. Mode-only effects use the verified activation approach and require matching effect with positive intensity rather than pretending requested intensity was achieved.

The command manager avoids forced OFF/static-colour detours during ordinary effect changes. Commissioning itself may switch lights off between tests. Uncommissioned dynamic effects have a conservative readback-only fallback for certain successful activations when brightness is not confirmed; this does not permanently classify a profile.

Inspect `actual_brightness_pct`, `actual_mode`, `effect_dimming` and `effect_dimming_profiles` for reported intensity and capabilities. Command status attributes distinguish pending targets from confirmed state.

Human-readable effect labels include Red, Green, Blue, Fast Wheel, Slow Wheel, Colour Loop and Colour Wheel. Legacy raw effect names are accepted by the integration's decoder, but HA state-string comparisons and frontend validation may need updated names.

Last confirmed supported mode and brightness can be remembered in the current session; persistent lighting memory across reloads is not implemented. Physical zone linkage is respected rather than compensated for. No additional lighting timer controls are provided.
