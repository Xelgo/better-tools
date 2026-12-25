"""Offline installation by the native starter in an isolated profile."""
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

import test_starter_contract as contract
from test_starter_contract import packages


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


class StarterDownloads(contract.Native):
    def test_offline_checksum_and_cleanup(self):
        data = archive("ide")
        digest = sha256(data).hexdigest()
        path = self.root / f"better-tools-ide-1.2.3-{packages.TARGET}.zip"
        path.with_suffix(".zip.sha256").write_text(digest, encoding="ascii")
        path.write_bytes(data[:-1])
        args = ("install", self.root, "ide", "1.2.3", digest)
        self.assertIn("Контрольная сумма", self.call(*args, code=1))
        self.assertFalse(self.file.exists())
        self.assertFalse(list((self.home / "IDE").iterdir()))
        path.write_bytes(data)
        self.assertIn("1.2.3", self.call(*args)["ide"])
