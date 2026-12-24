"""Временная проверка: собрать ядро редактора СКД из закреплённой версии CDT 41 и напечатать результат."""

import base64
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[2]
IDE = "ZCode/packages/desktop/one-c/"
REVISION = "c92d2273659edcbb82081199a8330bed5b113faf"


def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True).stdout


class Rebuild(unittest.TestCase):
    def build(self, folder, name, recipe):
        target = folder / name
        target.mkdir()
        (target / "bundle-dcs.cjs").write_bytes(recipe)
        subprocess.run(["node", target / "bundle-dcs.cjs", folder / "cdt"], check=True,
                       env=dict(os.environ, NODE_PATH=str(ROOT / "ci/node_modules")))
        return {file.name: file.read_bytes() for file in (target / "web/dcs").iterdir()}

    def test_rebuild(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cdt = folder / "cdt"
            cdt.mkdir()
            git("init", "-q", cwd=cdt)
            git("fetch", "-q", "--depth=1", "https://github.com/lekot/VScodePluginFor1CDev.git", REVISION, cwd=cdt)
            old = self.build(folder, "old", git("show", "origin/main:" + IDE + "bundle-dcs.cjs"))
            new = self.build(folder, "new", (ROOT / IDE / "bundle-dcs.cjs").read_bytes())
        for name, data in new.items():
            main = git("show", "origin/main:" + IDE + "web/dcs/" + name)
            print("DCSFILE", name, "main", main == old[name], "new", data == old[name], hashlib.sha256(data).hexdigest(), flush=True)
        packed = base64.b64encode(zlib.compress(new["core.min.js"], 9)).decode()
        for i in range(0, len(packed), 4000):
            print("DCSCORE", packed[i:i + 4000], flush=True)
