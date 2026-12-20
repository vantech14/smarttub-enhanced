"""Build the ZIP that Marketplace extracts into custom_components/smarttub_enhanced."""

import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "smarttub_enhanced"
COMPONENT = Path("custom_components") / DOMAIN


def build_zip(tag: str, destination: Path) -> Path:
    """Package the checked-out release. Only include tracked integration files."""
    manifest = json.loads((ROOT / COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    filename = f"{DOMAIN}.zip"
    if manifest["domain"] != DOMAIN or tag != f"v{manifest['version']}":
        raise ValueError("Release tag or domain does not match manifest.json")
    if hacs.get("zip_release") is not True or hacs.get("filename") != filename:
        raise ValueError("hacs.json must select the packaged release ZIP")

    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", COMPONENT.as_posix()], cwd=ROOT
    ).decode("utf-8").split("\0")
    package = destination / filename
    with ZipFile(package, "x") as archive:
        # Fixed timestamps allow comparison with builds from other checkouts.
        for path in filter(None, tracked):
            member = Path(path).relative_to(COMPONENT).as_posix()
            archive.writestr(ZipInfo(member), (ROOT / path).read_bytes(), ZIP_DEFLATED)
        for name in ("LICENSE", "NOTICE"):
            archive.writestr(ZipInfo(name), (ROOT / name).read_bytes(), ZIP_DEFLATED)
        for name in ("manifest.json", "__init__.py", "api/LICENSE", "translations/en.json"):
            archive.getinfo(name)
    return package


if __name__ == "__main__":
    build_zip(sys.argv[1], Path(sys.argv[2]))
