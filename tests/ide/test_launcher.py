"""Check how the source launcher picks Electron. No real Electron, rcedit or window is started."""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2] / "starter/launcher.pyw"


def load():
    loader = SourceFileLoader("bt_launcher", str(SOURCE))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    with patch.object(sys, "dont_write_bytecode", True):
        loader.exec_module(module)
    return module


class Launcher(unittest.TestCase):
    def setUp(self):
        # Python on macOS and Linux often comes without Tk.
        self.enterContext(patch.dict(sys.modules, {"tkinter": None, "tkinter.messagebox": None}))
        self.launcher = load()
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
                    self.launcher.desktop_executable(self.repo)
                stock = self.file(self.dist / name)
                self.assertEqual(self.launcher.desktop_executable(self.repo), stock)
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
            target = self.launcher.desktop_executable(self.repo)
            self.assertEqual(target, self.dist / "better tools.exe")
            self.assertEqual(target.read_bytes(), b"stock branded")
            self.assertEqual(original.read_bytes(), b"stock")
            self.assertEqual(self.launcher.desktop_executable(self.repo), target)
        self.run_tool.assert_called_once()
        self.assertEqual(self.run_tool.call_args.args[0][0],
                         self.repo / "node_modules/electron-winstaller/vendor/rcedit.exe")
        self.assertEqual(self.run_tool.call_args.kwargs["creationflags"], 0x08000000)

    def test_start_passes_workspace_and_profile(self):
        root = self.repo.parent / "Область"
        root.mkdir(parents=True)
        base = SOURCE.parents[1]
        with patch.object(self.launcher, "desktop_executable", return_value=Path("electron")), \
                patch.dict(os.environ):
            os.environ.pop("ZCODE_DATA_BASE_DIR", None)
            for args, folder in (([], ""), ([str(root)], str(root))):
                with self.subTest(folder), patch.object(sys, "argv", [str(SOURCE), *args]):
                    self.launcher.main()
                self.assertEqual(self.popen.call_args.args[0], [Path("electron"), base / "starter/main.cjs"])
                env = self.popen.call_args.kwargs["env"]
                self.assertEqual(env["ZCODE_1C_ROOT"], folder)
                self.assertEqual(env["ZCODE_DATA_BASE_DIR"], str(base / ".profile"))


if __name__ == "__main__":
    unittest.main()
