"""Check how the source launcher picks Electron. No real Electron, rcedit or window is started."""
import io
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "packaging"))
import desktop
from starter import workspace


class Launcher(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(TemporaryDirectory())).resolve() / "Проект/ZCode"
        self.dist = self.repo / "node_modules/electron/dist"
        self.run_tool = self.enterContext(patch.object(subprocess, "run"))
        self.popen = self.enterContext(patch.object(subprocess, "Popen"))

    def file(self, path, data=b"stock"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_stock_electron(self):
        for system, name in (("darwin", "Electron.app/Contents/MacOS/Electron"), ("linux", "electron")):
            with self.subTest(system), patch.object(sys, "platform", system):
                with self.assertRaisesRegex(FileNotFoundError, "Electron не установлен"):
                    desktop.desktop_executable(self.repo)
                stock = self.file(self.dist / name)
                self.assertEqual(desktop.desktop_executable(self.repo), stock)
        self.run_tool.assert_not_called()

    def test_windows_image(self):
        original = self.file(self.dist / "electron.exe")
        self.file(self.repo / "packages/desktop/one-c/web/brand/better-tools.ico", b"icon")

        def brand(args, cwd, **_):
            image = Path(cwd) / args[1]
            self.assertEqual((Path(cwd) / "app.ico").read_bytes(), b"icon")
            image.write_bytes(image.read_bytes() + b" branded")

        self.run_tool.side_effect = brand
        with patch.object(sys, "platform", "win32"), \
                patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            target = desktop.desktop_executable(self.repo)
            self.assertEqual(target, self.dist / "better tools.exe")
            self.assertEqual(target.read_bytes(), b"stock branded")
            self.assertEqual(original.read_bytes(), b"stock")
            self.assertEqual(desktop.desktop_executable(self.repo), target)
        self.run_tool.assert_called_once()
        self.assertEqual(self.run_tool.call_args.args[0][0],
                         self.repo / "node_modules/electron-winstaller/vendor/rcedit.exe")
        self.assertEqual(self.run_tool.call_args.kwargs["creationflags"], 0x08000000)

    def prepare_start(self):
        root = self.repo.parent / "Область"
        root.mkdir(parents=True)
        profile = self.repo.parent / "profile"
        self.enterContext(patch.object(workspace, "BASE", self.repo.parent))
        self.enterContext(patch.object(sys, "path", sys.path.copy()))
        self.enterContext(patch.object(desktop, "desktop_executable", return_value=Path("electron")))
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(profile)))
        self.enterContext(patch.object(sys, "argv", ["workspace.py", "start", str(root), "--enable"]))
        return root, profile

    def test_start_passes_workspace_and_profile(self):
        root, profile = self.prepare_start()
        self.file(self.repo / "packages/desktop/out/main/index.js")
        self.popen.return_value.wait.side_effect = subprocess.TimeoutExpired("electron", 0.2)
        with patch.object(workspace, "ready", side_effect=[False, False, True]) as ready:
            config = workspace.main()
            ready.assert_called_with(config, unittest.mock.ANY)
        self.popen.assert_called_once()
        args, options = self.popen.call_args
        self.assertEqual(args[0], [Path("electron"), self.repo / "packages/desktop"])
        self.assertEqual(options["cwd"], self.repo)
        env = options["env"]
        self.assertEqual(env["ZCODE_1C_ROOT"], str(root))
        self.assertEqual(env["ZCODE_DATA_BASE_DIR"], str(profile))
        self.assertEqual(Path(env["ZCODE_DESKTOP_USER_DATA_DIR"]),
                         profile / "one-c/windows" / workspace.root_key(root)[:24])

    def test_start_without_desktop_build(self):
        self.prepare_start()
        with patch.object(workspace, "ready", side_effect=[False]), \
                self.assertRaisesRegex(ValueError, "IDE не собрана"):
            workspace.main()
        self.popen.assert_not_called()

    def test_start_reports_early_exit(self):
        self.prepare_start()
        self.file(self.repo / "packages/desktop/out/main/index.js")

        def stopped(*args, stdout, stderr, **kwargs):
            self.assertEqual(stderr, subprocess.STDOUT)
            stdout.write(b"first\n" + b"line\n" * 10 + "Ошибка запуска\n".encode())
            self.popen.return_value.wait.return_value = 17
            return self.popen.return_value

        self.popen.side_effect = stopped
        with patch.object(workspace, "ready", side_effect=[False, False]), \
                patch.object(sys, "stderr", new_callable=io.StringIO) as errors, \
                self.assertRaises(SystemExit) as error:
            workspace.main()
        self.assertEqual(error.exception.code, 17)
        self.assertIn("17", errors.getvalue())
        self.assertNotIn("first", errors.getvalue())
        self.assertTrue(errors.getvalue().endswith("line\nОшибка запуска\n"))


if __name__ == "__main__":
    unittest.main()
