"""Public GitHub release access and offline installation in an isolated profile."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request
from zipfile import ZipFile

from starter import packages


def archive(kind):
    buffer = BytesIO()
    app = packages.resources(kind)
    entry = "out/main/ide.js" if kind == "ide" else "starter/main.cjs"
    with ZipFile(buffer, "w") as package:
        package.writestr(packages.executable(kind), b"example")
        package.writestr(f"{app}/{entry}", b"")
        package.writestr(f"{app}/package.json", json.dumps({
            "name": f"better-tools-{kind}", "version": "1.2.3", "main": entry,
        }))
    return buffer.getvalue()


class StarterDownloads(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = packages.Store(self.root / "profile")
        # The computer of a developer may have a proxy of its own.
        self.enterContext(patch.object(packages.proxy, "getproxies", return_value={}))
        self.enterContext(patch.dict("os.environ", ZCODE_DATA_BASE_DIR=str(self.root / "profile")))
        self.open = self.enterContext(patch.object(packages.proxy, "build_opener")).return_value.open

    def test_anonymous_install(self):
        for kind in ("ide", "starter"):
            with self.subTest(kind=kind):
                data = archive(kind)
                digest = sha256(data).hexdigest()
                asset = dict(id=42, name=f"better-tools-{kind}-1.2.3-{packages.TARGET}.zip",
                             digest="sha256:" + digest)
                release = dict(draft=False, prerelease=False, assets=[asset])
                self.open.side_effect = [
                    BytesIO(json.dumps([dict(release, draft=True), dict(release, prerelease=True)] * 50).encode()),
                    BytesIO(json.dumps([release]).encode()),
                    BytesIO(data),
                ]
                self.open.reset_mock()
                self.store.install("", kind, "1.2.3", digest)
                requests = [call.args[0] for call in self.open.call_args_list]
                base = "https://api.github.com/repos/Xelgo/better-tools/releases"
                self.assertEqual([r.full_url for r in requests], [
                    base + "?per_page=100&page=1", base + "?per_page=100&page=2", base + "/assets/42",
                ])
                self.assertEqual(requests[-1].get_header("Accept"), "application/octet-stream")
                for req in requests:
                    self.assertFalse(req.has_header("Authorization"))
                state = self.store.snapshot()
                path = state["starterPath"] if kind == "starter" else state["ide"]["1.2.3"]
                self.assertTrue(Path(path).is_file())

    def test_offline_checksum_and_cleanup(self):
        data = archive("ide")
        digest = sha256(data).hexdigest()
        path = self.root / f"better-tools-ide-1.2.3-{packages.TARGET}.zip"
        path.with_suffix(".zip.sha256").write_text(digest, encoding="ascii")
        path.write_bytes(data[:-1])
        with self.assertRaisesRegex(ValueError, "Контрольная сумма"):
            self.store.install(self.root, "ide", "1.2.3", digest)
        self.assertFalse(self.store.file.exists())
        self.assertFalse(list(Path(self.store.state["directory"]).iterdir()))
        path.write_bytes(data)
        self.store.install(self.root, "ide", "1.2.3", digest)
        self.assertIn("1.2.3", self.store.snapshot()["ide"])
        self.open.assert_not_called()

    def test_network_errors(self):
        for error, message in [
            (HTTPError("", 403, "Forbidden", {"X-RateLimit-Remaining": "0"}, None), "лимит"),
            (HTTPError("", 404, "Not found", {}, None), "404"),
            (URLError("offline"), "Проверьте сеть"),
            (TimeoutError(), "вовремя"),
        ]:
            self.open.side_effect = error
            with self.assertRaisesRegex(ValueError, message):
                packages.catalog("")

    def test_redirect_must_keep_https(self):
        req = Request("https://api.github.com/example")
        handler = packages.proxy.HttpsRedirect()
        with self.assertRaisesRegex(ValueError, "небезопасную"):
            handler.redirect_request(req, None, 302, "", {}, "http://example.org/archive")
