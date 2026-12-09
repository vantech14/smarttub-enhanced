"""Static checks for the independent SmartTub Enhanced integration."""
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "smarttub_enhanced"
assert sys.version_info >= (3, 14, 2), "Use Python >=3.14.2 for target HA"
manifest = json.loads((COMPONENT / "manifest.json").read_text())
assert manifest["domain"] == "smarttub_enhanced"
assert manifest["version"]
assert "python-smarttub" not in " ".join(manifest["requirements"]).lower()
assert (COMPONENT / "api" / "LICENSE").read_bytes() == (ROOT / "upstream/python-smarttub/LICENSE").read_bytes()
for name in ("__init__.py", "__main__.py"):
    assert (COMPONENT / "api" / name).read_bytes() == (ROOT / "upstream/python-smarttub/smarttub" / name).read_bytes(), name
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
