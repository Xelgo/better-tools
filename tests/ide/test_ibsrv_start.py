"""The standalone server reports readiness or a missing Java in its output."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from platform_session import PlatformSession, java_environment

READY = "1C:Enterprise 8.5 (x86-64)  (8.5.1.1664) Stand-alone Server ready."
NO_JAVA = ("[FATAL] [/builder/animal/uv/process.cpp:116]: Unable to start process: /tmp/-Dconsole=none. "
           "Error -2: No such file or directory")


class IbsrvStart(unittest.TestCase):
    def wait(self, line):
        """The server keeps running after the line, as the real one does."""
        script = "import sys, time; print(sys.argv[1], flush=True); time.sleep(50)"
        process = subprocess.Popen([sys.executable, "-c", script, line], stdout=subprocess.PIPE)
        try:
            started = monotonic()
            PlatformSession.wait_autonomous_ready(process)
        finally:
            process.kill()
            process.wait()
            self.assertLess(monotonic() - started, 20)

    def test_ready(self):
        self.wait(READY)

    def test_missing_java_is_named_at_once(self):
        with self.assertRaisesRegex(OSError, "Java.*JAVA_HOME"):
            self.wait(NO_JAVA)

    def test_java_home(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "jvm"
            java = home / "bin/java"
            java.parent.mkdir(parents=True)
            java.touch()
            with patch("platform_session.shutil.which", return_value=str(java)):
                with patch.dict(os.environ, {"JAVA_HOME": ""}):
                    self.assertIsNone(java_environment(), "a stub without the library is not Java")
                    (home / "lib").mkdir()
                    (home / "lib/modules").touch()
                    env = java_environment()
                    self.assertEqual(env["JAVA_HOME"], str(home))
                    self.assertEqual(env.get("PATH"), os.environ.get("PATH"))
                with patch.dict(os.environ, {"JAVA_HOME": "/own/java"}):
                    self.assertIsNone(java_environment(), "the user's own choice stays")
            with patch("platform_session.shutil.which", return_value=None), patch.dict(os.environ, {"JAVA_HOME": ""}):
                self.assertIsNone(java_environment())


if __name__ == "__main__":
    unittest.main()
