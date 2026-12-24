# Changelog

## 1.2.5 — Maintenance, filtration and heating

- Set primary filtration start and duration and choose Away, Frequent or Infrequent for supplemental filtration. Check the reported settings before repeating an unconfirmed change.
- Reset individual maintenance reminders after servicing. Filter Clean can calculate remaining days locally from a reported start date and interval when the cloud reports zero.
- Select Auto, Night or Day on the thermostat. Update existing preset calls and conditions from `none` to `auto` and `eco` to `night`. Review `ready` individually as there is no direct equivalent. Smart schedules remain in the SmartTub app.
- Add an optional [Jacuzzi dashboard, schedule helpers and heater automation](https://github.com/vantech14/smarttub-enhanced/tree/v1.2.5/examples/jacuzzi). The view requires Stack In Card and Button Card. Existing dashboards and automations are left in place.

## 1.2.4 — Marketplace badges

- Show the latest GitHub release, latest and total ZIP downloads, HACS and Hassfest validation, and command and thermal regression results on the Marketplace page.
- Keep the installation buttons and instructions at the top of the GitHub README. Spa controls, polling and stored data are unchanged.

## 1.2.3 — Marketplace installation

- Marketplace now installs the same `smarttub_enhanced.zip` available from GitHub Releases. GitHub counts downloads of this file, including updates and repeat downloads.
- Move the My Home Assistant button to the top of the README and update manual installation instructions for the new ZIP layout.
- No changes to spa controls, polling, settings or stored data. No telemetry was added to the integration.

## 1.2.2 — Wi-Fi diagnostics

- Populate the existing Wi-Fi network name sensor from the last reported SSID, with a connection timestamp attribute when supplied.
- Provisionally read Wi-Fi signal strength from `lastWifi.strength` as a percentage (0–100); keep missing or invalid readings unknown and do not infer the active connection type. No new entities or API requests.
- Leave maintenance reminders and their existing `days` attributes unchanged.

## 1.2.0 — Polling and diagnostics

- Use independent per-spa status and reminder schedules. Poll status every minute with adaptive backoff, reminders every six hours and optional hardware hourly. Retire the hardware interval option.
- Add diagnostic buttons for status and reminders alongside the existing hardware refresh. Recover failed discovery independently.
- Slow command readbacks progressively during delays and respect server retry instructions. Retain existing queues, commissioning profiles and write safeguards.
- Add Stale response, Last spa status update and Spa status age. Separate cloud success from suspected cached data in diagnostics and thermal learning. Separate thermal freshness rejections from failed polls and reset response streaks during outages. Automated regression and validation checks passed on the development candidate; physical spa validation has not been independently verified.

## 1.1.5 — Documentation and attribution

- Simplify the README and move the safety notice to the bottom.
- Add a NOTICE file recognising vantech14 contributions and preserving upstream attribution.
- Align the integration manifest with the release version. No functional code changes relative to the v1.1.4 tag.

## 1.1.4-dev.1 — Thermostat confirmation and recovery

- Extend the command manager to temperature and heat-mode settings, using the existing configurable debounce and confirmation timings (3 and 30 seconds by default).
- Show requested thermostat settings immediately and serialize writes for temperature and heat mode. Confirm with two successive matching readings from the same endpoint. Use `/status` when `fullStatus` omits the setting.
- Restore the last confirmed setting on failure, preserve the latest observation for troubleshooting, and refresh the coordinator in the background. Stable readback in regular polls resolves uncertain settings and unlocks integration options. Newer explicit requests reconcile uncertain writes before sending an update.
- Create a Home Assistant persistent notification for unconfirmed temperature commands, including scheduled automation requests. Show the requested and reported targets, confirmation result and available endpoint diagnostics; retain one alert per spa/entry until manually dismissed, replacing it on a subsequent failure. Do not imply the physical spa rejected a command when the API may have returned incorrect data.
- Extend CI to run the full regression suite on the minimum supported Home Assistant version. Live device validation is pending.
- Add an original SmartTub Enhanced logo to the repository README.

## 1.1.3 — Temperature-led thermal learning

- Retain temperature references across heater transitions and unchanged readings. Learn from distinct source timestamps and a minimum 0.5°C change over 15 minutes to 48 hours, including slow summer cooling and short heating cycles.
- Publish provisional rates after one credible interval, retaining the rolling 14-day median and existing stored observations. Heater activity supplies evidence for warming and excludes significantly heated cooling intervals. Rates are net observed changes, not instantaneous heater output.
- Keep offline, stale-status, poll-gap and restart protection. Separate the longer learning window from stricter live ETA freshness checks.
- Expose reference timestamps, heater evidence, observation counters and provisional status in existing diagnostics. No added API requests or changes to equipment control, entity IDs or storage keys.
- Extend offline regression tests. Live spa validation pending.

## 1.1.2 — Thermal learning compatibility

- Learn from successful operational snapshots even if legacy online status and timestamp are absent. Explicit offline reports, stale status or water data, invalid heater states and failed operational polls remain protected.
- Allow distinct temperature observations up to six hours apart, retaining the 15-minute minimum, median calculation and existing 14-day storage. Positive heating ETA requires a temperature sample no older than 90 minutes.
- Expose learning status and rejection counters in sensor attributes and downloadable diagnostics. No additional API requests, entity ID changes or recommissioning.
- Add offline regression tests for missing legacy status, sparse cooling samples, stale data and interrupted communication. Live spa validation pending.

## 1.1.1 — Marketplace validation compatibility

- Order manifest keys to comply with Hassfest requirements.
- Remove explicit aiohttp and PyJWT requirements from the manifest because Home Assistant supplies these dependencies. Imports and runtime behaviour are unchanged.
- Add HACS and Hassfest validation workflows for Marketplace catalogue submission. The integration retains its independent `smarttub_enhanced` domain. Validation and release pending.

## 1.1.0 — Independent integration

- Move the installable component to `custom_components/smarttub_enhanced` and register its own domain, device identifiers, custom actions and storage namespace. The display name remains SmartTub Enhanced. The separate domain avoids overriding the built-in integration and is intended to simplify Marketplace installation and future catalogue submission; acceptance is not guaranteed.
- Require disabling a matching legacy SmartTub entry before setup. Offer explicit opt-in copying of its settings and available stored energy and thermal history without deleting the source or overwriting destination stores.
- Package the existing SmartTub identification icon locally for the independent domain.
- Warn in the migration wizard and installation guide that retained legacy entity registry entries can cause `_2` or other numeric suffixes. Advise users to check and reconcile entity IDs after setup.
- Update tests, packaging checks and migration documentation. Existing entity/device registry entries, recorder statistics and dashboards are not automatically reassigned. The maintainer reported successful manual migration on a Jacuzzi J-375, including manual correction of duplicate entity IDs. Full regression, rollback and Marketplace domain-change upgrades have not been independently validated. See the installation guide before upgrading.

## 1.0.1 — Energy sensor cleanup

- Remove the Estimated energy today sensor: the official app shows completed days on the development J-375 and current-day API records have not been verified. Clean up its obsolete entity registry entry only for the matching SmartTub config entry. Update any dashboards or automations that used it.
- Retain existing daily/monthly query windows, fixed conversion factor 22, hourly daily polling, six-hour monthly polling and completed-day cumulative accounting. Update documentation and translations. Offline energy regression tests are included; execution was not independently verified for that release. Live migration testing was pending.

## 1.0.0 — First public release

First public-release version of SmartTub Enhanced, promoted from the maintainer-tested 0.8.3 build. No functional changes to equipment control, polling or learning algorithms in this promotion.

- Guided four-stage lighting commissioning with physical mode verification, automated dimming assessment, per-zone profiles and effect-specific capability recommendations.
- Discovered pump entity types, single-speed switches, provisional staged two-speed selection, and read-only circulation status.
- Optimistic controls, independent pump/light command queues, debounce, preflight checks, targeted confirmation and dynamic command-state icons.
- Existing thermostat, filtration, reminder and supported fault/cover functionality, plus dedicated temperature and target sensors.
- Optional estimated energy summaries and persistent completed-day cumulative energy accounting, with fixed factor 22, hourly daily history and six-hour monthly history.
- Optional persistent heating/cooling history and estimated time to setpoint.
- Cellular diagnostics, provisional Wi-Fi sensors, optional uptime diagnostics and manual refresh, plus downloadable request statistics and command history.
- Public-facing installation, commissioning, control and diagnostic guides, upstream attribution, community contribution and security reporting guidance.

Compatibility: the maintainer reports the 0.8.3 build works on the development Jacuzzi J-375. The complete HA regression suite, public HACS installation, other spa models, real two-speed pump operation, Wi-Fi response schema and live Energy Dashboard behaviour are not independently validated. The energy factor is app-validated on J-375 only. Estimates are not real-time metering. See README and detailed guides for limitations.


## 0.8.3 — hourly energy polling

- Increase fixed daily energy history polling from 30 to 60 minutes. Monthly history retains its six-hour cadence, with no change to operational polling or conversion factor 22. Routine energy request count decreases from approximately 52 to 28 per day per spa, excluding startup, retries and missing-record recovery.
- Add a prominent PLEASE BE PATIENT notice to the dimming preparation and active commissioning progress screens, with instructions to leave the wizard open. No change to the assessment algorithm or timing.
- Update configuration descriptions and fixed-interval offline regression assertion. Live Home Assistant validation pending; public beta candidate.

## 0.8.2 — fixed energy settings

- Remove the user-adjustable energy conversion factor and daily energy interval from Configure. Runtime uses factor 22 and a 30-minute daily energy interval, independent of legacy options. Monthly history remains on its six-hour schedule. Separate energyUsage requests share the authenticated client session with normal fullStatus polling.
- Preserve existing factor-22 cumulative ledgers and refuse incompatible stored factors rather than silently changing accumulated statistics. Legacy settings are stripped when the energy/thermal options are next saved. Factor 22 is app-validated on J-375 only.
- Keep the independent energy and thermal enable switches. No changes to commissioning, lighting controls or thermal learning. Offline test updated; runtime validation pending.

## 0.8.1 — energy monitoring, temperature learning and diagnostic cleanup

- Remove obsolete network connection type and technology sensors and their registry entries only for this config entry. Retain provisional Wi-Fi sensors. Uptime sensors use hours and expose formatted days/hours/minutes and raw seconds attributes; preserve user-selected unit overrides.
- Opt-in independent energy coordinator: daily/weekly/monthly/yearly estimated energy at app-equivalent factor (22 verified for J-375), UTC, no missing-as-zero. Persistent completed-day cumulative ledger from first full UTC day, with idempotent corrections and bounded gap recovery. No historical statistics import; no equipment energy breakdown or live power until supported. Factor locked after enabling to avoid rescaling statistics. Cumulative TOTAL sensor intended for Energy Dashboard, live validation pending.
- Dedicated water temperature and target sensors plus optional timestamp; optional persistent thermal rate learning, heating/cooling rate, minutes to setpoint and ready timestamp. Use distinct sensor timestamps and uninterrupted observed heater states, no new operational API requests; estimates unavailable until sufficient history and current conditions permit. No changes to controls or lighting memory.
- Optional API/storage failures are isolated from regular device control. All 11 new energy and thermal calculation tests passed locally against staged source and test files with matching Git blob hashes. Home Assistant runtime, full regression suite, registry migration and Energy Dashboard validation pending.

## 0.8.0 — presentation and network diagnostics

- Capitalise light effect labels and use reported interior/exterior zone names with numbered fallback for duplicate types. Preserve unique IDs, old command aliases (including colorloop), existing profiles and all command/commissioning behaviour. State-based automations may need updated effect names.
- Add disabled-by-default cellular strength/quality (%), operator, country and signal timestamp sensors using existing fullStatus. Reserve unknown-valued Wi-Fi SSID/strength, active connection and technology sensors; no guessed mapping or failover inference.
- Add module, network and controller uptime sensors (seconds) through a separate per-spa optional debugStatus coordinator, configurable at 5/15/30/60 minutes (15 default if enabled). Disabled polling makes no automatic debugStatus requests. Manual refresh button is disabled by default and can retry failed hardware polls. Optional failures do not affect operational updates.
- No energy, runtime, thermal or expanded performance features in this milestone. No persistent lighting memory or expanded diagnostic downloads. Six new offline network/hardware tests passed against byte-identical staged files (Git blob hashes verified). Lighting profile regression and live HA validation pending.

## 0.7.2 — recommended remote-dimming capabilities

- Scan 100, 66, 33, 1 and 50% for every assessed mode, regardless of type. Distinguish stable ignored writes from read/write errors and endpoint disagreement. Expand responsive scans and recall exact levels; support rounding and exact-step-only control. Recommend mode-only only when activation is verified and multiple distinct brightness requests leave both endpoints unchanged; incomplete tests remain unverified.
- Review and accept recommendations, repeat, disable dimming or explicitly override mode-only with experimental brightness attempts. Store evidence and recommendation separately from effective setting. Existing profiles remain readable; recommission to obtain new results.
- Report active ONOFF for limited effects, retain zone supported modes and actual brightness diagnostic attribute. Shorter effect labels; original raw effect strings accepted by the integration decoder. HA native UI behaviour and automation migration need live validation.
- Uncommissioned dynamic-effect activation may confirm mode alone after a clean, stable mismatch corroborated by both endpoints. This does not persist a capability or mark requested brightness confirmed; subsequent in-place brightness attempts remain possible. No forced OFF or static-colour detour. Existing pump logic unchanged.
- Offline tests updated; full suite and live HA validation pending.

## 0.7.1 — effect-specific dimming commissioning

- One automated end-stage scan per zone: representative static RED (or another verified steady mode) and all verified dynamic effects. Test extremes and midpoint, then additional sampled levels if a response is observed; ambiguous samples can be retried from a known anchor. Record mode-only activation when verified, combined brightness probes, and continuous, stepped, restricted or unverified capabilities. Readback-only acceptance is explicitly distinguished from physical observation.
- Keep native light entities; map requested brightness per effect and confirm actual state. Unverified effects accept mode selection without claiming dimming; no hardcoded 60% and no intensity-only fallback. Existing commissioned dynamic modes require recommissioning to enable dimming. Legacy named profiles remain supported.
- Remove deliberate OFF/full-brightness reset during normal effect changes; verified mode-only activation may be followed by a combined brightness command when necessary. Preserve queued explicit lighting OFF after failed brightness command; fresh stable readback still required. Pump logic unchanged.
- Existing commissioning initial all-off gate, physical mode tests, cancellation cleanup and final all-off check remain. Native slider is not a discrete per-effect control; backend maps supported levels. Timer and independence deferred. Tests updated; live HA validation and offline execution pending.

## 0.7.0 — API monitoring and command history

- Instrument existing HTTP requests, including authentication and automatic reauthentication. Aggregate account-session statistics by method and sanitized endpoint, rolling 1440 minute buckets, response duration, HTTP statuses, failures and interruptions. No additional API requests.
- Per spa, expose two enabled diagnostic entities (API connectivity and last successful communication), based on the most recent operational fullStatus response, independent of cached state and spa online flag. Optional response time sensor disabled by default. Network errors now follow existing bounded stale-data handling.
- Retain last 100 executed pump/light queue requests per spa, including previous cached state, requested/final readback, outcome, queue/execution timings and staged lighting details. Coalesced unsent requests are not execution records.
- Include telemetry and history in downloadable diagnostics, expand common sensitive-key redaction, suppress raw successful HTTP response/account/login debug logging. Statistics/history reset on reload/restart. Timer, independent control, debugStatus polling and persistent light memory deferred. Five offline telemetry tests passed against exact staged blobs; command history tests and HA runtime validation pending.

## 0.6.7 — remove redundant pending entity

- Remove the aggregate waiting-for-command-confirmation binary sensor from entity discovery and translations. On setup, remove only the legacy registry entry with the matching SmartTub unique ID and config entry ID.
- Preserve the backend command manager, per-device dynamic icons, individual attributes and downloaded diagnostics unchanged. Existing references to the removed sensor in user dashboards or automations must be removed or replaced.
- Exterior timer and persistent lighting independence remain unverified and are not implemented. Staged RGB control from 0.6.6 remains unchanged; runtime validation pending.

## 0.6.6 — staged RGB commands

- Confirm OFF before switching an illuminated RGB effect, activate at 100%, confirm mode, then apply and confirm requested brightness. Superseded stages are skipped. White and pump commands remain direct.
- Same-mode RGB brightness uses the original payload first. If accepted but unconfirmed, both endpoints show unchanged baseline and two more matching readings confirm it, try one experimental intensity-only PATCH. No fallback after a transport error or contradictory readback. Real hardware support not established.
- Record stage details and fullStatus comparison on failed stages. Timeout is per stage. Mode transitions can briefly go dark or full bright and affect linked lights.
- Global command pending diagnostic entity disabled by default for new registrations. Existing entity can be disabled manually; icons and queue do not depend on it. Runtime and tests pending.

## 0.6.5 — sequential command reliability and native feedback

- Owner confirmed 0.6.4 commissioning worked; intermittent rapid-change confirmation warnings remain.
- Per-device trailing debounce (default 3 s, configurable 0–5 s), separate serialized pump/light queues, latest target retained. Two consecutive matching targeted reads required, default 30 s confirmation timeout (15–60 s configurable).
- Dynamic native icons and individual command attributes: debounce, queued, awaiting confirmation, failed; restore normal icon after confirmed outcome. Global pending sensor retained.
- On unresolved write, drop same-device queued follow-up and record uncertainty. A new explicit pump request requires matching previous expected state before another toggle. Absolute light requests can recover from stable actual readback after timeout; no guarantee cloud commands cannot arrive late. No automatic repeat of ambiguous writes.
- Log actual reported state, write/confirmation times, readback errors and discarded target. Add Configure menu for commissioning or command timing. Existing profiles/IDs retained. Uncertainty is in-memory only. Runtime and automated test execution pending.

## 0.6.4 — colour capability shortcut and question-first layout

- Ask per zone whether the lights can change colour. No tests generic ON, then WHITE only if ON is not verified; proceed straight to steady dimming baseline when verified. Yes/Not sure retain full mode discovery.
- White-only profiles disable the effects selector even if WHITE is the supported API mode. Persist the declared capability alongside measured results.
- Physical test question is the schema field label immediately above short Yes/No/Repeat choices, independent of translated descriptions. API errors retain No/Repeat/Unsure; no positive verification on a failed write.
- Existing saved profiles remain compatible. No changes to brightness scanning or native linking. Runtime validation and regression test execution pending.

## 0.6.3 — explicit commissioning results and error observations

- Owner reported missing titles/descriptions on the new mode error and automatic scan review dialogs in 0.6.2. Both translation keys exist in the source; actual rendering cause not confirmed (stale frontend resources are a possibility).
- Include zone, tested mode and test position directly in the available answer labels; retry label includes API error. Distinguish an observed no-change/no-output result from an unsure/unresolved skip. Preserve API errors as nonverified outcomes.
- Present concise detected dimming type and verified stepped levels in the description AND accept choice; no detailed sample list on the review screen. Raw samples remain in saved profile diagnostics. Repeat capability in the final zone confirmation.
- Add summary regression test; no change to physical commands or brightness classification. Runtime and automated test execution pending.

## 0.6.2 — automatic dimming and clearer commissioning screens

- Owner reported 0.6.1 worked on both lighting zones.
- Separate zone, mode, progress, API result and physical instructions using Markdown paragraphs; rejected command screen no longer requests physical verification.
- Retain steady 100% and visibly dimmer low-level checks. Scan the remaining nine brightness points automatically through Home Assistant's native progress flow. Retry ambiguous values once from a verified baseline; leave unresolved values unconfirmed, never invent brightness support.
- Present requested versus reported levels, classification and steps in a review screen before saving. On flow removal, cancel the scan and attempt all-off cleanup.
- Added mocked automatic scan tests; runtime and test execution pending.

## 0.6.1 — commissioning UX and steady dimming fix

- Owner reported static colour and dynamic effect prompts worked, but brightness testing used slow RGB.
- Separate numbered stages per zone (10 static/ON, 6 effects, 11 brightness, review); show within-stage progress, add explicit transitions into dynamic and dimming tests.
- Prefer RED for interior and ON for exterior. Offer a retest of unresolved preferred mode or explicit selection of another verified steady mode. Never test brightness with a dynamic mode. Re-establish and physically verify full brightness before the low-level test.
- Save brightness test mode in profile diagnostics. Runtime validation and offline test execution pending.

## 0.6.0 — guided lighting commissioning preview

- Discover zones from operational API data; commission all or one on a selected spa, interior first/exterior last where identified.
- Require physical and API all-off verification before any test writes. Test static colours, generic ON and dynamic effects with per-mode physical answers, retry/skip on errors, and targeted mode readback. Exclude timer mode.
- Alternating high/low brightness probes with stable readback; reject unchanged nonmatching baseline, require visible dimming confirmation, derive sampled continuous or verified stepped profile conservatively. Retry unresolved samples or fall back to on/off.
- Persist per-zone results in config entry options; reload on save and retain existing light IDs. Existing 0.5.0 manual profiles remain readable, no automatic model selection.
- Exclusive per-spa lighting lock, bounded best-effort all-off cleanup on cancellation, inactivity or unload. Manual app operation remains possible; disable interfering automations. No guaranteed cleanup after power/network loss.
- Native linking retained; independent control, timer and full per-effect dimming validation deferred. V0.5.0 not separately runtime-tested; combined runtime test pending.

## 0.5.0 — lighting capability development preview

- Owner reported 0.4.0 working on HA 2026.12.0.
- Per-zone opt-in profiles via Configure; legacy default preserves uncommissioned controls. No automatic model/zone assumptions.
- Interior example: seven known static colours and two observed wheel effects; WHITE/AMBER excluded pending verification. Exterior example: ON/OFF, 33/66/100% upward brightness mapping, no effect or RGB control. Generic white on/off profile available.
- Retain confirmed supported mode and brightness during current integration session; brightness adjustments do not reset colour. Unknown raw mode tolerated in the vendored parser.
- No guided physical commissioning or independent linking policy yet. Runtime testing pending.

## 0.4.0 — pump capability development preview

- Create one entity per reported pump: single-speed jet/blower switch, two-speed selector (Off/Low/High), circulation or unverified speed read-only running status.
- Retain single-speed switch unique IDs. Entity domain changes for circulation and two-speed pumps require dashboard/automation migration; old switch registry entries may remain unavailable. No destructive registry edits.
- Two-speed toggle cycle is provisional; confirm each expected intermediate state before further toggles, stop on ambiguity and never retry a failed toggle blindly.
- Log lighting zone, target mode/intensity and HTTP response status where available, without raw API response content (issue #1 remains open).
- 0.3.0 owner runtime test successful except one rapid ON/OFF/ON lighting warning. 0.4.0 runtime validation and actual two-speed hardware testing pending.

## 0.3.0 — command confirmation development preview

- Owner reported 0.2.0 working as expected on HA 2026.12.0.
- Optimistic single-speed jet pump and light control with per-spa endpoint queues, targeted readback and pending command diagnostic sensor.
- Keep confirmed and desired state separate; reject overlapping stale fullStatus snapshots; reconcile failures without automatically retrying pump toggles.
- Light brightness debounce and latest queued target coalescing. No capability-dependent brightness mapping until commissioning; existing unsupported light modes remain unsupported.
- Multi-speed and circulation control retain upstream behavior until their dedicated migration. No change to climate command paths.
- Runtime validation pending.

## 0.2.0 — polling development preview

- Operational fullStatus refresh every 30 seconds; reminder refresh every six hours in an independent coordinator, plus after reset/snooze actions.
- Cache active fault details for five minutes; refresh on code changes and retry failed detail requests after 30 seconds. Fault detail request is bounded to five seconds and remains inline during a fault; current fault code remains authoritative.
- No change to pump/light command confirmation or entity identifiers. Optional debug polling not enabled.
- V0.1.0 reported working by the owner on HA 2026.12.0; detailed test matrix not independently verified. V0.2.0 runtime validation pending.

## 0.1.0 — development preview

- Adapt HA Core 2026.12.0 SmartTub component for standalone custom loading.
- Vendor python-smarttub 0.0.47, retaining its MIT licence; replace external library imports with relative imports.
- Declare original library dependencies and add English translations, HACS metadata and manual installation/rollback guidance.
- No deliberate change to control behaviour, polling, configuration schema or identifiers.
- Runtime validation pending; not a stable release.
