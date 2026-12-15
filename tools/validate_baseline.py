"""Static checks for the independent SmartTub Enhanced integration."""
import ast
import json
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "smarttub_enhanced"
assert sys.version_info >= (3, 14, 2), "Use Python >=3.14.2 for target HA"
manifest = json.loads((COMPONENT / "manifest.json").read_text())
assert manifest["domain"] == "smarttub_enhanced"
assert manifest["version"]
# Keep each UI selector scoped to its entity platform and action capability.
actions = yaml.safe_load((COMPONENT / "services.yaml").read_text(encoding="utf-8"))
platforms = {
    "set_primary_filtration": "sensor",
    "set_secondary_filtration": "sensor",
    "snooze_reminder": "binary_sensor",
    "reset_reminder": "binary_sensor",
}
assert actions.keys() == platforms.keys(), actions.keys()
for action, platform in platforms.items():
    selector = actions[action]["target"]["entity"]
    assert selector["integration"] == manifest["domain"], action
    assert selector["domain"] == platform, action
    assert selector["capabilities"]["smarttub_enhanced_actions"] == [action], action
assert "python-smarttub" not in " ".join(manifest["requirements"]).lower()
assert (COMPONENT / "api" / "LICENSE").read_bytes() == (ROOT / "upstream/python-smarttub/LICENSE").read_bytes()
assert (COMPONENT / "api/__init__.py").read_bytes() == (ROOT / "upstream/python-smarttub/smarttub/__init__.py").read_bytes()
# Keep the upstream command-line client outside the Home Assistant package.
assert not (COMPONENT / "api/__main__.py").exists()
if manifest["version"] in ("0.1.0", "0.2.0", "0.3.0", "0.4.0"):
    assert (COMPONENT / "api/api.py").read_bytes() == (ROOT / "upstream/python-smarttub/smarttub/api.py").read_bytes()
# Starting with 0.5.0, api.py intentionally differs: unknown-light-mode tolerance.
count = 0
for path in COMPONENT.rglob("*.py"):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    compile(tree, str(path), "exec")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(a.name.split(".")[0] == "smarttub" for a in node.names), path
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            assert (node.module or "").split(".")[0] != "smarttub", path
    count += 1
for path in COMPONENT.rglob("*.json"):
    json.loads(path.read_text(encoding="utf-8"))
assert "[%key:" not in (COMPONENT / "translations/en.json").read_text()
assert json.loads((ROOT / "hacs.json").read_text())["homeassistant"] == "2026.12.0"
print(f"Static baseline checks passed: {count} Python files. Runtime not tested.")
