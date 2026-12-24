"""Check the optional J-375 view and its schedule against Home Assistant."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

import yaml
from homeassistant.components import input_boolean, input_datetime, input_number
from homeassistant.components.automation.config import PLATFORM_SCHEMA
from homeassistant.core import HomeAssistant

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "jacuzzi"


def load(name):
    return yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8"))


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


class DashboardTests(IsolatedAsyncioTestCase):
    async def test_schedule(self):
        HomeAssistant(self.enterContext(TemporaryDirectory()))
        helpers = load("helpers.yaml")
        for module in (input_boolean, input_datetime, input_number):
            module.CONFIG_SCHEMA({module.DOMAIN: helpers[module.DOMAIN]})
        automation = load("heater.yaml")
        PLATFORM_SCHEMA(automation)
        view = load("view.yaml")
        self.assertEqual(len(view["sections"][0]["cards"]), 6)
        ids = {row["entity"] for row in walk(view) if "entity" in row}
        expected = {f"{domain}.{key}" for domain in helpers for key in helpers[domain]}
        self.assertEqual({key for key in ids if key.startswith("input_")}, expected)
        for key in expected:
            self.assertIn(key, str(automation))
        self.assertTrue(all(key in expected or ".jacuzzi_j_375_" in key for key in ids))
        for branch in automation["actions"][0]["choose"]:
            self.assertIn(branch["sequence"][0]["target"]["entity_id"], ids)

    def test_dashboard_dependencies_and_resets(self):
        rows = list(walk(load("view.yaml")))
        self.assertEqual(
            {r["type"] for r in rows if r.get("type", "").startswith("custom:")},
            {"custom:stack-in-card", "custom:button-card"},
        )
        buttons = [r for r in rows if r.get("entity", "").startswith("button.jacuzzi_j_375_reset_")]
        self.assertEqual(len(buttons), 4)
        for button in buttons:
            action = button["tap_action"]
            self.assertTrue(action["confirmation"]["text"])
            self.assertEqual(action["perform_action"], "button.press")
            self.assertEqual(action["target"]["entity_id"], button["entity"])
