"""Background reading must not stop anybody from renaming or saving a source file."""

import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from creation import replace_checked
from storage import open_shared


class SharedRead(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve() / "Каталог с пробелом"
        self.folder.mkdir()
        self.file = self.folder / "Склады.xml"
        self.file.write_bytes(b"old")

    def test_file_is_renamed_while_it_is_read(self):
        with open_shared(self.file) as stream:
            self.file.rename(self.folder / "Другой.xml")
            self.assertEqual(stream.read(), b"old")
        self.assertFalse(self.file.exists())

    def test_file_is_saved_while_it_is_read(self):
        # Windows refuses to replace an open file. The editor repeats the attempt until the short reading ends.
        fresh = self.folder / "Новый.xml"
        fresh.write_bytes(b"new")
        stream = open_shared(self.file)
        timer = threading.Timer(0.03, stream.close)
        timer.start()
        self.addCleanup(timer.join)
        replace_checked(fresh, self.file, lambda: None)
        self.assertEqual(self.file.read_bytes(), b"new")

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            open_shared(self.folder / "Нет.xml")


if __name__ == "__main__":
    unittest.main()
