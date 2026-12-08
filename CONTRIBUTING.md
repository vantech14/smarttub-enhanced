# Contributing to SmartTub Enhanced

Thank you for helping improve SmartTub Enhanced. The project builds on Matt Zimmerman's original python-smarttub library and Home Assistant's SmartTub integration.

## Bug reports and compatibility

Use GitHub Issues. Include spa manufacturer, model and approximate year; controller/firmware if known; Home Assistant and integration versions; affected entity; expected and observed behaviour; and minimal redacted diagnostic evidence. For lighting, include the zone and commissioned effect/profile; for pumps, include reported type/speed and requested/confirmed state.

Do not upload raw diagnostics, tokens, credentials, serial numbers, account/spa IDs or personal information. Report vulnerabilities privately as described in SECURITY.md.

## Code contributions

Fork the repository, use a focused branch based on development and open a pull request against development. Explain the problem, implementation, compatibility impact and test results. Preserve configuration entries and entity identifiers wherever possible. Include tests for changed behaviour, document limitations and retain upstream licence and copyright notices.

Prefer evidence-based capability detection over model assumptions. Never treat HTTP acceptance as proof of physical operation, and never blindly retry a pump toggle. Keep optional diagnostics independent of normal controls.

Run relevant offline tests with a Python environment compatible with the declared HA minimum. Do not run live API tests without explicit permission. Report whether testing was mocked or performed on physical hardware. Never run a pump dry or induce a fault for testing.

The main branch holds release-ready code; upstream-baseline is the preserved source reference.
