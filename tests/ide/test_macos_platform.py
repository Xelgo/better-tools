"""Check where 1C keeps its files on macOS. Neither 1C nor a Mac is needed."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import platform_paths


class MacPlatform(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "platform", "darwin"))
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_bases_file(self):
        with patch.object(Path, "home", return_value=self.home):
            self.assertEqual(platform_paths.bases_file(), self.home / ".1C/1cestart/ibases.v8i")

    @unittest.skipIf(os.name == "nt", "POSIX paths")
    def test_root(self):
        with patch.dict(os.environ, BETTERTOOLS_1C_ROOT=""):
            self.assertEqual([root.as_posix() for root in platform_paths.roots()], ["/opt/1cv8"])


if __name__ == "__main__":
    unittest.main()
