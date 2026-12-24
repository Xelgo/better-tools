"""The same file operations against both Windows watchers: the Rust program and its Python fallback."""

import ctypes
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import source_guard
from reader_core import SOURCE_WATCH

PYTHON_WATCH = Path(source_guard.__file__).with_name("windows_source_watch.py")
# Starts a watcher like the reader does, reports its PID and waits to be killed.
READER = """import subprocess, sys
watcher = subprocess.Popen(sys.argv[2:], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
watcher.stdin.write(sys.argv[1].encode() + b"\\n")
watcher.stdin.flush()
watcher.stdout.readline()
print(watcher.pid, flush=True)
sys.stdin.read()"""


class CommandTest(unittest.TestCase):
    def test_python_is_used_without_the_program(self):
        with TemporaryDirectory() as folder:
            program = Path(folder) / SOURCE_WATCH.name
            with patch.object(source_guard, "sys", SimpleNamespace(platform="win32", executable="python")), \
                    patch.object(source_guard, "SOURCE_WATCH", program), \
                    patch.dict(os.environ, BT_DISABLE_RUST=""):
                self.assertEqual(source_guard.watcher_command()[-1], str(PYTHON_WATCH))
                program.touch()
                self.assertEqual(source_guard.watcher_command(), [str(program)])
                self.assertEqual(source_guard.watcher_command(rust=False)[-1], str(PYTHON_WATCH))
                with patch.dict(os.environ, BT_DISABLE_RUST="1"):
                    self.assertEqual(source_guard.watcher_command()[-1], str(PYTHON_WATCH))


def describe(root, key="main", kind="configuration"):
    return dict(id=key, path=str(root), kind=kind)


class Watcher:
    def __init__(self, command, *projects):
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8",
                                        creationflags=subprocess.CREATE_NO_WINDOW)
        self.messages = Queue()
        self.barriers = 0
        self.reader = Thread(target=self.read, daemon=True)
        self.reader.start()
        self.write(projects)

    def read(self):
        for line in self.process.stdout:
            self.messages.put(json.loads(line))

    def write(self, data):
        self.process.stdin.write(json.dumps(data) + "\n")
        self.process.stdin.flush()

    def next(self):
        return self.messages.get(timeout=10)

    def changes(self, key="main"):
        """All paths reported before a barrier, or None if the reader has to scan the project again."""
        self.barriers += 1
        self.write(dict(id=key, barrier=str(self.barriers)))
        paths, lost = set(), False
        while (message := self.next()) != dict(id=key, barrier=str(self.barriers)):
            if message["paths"] is None:
                lost = True
            else:
                paths.update(message["paths"])
        return None if lost else paths

    def close(self):
        self.process.kill()
        self.process.wait()
        self.reader.join()
        self.process.stdin.close()
        self.process.stdout.close()


