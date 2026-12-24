"""Refusals of Windows to encrypt the file with the 1C password."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import client_auth


class EncryptionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "bt-login-test" / "start.txt"
        self.path.parent.mkdir()

    def refuse(self, result):
        library = Mock(**{"EncryptFileW.return_value": result})
        # The names exist only on Windows.
        with (patch.object(client_auth.ctypes, "WinDLL", return_value=library, create=True),
              patch.object(client_auth.ctypes, "get_last_error", return_value=6002, create=True),
              patch.object(client_auth.ctypes, "WinError", lambda code: OSError(f"[WinError {code}]"), create=True),
              patch.object(Path, "stat", return_value=SimpleNamespace(st_file_attributes=0x20)),
              self.assertRaises(ValueError) as caught):
            client_auth.write_command(self.path, ["DESIGNER"], b"secret-value")
        self.assertEqual(self.path.read_bytes(), b"")
        self.assertNotIn("secret-value", str(caught.exception))
        self.assertIn(f"Папка: {self.path.parent.parent}\n", str(caught.exception))
        return str(caught.exception)

    def test_reason_and_folder(self):
        self.assertIn("[WinError 6002]", self.refuse(0))
        self.path.unlink()
        self.assertIn("файл остался незашифрованным", self.refuse(1))

    @unittest.skipUnless(os.name == "nt", "EFS is a Windows feature")
    def test_windows(self):
        # The file does not exist.
        self.assertRegex(client_auth.encryption_error(self.path), r"\[WinError [1-9]")


if __name__ == "__main__":
    unittest.main()
