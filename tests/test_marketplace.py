"""Install the actual release package with Home Assistant's Marketplace downloader."""

import asyncio
from functools import partial
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlparse
from zipfile import ZipFile

from homeassistant.components.marketplace.base import MarketplaceManager
from homeassistant.components.marketplace.exceptions import MarketplaceError
from homeassistant.components.marketplace.profiles import Endpoint
from homeassistant.components.marketplace.repositories.base import RepositoryManifest
from homeassistant.components.marketplace.repositories.integration import IntegrationRepository
from homeassistant.core import HomeAssistant

from tools.build_release_zip import COMPONENT, DOMAIN, ROOT, build_zip

REPOSITORY = "vantech14/smarttub-enhanced"
FILENAME = "smarttub_enhanced.zip"
MANIFEST = json.loads((ROOT / COMPONENT / "manifest.json").read_text())
TAG = f"v{MANIFEST['version']}"


class MarketplaceTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.target = self.root / COMPONENT
        manager = self.manager = Mock()
        manager.hass = HomeAssistant(str(self.root))

        # Execute filesystem jobs inline so the tests need no worker threads.
        def run_job(fn, *args):
            future = asyncio.get_running_loop().create_future()
            future.set_result(fn(*args))
            return future

        manager.hass.async_add_executor_job = run_job
        manager.core.config_path = str(self.root)
        manager.configuration.plugin_path = "www/community"
        manager.configuration.theme_path = "themes"
        manager.repositories.list_installed = []
        manager.async_save_file = partial(MarketplaceManager.async_save_file, manager)
        manager.async_download_file = AsyncMock()
        repo = self.repo = IntegrationRepository(manager, REPOSITORY)
        repo.data.domain = DOMAIN
        repo.data.last_version = TAG
        repo.content.path.local = repo.localpath
        repo.content.path.remote = COMPONENT.as_posix()
        repo.repository_manifest = RepositoryManifest.from_dict(
            json.loads((ROOT / "hacs.json").read_text())
        )
        # Simulate GitHub metadata and downloads. Marketplace chooses the URL,
        # backs up, extracts, validates and restores real files.
        repo.update_repository = AsyncMock()

    def test_my_home_assistant_button_and_download_target(self):
        readme = (ROOT / "README.md").read_text()
        redirects = re.findall(r"\]\((https://my\.home-assistant\.io/redirect/[^)]+)\)", readme)
        self.assertEqual(len(redirects), 1)
        link = urlparse(redirects[0])
        self.assertEqual(link.path, "/redirect/marketplace_repository/")
        self.assertEqual(parse_qs(link.query), {
            "owner": ["vantech14"], "repository": ["smarttub-enhanced"], "category": ["integration"]
        })
        asset = f"https://github.com/{REPOSITORY}/releases/latest/download/{FILENAME}"
        self.assertLess(readme.index(redirects[0]), readme.index(asset))
        self.assertLess(readme.index(asset), readme.index("## Installation"))

    def test_marketplace_shows_statistics_and_checks_without_install_buttons(self):
        header = (ROOT / "README.md").read_text().split("## Installation", 1)[0]
        start = "<!-- ha-marketplace:exclude-start -->"
        end = "<!-- ha-marketplace:exclude-end -->"
        self.assertEqual(header.count(start), 1)
        self.assertEqual(header.count(end), 1)
        before, hidden = header.split(start)
        buttons, after = hidden.split(end)
        self.assertIn("/redirect/marketplace_repository/", buttons)
        self.assertIn(f"/releases/latest/download/{FILENAME}", buttons)
        visible = before + after
        self.assertIn(f"/github/v/release/{REPOSITORY}", visible)
        for prefix in ("latest/", ""):
            self.assertIn(f"/github/downloads/{REPOSITORY}/{prefix}{FILENAME}.svg", visible)
        for workflow in ("hassfest", "validate", "command-tests", "thermal-tests"):
            self.assertIn(f"/actions/workflows/{workflow}.yaml/badge.svg?branch=main", visible)

    def test_release_refuses_mismatched_version(self):
        with self.assertRaises(ValueError):
            build_zip("v0.0.0", self.root)
        self.assertFalse((self.root / FILENAME).exists())

    async def install_package(self):
        package = build_zip(TAG, self.root)
        self.assertEqual(package.name, FILENAME)
        self.manager.async_download_file.return_value = package.read_bytes()
        await self.repo._async_write_version(version=TAG)
        self.manager.async_download_file.assert_awaited_once()
        request = self.manager.async_download_file.await_args.args[0]
        self.assertEqual(request.endpoint, Endpoint.GITHUB)
        self.assertEqual(request.path, f"{REPOSITORY}/releases/download/{TAG}/{FILENAME}")
        self.assertEqual(json.loads((self.target / "manifest.json").read_text()), MANIFEST)
        self.assertFalse((self.target / "custom_components").exists())
        self.assertEqual(self.repo.data.installed_version, TAG)
        for name in ("__init__.py", "api/api.py", "api/LICENSE", "brand/icon.png",
                     "services.yaml", "translations/en.json"):
            self.assertEqual((self.target / name).read_bytes(), (ROOT / COMPONENT / name).read_bytes())
        for name in ("LICENSE", "NOTICE"):
            self.assertEqual((self.target / name).read_bytes(), (ROOT / name).read_bytes())

    async def test_fresh_install(self):
        await self.install_package()

    async def test_upgrade_from_repository_archive(self):
        # Older tags have no zip_release setting and use GitHub's source archive.
        future = self.repo.repository_manifest
        self.repo.repository_manifest = RepositoryManifest.from_dict({})
        source = BytesIO()
        with ZipFile(source, "w") as archive:
            base = f"repo-1.2.2/{COMPONENT.as_posix()}"
            archive.writestr(f"{base}/manifest.json", json.dumps({**MANIFEST, "version": "1.2.2"}))
            archive.writestr(f"{base}/old.py", "old")
        self.manager.async_download_file.return_value = source.getvalue()
        await self.repo._async_write_version(version="v1.2.2")
        request = self.manager.async_download_file.await_args.args[0]
        self.assertEqual(request.path, f"{REPOSITORY}/archive/refs/tags/v1.2.2.zip")
        self.assertTrue((self.target / "old.py").exists())
        self.manager.async_download_file.reset_mock()
        self.repo.repository_manifest = future
        await self.install_package()
        self.assertFalse((self.target / "old.py").exists())

    async def test_failed_upgrade_restores_installed_files(self):
        self.target.mkdir(parents=True)
        self.repo.data.installed = True
        previous = self.target / "manifest.json"
        previous.write_text(json.dumps({**MANIFEST, "version": "1.2.2"}))
        nested = BytesIO()
        with ZipFile(nested, "w") as archive:
            archive.writestr(f"{COMPONENT.as_posix()}/manifest.json", json.dumps(MANIFEST))
        for payload in (None, b"truncated", nested.getvalue()):
            with self.subTest(payload_size=len(payload or b"")):
                self.manager.async_download_file.return_value = payload
                with self.assertRaises(MarketplaceError):
                    await self.repo._async_write_version(version=TAG)
                self.assertEqual(json.loads(previous.read_text())["version"], "1.2.2")
                self.assertFalse((self.target / "custom_components").exists())