class Scenario:
    command = None

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.root = self.folder / "Проект"
        self.root.mkdir()

    def start(self, *projects):
        watcher = Watcher(self.command, *(projects or [describe(self.root)]))
        self.addCleanup(watcher.close)
        if len(projects) < 2:
            self.assertEqual(watcher.next(), dict(id="main", ready=True))
        return watcher

    def check_files(self, watcher, root):
        catalog = root / "Catalogs"
        module, renamed = catalog / "Модуль.bsl", catalog / "Новый модуль.bsl"
        steps = [
            (catalog.mkdir, {"Catalogs"}),
            (lambda: module.write_bytes(b"old"), {"Catalogs/Модуль.bsl"}),
            (lambda: module.write_bytes(b"new text"), {"Catalogs/Модуль.bsl"}),
            (lambda: module.rename(renamed), {"Catalogs/Модуль.bsl", "Catalogs/Новый модуль.bsl"}),
            (renamed.unlink, {"Catalogs/Новый модуль.bsl"}),
            (lambda: catalog.rename(root / "Каталог"), {"Catalogs", "Каталог"}),
            ((root / "Каталог").rmdir, {"Каталог"}),
            ((root / ".git").mkdir, set()),
            ((root / ".git/index").touch, set()),
        ]
        for number, (action, expected) in enumerate(steps):
            with self.subTest(step=number):
                action()
                self.assertEqual(watcher.changes(), expected)

    def test_files(self):
        self.check_files(self.start(), self.root)

    def test_changes_are_sent_without_a_barrier(self):
        watcher = self.start()
        (self.root / "Module.bsl").touch()
        self.assertEqual(watcher.next(), dict(id="main", paths=["Module.bsl"]))

    def test_network_path(self):
        """The administrative share goes through the SMB client like any other network folder."""
        root = Path(f"//localhost/{self.root.drive[0]}$", *self.root.parts[1:])
        if not os.path.isdir(root):
            self.skipTest("No access to the administrative share")
        watcher = self.start(describe(root))
        self.check_files(watcher, root)
        self.check_replaced(watcher, root)

    def test_junction(self):
        import _winapi
        root, other = self.folder / "Ссылка", self.folder / "other"
        other.mkdir()
        _winapi.CreateJunction(str(self.root), str(root))
        self.addCleanup(lambda: os.path.lexists(root) and root.rmdir())
        watcher = self.start(describe(root))
        self.check_files(watcher, root)
        root.rmdir()
        self.assertEqual(watcher.changes(), set())
        _winapi.CreateJunction(str(other), str(root))
        self.check_new_folder(watcher, root)

    def check_replaced(self, watcher, root):
        root.rename(root.with_name("previous"))
        root.mkdir()
        self.check_new_folder(watcher, root)

    def check_new_folder(self, watcher, root):
        self.assertIsNone(watcher.changes())
        (root / "Module.bsl").touch()
        self.assertEqual(watcher.changes(), {"Module.bsl"})

    def test_replaced_folder(self):
        self.check_replaced(self.start(), self.root)

    def test_replaced_folder_is_noticed_without_a_barrier(self):
        for kind, name in (("configuration", ""), ("external", "Обработка.xml")):
            with self.subTest(kind=kind):
                root = self.folder / kind
                root.mkdir()
                watcher = self.start(describe(root / name, kind=kind))
                root.rename(self.folder / (kind + " previous"))
                root.mkdir()
                self.assertEqual(watcher.next(), self.replaced)

    def test_long_path(self):
        watcher = self.start()
        names = ["Длинное имя " + str(i) * 90 for i in range(4)]
        # The prefix lets the test itself create the files where Windows limits the length.
        folder = Path("\\\\?\\" + str(self.root), *names)
        folder.mkdir(parents=True)
        self.assertEqual(watcher.changes(), {"/".join(names[:i + 1]) for i in range(4)})
        (folder / "Модуль.bsl").write_bytes(b"text")
        self.assertIn("/".join([*names, "Модуль.bsl"]), watcher.changes())
        shutil.rmtree("\\\\?\\" + str(self.root / names[0]))
        self.assertIn("/".join([*names, "Модуль.bsl"]), watcher.changes())

    def test_external_object(self):
        watcher = self.start(describe(self.root / "Обработка.xml", kind="external"))
        for name in ("Обработка.xml", "Обработка/Ext/Module.bsl", "Другая.xml", "Обработка 2/Module.bsl"):
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"text")
        self.assertEqual(watcher.changes(), {"Обработка.xml", "Обработка/Ext", "Обработка/Ext/Module.bsl"})

    def test_watched_folder_is_renamed(self):
        watcher = self.start()
        moved = self.root.rename(self.folder / "Другой")
        self.assertEqual(watcher.changes(), set())
        (moved / "Module.bsl").write_bytes(b"text")
        self.assertEqual(watcher.changes(), {"Module.bsl"})

    def test_watched_folder_is_deleted(self):
        watcher = self.start()
        self.root.rmdir()
        self.assertEqual(watcher.next(), dict(id="main", failed=True))
        self.assertIsNone(watcher.process.poll())

    def test_missing_folder_does_not_stop_others(self):
        watcher = self.start(describe(self.folder / "missing", "missing"), describe(self.root))
        messages = [watcher.next(), watcher.next()]
        self.assertIn(dict(id="missing", failed=True), messages)
        self.assertIn(dict(id="main", ready=True), messages)
        (self.root / "Module.bsl").touch()
        self.assertEqual(watcher.changes(), {"Module.bsl"})

    def check_overflow(self, action):
        watcher = self.start()
        handle = ctypes.c_void_p(int(watcher.process._handle))
        self.assertEqual(ctypes.windll.ntdll.NtSuspendProcess(handle), 0)
        try:
            action()
        finally:
            ctypes.windll.ntdll.NtResumeProcess(handle)
        self.assertIsNone(watcher.changes())
        (self.root / "Module.bsl").touch()
        self.assertEqual(watcher.changes(), {"Module.bsl"})

    def test_full_system_buffer(self):
        # Far fewer paths than the limit of one message, but their names do not fit in 64 KiB.
        self.check_overflow(lambda: [(self.root / f"{i:0150}").touch() for i in range(400)])

    def test_too_many_paths(self):
        # One short notification for each folder: 1100 of them fit in the buffer.
        self.check_overflow(lambda: [(self.root / str(i)).mkdir() for i in range(1100)])

    def test_closed_input_ends_the_process(self):
        watcher = self.start()
        watcher.process.stdin.close()
        self.assertEqual(watcher.process.wait(10), 0)

    def test_killed_reader_leaves_no_process(self):
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = ctypes.c_void_p
        reader = subprocess.Popen([sys.executable, "-c", READER, json.dumps([describe(self.root)]), *self.command],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        with reader:
            handle = ctypes.c_void_p(kernel.OpenProcess(0x100000, False, int(reader.stdout.readline())))
            self.assertTrue(handle)
            self.addCleanup(kernel.CloseHandle, handle)
            self.assertEqual(kernel.WaitForSingleObject(handle, 0), 258)
            reader.kill()
            self.assertEqual(kernel.WaitForSingleObject(handle, 10000), 0)


@unittest.skipUnless(sys.platform == "win32", "Windows notifications")
class PythonWatchTest(Scenario, unittest.TestCase):
    command = [sys.executable, "-I", "-S", "-X", "utf8", str(PYTHON_WATCH)]
    replaced = dict(id="main", failed=True)

    def check_new_folder(self, watcher, root):
        """The reader checks the files itself after this message."""
        self.assertEqual(watcher.next(), self.replaced)


# In CI a missing program is an error, not a reason to skip.
@unittest.skipUnless(sys.platform == "win32" and (SOURCE_WATCH.is_file() or os.getenv("CI")),
                     "Needs ide-core/build.py on Windows")
class RustWatchTest(Scenario, unittest.TestCase):
    command = [str(SOURCE_WATCH)]
    replaced = dict(id="main", paths=None)

    def test_needs_no_visual_c_runtime(self):
        self.assertNotIn(b"VCRUNTIME", SOURCE_WATCH.read_bytes().upper())

    def test_broken_name_requires_a_scan(self):
        watcher = self.start()
        (self.root / ".git").mkdir()
        (self.root / ".git/\ud800").touch()
        self.assertEqual(watcher.changes(), set())
        (self.root / "\ud800.bsl").touch()
        self.assertIsNone(watcher.changes())
        (self.root / "Module.bsl").touch()
        self.assertEqual(watcher.changes(), {"Module.bsl"})

    def test_broken_project_path_does_not_stop_others(self):
        watcher = self.start(describe(self.folder / "\ud800", "broken"), describe(self.root))
        self.assertEqual(watcher.next(), dict(id="broken", failed=True))
        self.assertEqual(watcher.next(), dict(id="main", ready=True))
        (self.root / "Module.bsl").touch()
        self.assertEqual(watcher.changes(), {"Module.bsl"})


if __name__ == "__main__":
    unittest.main()
