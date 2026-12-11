# Upstream baseline

SmartTub Enhanced is based on these upstream versions.

- Home Assistant Core 2026.12.0: https://github.com/home-assistant/core/tree/7574142344f54a1d052918c7ecb7c5172f2a7dcb/homeassistant/components/smarttub
- Python SmartTub v0.0.47: https://github.com/mdz/python-smarttub/tree/243bb69974be00731dffdc54f7792551ce44b6e0
- Original manifest pins python-smarttub==0.0.47.

The original snapshot was verified against upstream Git blob SHAs. The v1.1.0 archive preserves the 21 upstream test and fixture files and their source hashes. SmartTub Enhanced's active regression suite lives under `tests/`. [Archived Home Assistant tests](https://github.com/vantech14/smarttub-enhanced/tree/a8aa45296ddc000d0de886b25b1fcac877dc4f79/upstream/home-assistant/tests) · [Archived Python SmartTub tests](https://github.com/vantech14/smarttub-enhanced/tree/a8aa45296ddc000d0de886b25b1fcac877dc4f79/upstream/python-smarttub/tests) · [Archived source inventory](https://github.com/vantech14/smarttub-enhanced/blob/a8aa45296ddc000d0de886b25b1fcac877dc4f79/docs/UPSTREAM.md#verified-source-blob-inventory)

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

## Integration brand image

The README and Home Assistant integration use the original SmartTub Enhanced logo from `custom_components/smarttub_enhanced/brand/icon.png`.

Earlier builds used the SmartTub identification image from [Home Assistant Brands](https://github.com/home-assistant/brands/blob/master/core_integrations/smarttub/icon.png) (Git blob `b6188ad1c8c06fdfeea5f967f37db3c2c14229c9`). Product names and trademarks belong to their respective owners.
