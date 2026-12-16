# SmartTub Enhanced development

## Remaining work

The following items are open on `development`. Keep this list up to date and review the development notice in the README before release.

| Item | What remains | How to verify |
| --- | --- | --- |
| M2 · Primary filtration | A partial change sends other fields from the last poll. Decide whether to fetch the latest settings first. Until then, refresh spa status after changing filtration in the app. | Change the start time outside HA, then change only the duration in HA. Verify the start time is preserved. Also test two quick edits in HA. |
| Pump readback | Verify cloud timestamp updates after a manual change. An initial or repeated request that conflicts with earlier evidence can stop if timestamps are missing or delayed. | With supervision, compare the panel, app, reported pump state and update times after a manual change. Check command diagnostics before any further operation. |
| Two-speed pumps | The physical sequence is documented. The cloud sequence and reported capability still need supervised verification on real hardware. | Compare the reported state after each step with the panel. Stop on any discrepancy. See the [pump guide](PUMPS.md). |
| Energy estimates | Confirm the conversion factor on other models and regional supplies, and check live Energy Dashboard behaviour. | Compare completed UTC days against the app and verify how delayed corrections appear in HA. |

## Historical design and test plan

Status: historical design and test plan. V1.1.0 introduces a separate smarttub_enhanced domain; the replacement-domain goals below refer to V1.0.x. See INSTALLATION.md for the independent-domain migration guide. The original targets below are retained for provenance and may differ from the implemented 1.0.0 release; use the README, current user guides and changelog for actual behaviour. Target baseline Home Assistant Core 2026.12.0 and python-smarttub 0.0.47. See UPSTREAM.md for verified provenance.

## Goals and compatibility
- Replacement custom integration in custom_components/smarttub, domain smarttub; display name SmartTub Enhanced. Preserve config entries, device/unique IDs and automations wherever possible; verify migration and rollback before release.
- Standard HTTPS REST only. No MQTT or assumed push support. Embed the original API library with MIT attribution; keep HA Apache 2.0 notices. No private device data, authentication tokens, credentials or unredacted logs in repository.
- Preserve existing features unless an explicitly documented migration is needed. Keep baseline branch untouched; develop on development, release to main only after testing.

## 0.1.0 baseline
Adapt manifest and custom-integration packaging, translations and HACS metadata; embed library with minimal import/dependency changes. Audit HA-only imports/services and dependencies. Validate syntax, configuration flow, authentication, entity IDs, existing climate/sensor/binary_sensor/pump/light functionality and diagnostics. Provide backup, installation and rollback instructions. Do not present as tested until runtime validation.

## Command handling
Optimistic immediate UI updates with separate confirmed state, shared pending-confirmation status and per-command diagnostic context. Targeted GET lights/pumps for confirmation, initially 1s polling and 15s confirmation deadline (define deadline relative to accepted command). Coordinate requests, suppress stale updates, serialize conflicting writes, coalesce latest brightness (initial 400ms debounce) and avoid redundant mapped-level writes. HTTP 202 means accepted, not executed. Do not blindly retry toggle commands. Reconcile timeout/failure with authoritative readback, mark uncertainty, expose useful diagnostics. Test external changes and out-of-order responses. Operational fullStatus initially every 30s; reminders every 6h; optional debug every 60min; fault details on change and suitable periodic checks. Keep maintenance independent of operational refresh. Validate actual API load and rate limits; timings are provisional.

## Pumps
One controllable entity per physical jet pump. ONE_SPEED: switch. TWO_SPEED: select Off/Low/High. Other speeds only if verified. Circulation: read-only binary sensor. Existing toggle endpoint is not an absolute set command; reconcile intermediate states before any subsequent toggle. OFF→LOW→HIGH→OFF is a hypothesis requiring a real two-speed device test, not guaranteed. Document migration of two-speed switch automations.

## Lighting commissioning
Discover all groups dynamically and sort identifiable interior first, exterior last. Ask user to turn ALL lights off in official app immediately after discovery, confirm physically and via API before any writes. Warn other groups may illuminate; observe only target, monitor all groups in background. Test generic static modes and dynamic modes from original catalogue; simple Yes/No for intended physical output, no alternative colour mapping. Test ON separately. Between modes send OFF, require HTTP acceptance, initially 500ms gap then next mode; do not wait full confirmation unless needed. User must wait for actual physical settling. Do not conflate accepted commands and physical capability. Fix V3 missing colour in prompt. Distinguish explicit controller rejection from generic HTTP 5xx, and retry/skip ambiguous errors. Record accepted, physically verified, rejected and unresolved separately. Dynamic effect labels must describe intended visible behavior.
- Automatically test brightness using a verified static mode or ON; alternate high/low and repeat ambiguous probes from different confirmed baselines. Never accept a previous command's delayed readback as a rounded value; require suitable settling/freshness, and mark unconfirmed if ambiguous. User confirms visible brightness change. Do not OFF between ordinary brightness steps.
- Reset all lights OFF between groups; verify. Persist zone capability profiles and allow per-zone recommissioning. Unknown raw modes should not crash. Leave lights OFF on completion, verify; timer restoration not guaranteed, ask user to check previous settings.
- Native light entity per group. Use brightness-only color mode when no arbitrary RGB supported, effect selector only for verified static presets and effects. No unrestricted RGB/RGBW or temperature controls merely because API has fields. Exterior white-only example: ON/OFF plus 33/66/100 brightness, no effects. Map HA brightness to supported levels and remember last verified ON mode for groups where generic ON fails.
- Test directional linking, direct exterior override and subsequent interior changes. Default native linking; optional independence policy only after verification (restoring other group's setting may create a transient visible change). Timer mode separate and unverified; don't change pairing deliberately. Test multiple zones and unknown mode handling.

## Evidence from commissioning
Anonymized observations only (not raw logs): one tested J-375 has two light zones, two ONE_SPEED jets and read-only circulation. Interior prior dedicated test accepted all sampled brightness values exactly; V3 falsely classified it stepped because delayed previous values were accepted. Exterior test confirmed upward rounding at sampled values and boundary 67: 1–33→33, 34–66→66, 67–100→100 (inferred range from tested points), 0 off. Exterior ON physically verified; RGB modes not verified, FULL_DYNAMIC_RGB accepted but only white observed. Interior fast/slow wheel physically verified; nine static mode answers provisional because prompt omitted names (especially WHITE/AMBER require retest); generic ON rejected physically. Interior commands normally affect exterior; exterior OFF while interior ON confirmed; after explicit exterior ON, interior OFF left exterior ON in one test. Persistence of override and timer interactions unknown. API readback may lag physical operation by several seconds; no blanket assumption that accepted command is confirmed.

## Test and release gates
1. Installable unchanged-behavior baseline on target HA version; verify migration and rollback.
2. Unit tests for API/cache/command state, stale responses, failure/timeout and mapped brightness.
3. Real device test for one-speed pumps, lighting, linked behavior and command latency; independent control/timer and two-speed support remain provisional until tested.
4. Commissioning UX tests including missing/unknown groups, wrong color, partial failure, reconfigure, restart and safe cleanup.
5. Redact diagnostics and keep test logs free of secrets. Maintain changelog and attribution. Release to main only when relevant gates pass.
