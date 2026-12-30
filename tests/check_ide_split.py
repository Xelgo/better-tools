"""Check Windows test selection without starting the IDE."""

from pathlib import Path
import unittest

import run_ide


class WindowsSplit(unittest.TestCase):
    def test_every_file_runs_once(self):
        files = list(Path("tests/ide").glob("test_*.py"))
        first, second = run_ide.ide_files(1), run_ide.ide_files(2)
        self.assertTrue(first and second)
        self.assertTrue(set(first).isdisjoint(second))
        self.assertCountEqual(first + second, files)
        self.assertCountEqual(run_ide.ide_files(), files)

    def test_native_dependencies_run_with_the_build(self):
        names = {file.name for file in run_ide.ide_files(1)}
        for name in ("test_starter_contract.py", "test_proxy.py", "test_language.py",
                     "test_windows_watch.py", "test_source_guard.py", "test_form_bases.py"):
            self.assertIn(name, names)


if __name__ == "__main__":
    unittest.main()
