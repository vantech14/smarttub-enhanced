# Upstream baseline

Reference snapshot only; **not an installable custom integration**. Original HA manifest is unchanged and has no custom integration version. No HACS release yet.

- Home Assistant Core 2026.12.0: https://github.com/home-assistant/core/tree/7574142344f54a1d052918c7ecb7c5172f2a7dcb/homeassistant/components/smarttub
- Python SmartTub v0.0.47: https://github.com/mdz/python-smarttub/tree/243bb69974be00731dffdc54f7792551ce44b6e0
- Original manifest pins python-smarttub==0.0.47.

All 18 HA component files and its 12 test/snapshot files, plus Python library source, packaging metadata, README, licence and tests, were imported unchanged and verified against original Git blob SHAs. Python upstream workflow/configuration files and lockfile are not included; this is not a full repository mirror. HA tests require upstream test infrastructure. Tests have not yet been executed. No private spa logs imported.

Licences: Home Assistant Apache 2.0 (root LICENSE and upstream/home-assistant/LICENSE.md); Python SmartTub MIT (upstream/python-smarttub/LICENSE, Matt Zimmerman). Preserve notices when modifying or embedding.

## Verified source blob inventory

| Path | Original blob SHA |
| --- | --- |
| `custom_components/smarttub/__init__.py` | `51bb2be834d7894f449d932e532faa8888be03cd` |
| `custom_components/smarttub/binary_sensor.py` | `a4caad81290ff0d8ed3dfdf4d0ff052092e122ee` |
| `custom_components/smarttub/climate.py` | `c276b898d7cb75df253b602891ff45d0f0165a3b` |
| `custom_components/smarttub/config_flow.py` | `2fbf0a02d48725b42d186484ff6dcab5dc4e5cf0` |
| `custom_components/smarttub/const.py` | `14b25814cc4457c7bc567078b68a75971129600c` |
| `custom_components/smarttub/controller.py` | `17ef47192cb52c79af9cda657e2deb36c700c63c` |
| `custom_components/smarttub/diagnostics.py` | `d04939cac79ec8d118b87652dbd4174c5399cc3e` |
| `custom_components/smarttub/entity.py` | `bf45c2132a4fdc0da29da02a43479a627ca2e6dc` |
| `custom_components/smarttub/helpers.py` | `a6f2d09c38f18bf6cf89ff8593b16d2a216933ae` |
| `custom_components/smarttub/icons.json` | `f91a1746a881f5fd49977e5112817feaeb2d4fa6` |
| `custom_components/smarttub/light.py` | `8480a0eec13f4acd67c0487761797ed27e3aad09` |
| `custom_components/smarttub/manifest.json` | `c6efca1188229a9bcc3888118f632229f5e84ead` |
| `custom_components/smarttub/quality_scale.yaml` | `be8e14522e93ab27f43ad0c6bea27182b531fde5` |
| `custom_components/smarttub/sensor.py` | `a2a7e3f82a418153e23bfc2bd0356247e30cce50` |
| `custom_components/smarttub/services.py` | `b56c01a6533356ee33aa7e94e16dd77b5d6507e2` |
| `custom_components/smarttub/services.yaml` | `65bd4afb8b71320bd4f0dbb12dfa3d266e7efe98` |
| `custom_components/smarttub/strings.json` | `d797886363f5755fe010ae2ae611eb3b7b241516` |
| `custom_components/smarttub/switch.py` | `e6813b47199ecd9c720dc1e4e591f4b908c8783f` |
| `upstream/home-assistant/LICENSE.md` | `261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64` |
| `upstream/home-assistant/tests/components/smarttub/__init__.py` | `f76c4a227380e11c6a07bde61630c8da89cf2cc5` |
| `upstream/home-assistant/tests/components/smarttub/conftest.py` | `7e96bdaa18dfe1c5a4abd4be84b2cdbf50977e1e` |
| `upstream/home-assistant/tests/components/smarttub/snapshots/test_diagnostics.ambr` | `5dd19f2446173dfe0532230b62c3d570d0568cf4` |
| `upstream/home-assistant/tests/components/smarttub/test_binary_sensor.py` | `61a3e293452464fe56121aa2535ba7ababc955d1` |
| `upstream/home-assistant/tests/components/smarttub/test_climate.py` | `f7e21a460d49bd7d03aa2acb9f072810a8e6c26b` |
| `upstream/home-assistant/tests/components/smarttub/test_config_flow.py` | `beb39f319de021752e2cbe278d038385c3e782e6` |
| `upstream/home-assistant/tests/components/smarttub/test_controller.py` | `0c436a59f98f4df901ea0494e478e356fc5e69fc` |
| `upstream/home-assistant/tests/components/smarttub/test_diagnostics.py` | `bf23fc385ff1e3842eb63a27bc69a73dd7face16` |
| `upstream/home-assistant/tests/components/smarttub/test_init.py` | `5679348c7e7aca43958faa645eb3cfda5b1b936f` |
| `upstream/home-assistant/tests/components/smarttub/test_light.py` | `a3e4e4a5cf757292356cfeac491c016e40328491` |
| `upstream/home-assistant/tests/components/smarttub/test_sensor.py` | `9bdffb625347e56fdd662213a95c671d2ab8dba4` |
| `upstream/home-assistant/tests/components/smarttub/test_switch.py` | `7d071d3a33577a3d5238e92abe14a63359e78510` |
| `upstream/python-smarttub/LICENSE` | `71159d9215d5de9482ccf215129b7d8944354390` |
| `upstream/python-smarttub/pyproject.toml` | `713e90bb4b5f553930d97c1ab6a24f8cec202481` |
| `upstream/python-smarttub/pytest.ini` | `0fd281f36a6eb94951722dfa469cf8efe69f92cb` |
| `upstream/python-smarttub/README.md` | `fcc69defc034434e9d4fbe78a3219cfd9c1e1c0f` |
| `upstream/python-smarttub/requirements_tests.txt` | `87632b86f97fa459e193719d1f70403d168b4a38` |
| `upstream/python-smarttub/requirements.txt` | `6cb96b7d3feea0ef16288e68944fc2e1774b5481` |
| `upstream/python-smarttub/setup.py` | `254b98639f9b04c08b63cd7fa0c5d684234143e5` |
| `upstream/python-smarttub/smarttub/__init__.py` | `78475656e91c0b3fbc442de2e09563d43de67b76` |
| `upstream/python-smarttub/smarttub/__main__.py` | `58dc9fa2ce1f8eb1154d5c747abe9263280af44f` |
| `upstream/python-smarttub/smarttub/api.py` | `46ba5cd9acb523586e8519942255dde5f71abf29` |
| `upstream/python-smarttub/tests/__init__.py` | `e69de29bb2d1d6434b8b29ae775ad8c2e48c5391` |
| `upstream/python-smarttub/tests/conftest.py` | `996b41209c783c666c7ccaa85cfd3e5e7e7a7048` |
| `upstream/python-smarttub/tests/integration/test_real_api.py` | `da3292184a727b7ad97998f4dacb8f00491bb131` |
| `upstream/python-smarttub/tests/test_account.py` | `5a9f24f54a01dd8a31021acc02e0f154314efaf4` |
| `upstream/python-smarttub/tests/test_api.py` | `9e25e0af01522dfaa17b23e3aba88aec14148809` |
| `upstream/python-smarttub/tests/test_light.py` | `55ef780ea7ad304b4212697372d154f979aef9a8` |
| `upstream/python-smarttub/tests/test_pump.py` | `8bcb8ceefe8517b365032dea598bc9129ce08085` |
| `upstream/python-smarttub/tests/test_reminder.py` | `75906435e3cd78429abf49b912b989676bdd2166` |
| `upstream/python-smarttub/tests/test_spa.py` | `1ca69f0a45d74466940f9072953294525e4fa4ff` |

## Integration brand image

The README and Home Assistant integration use the original SmartTub Enhanced logo from `custom_components/smarttub_enhanced/brand/icon.png`.

Earlier builds used the SmartTub identification image from [Home Assistant Brands](https://github.com/home-assistant/brands/blob/master/core_integrations/smarttub/icon.png) (Git blob `b6188ad1c8c06fdfeea5f967f37db3c2c14229c9`). Product names and trademarks belong to their respective owners.
