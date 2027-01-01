"""Writing several files of a project, used by the merge with a base, the borrowing and the restoring from a commit."""

import errno
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ide/packages/desktop/one-c"))
import creation
import project_writes
from storage import atomic_write, project_data, project_lock, workspace_scope

TOKEN = "0" * 32


class Writes(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "src"
        self.root.mkdir()
        (self.root / "Configuration.xml").write_bytes(b"old root")
        self.first, self.gone, self.new, self.last = (
            self.root / name for name in ("Configuration.xml", "Gone.xml", "Folder/New.xml", "Last.xml"))
        self.gone.write_bytes(b"old gone")
        self.last.write_bytes(b"old last")
        self.writes = {self.first: (b"old root", b"new root"), self.gone: (b"old gone", None), self.new: (None, b"new"),
                       self.last: (b"old last", b"new last")}
        self.before = self.content()
        self.folder = project_data(self.root) / "merge" / TOKEN

    def content(self):
        return {path.name: path.read_bytes() for path in self.root.rglob("*")
                if path.is_file() and ".metadata" not in path.relative_to(self.root).parts}

    def commit(self):
        project_writes.commit(self.writes, TOKEN)

    def between(self, action, step=4):
        """Another program works just before the given file is written."""
        real, count = project_writes.put, []

        def put(*args, **options):
            count.append(args)
            if len(count) == step:
                action()
            real(*args, **options)
        return patch.object(project_writes, "put", put)

    def test_all_files(self):
        self.commit()
        self.assertEqual(self.content(), {"Configuration.xml": b"new root", "New.xml": b"new", "Last.xml": b"new last"})
        self.assertEqual((self.folder / "1.copy").read_bytes(), b"old gone")
        self.assertFalse((self.folder / project_writes.JOURNAL).exists())

    def test_change_before_the_last_file(self):
        with self.between(lambda: self.last.write_bytes(b"their")), self.assertRaisesRegex(ValueError, "изменились"):
            self.commit()
        self.assertEqual(self.content(), dict(self.before, **{"Last.xml": b"their"}))
        self.assertFalse(self.new.parent.exists())

    def test_foreign_change_at_each_step(self):
        for index, target in enumerate(self.writes, 1):
            with self.subTest(file=target.name), self.between(lambda: target.write_bytes(b"other"), index), \
                    self.assertRaises(ValueError):
                self.commit()
            self.assertEqual(self.content(), dict(self.before, **{target.name: b"other"}))
            if target in (self.first, self.gone, self.last):
                target.write_bytes(self.before[target.name])
            else:
                target.unlink()
                target.parent.rmdir()

    def test_rollback_keeps_what_others_have_changed(self):
        def change():
            self.first.write_bytes(b"their root")
            self.new.write_bytes(b"their new")
            self.gone.write_bytes(b"their gone")
            self.last.write_bytes(b"their last")
        with self.between(change), self.assertRaisesRegex(ValueError, "другая программа.*Folder/New.xml.*Прежние версии"):
            self.commit()
        self.assertEqual(self.content(), {"Configuration.xml": b"their root", "New.xml": b"their new", "Gone.xml": b"their gone",
                                          "Last.xml": b"their last"})
        self.assertEqual((self.folder / "0.copy").read_bytes(), b"old root")

    def test_change_while_the_new_version_is_prepared(self):
        for path, old in ((self.last, b"old last"), (self.new, None)):
            with self.subTest(path.name):
                real = project_writes.publication_dir

                def change(target):
                    folder = real(target)
                    target.write_bytes(b"their")
                    return folder
                with patch.object(project_writes, "publication_dir", change), self.assertRaises(project_writes.Changed):
                    project_writes.put(path, old, b"new")
                self.assertEqual(path.read_bytes(), b"their")

    @unittest.skipIf(os.name == "nt", "Windows does not need links here")
    def test_disk_without_links(self):
        with patch("os.link", side_effect=OSError(errno.EPERM, "no links")), \
                patch.object(project_writes, "put") as put, self.assertRaisesRegex(ValueError, "Диск проекта.*другой диск"):
            self.commit()
        put.assert_not_called()
        self.assertEqual(self.content(), self.before)

    def test_atomic_write_while_reader_closes(self):
        replace = os.replace
        with self.first.open("rb") as reader:
            def publish(source, target):
                try:
                    replace(source, target)
                finally:
                    reader.close()

            with patch("os.replace", publish):
                atomic_write(self.first, b"new")
        self.assertEqual(self.first.read_bytes(), b"new")

    def test_atomic_write_reports_refusal_and_cleans_up(self):
        for code in (5, 32, 19):
            error = PermissionError()
            error.winerror = code
            with self.subTest(code=code), patch("os.replace", side_effect=error) as publish, \
                    patch("time.sleep"), self.assertRaises(PermissionError) as raised:
                atomic_write(self.first, b"new")
            self.assertIs(raised.exception, error)
            self.assertEqual(publish.call_count, 5 if os.name == "nt" and code in (5, 32) else 1)
            self.assertEqual(self.content(), self.before)

    def test_atomic_write_does_not_retry_over_a_newer_file(self):
        replace = os.replace
        newer = self.root / "next"
        newer.write_bytes(b"newer")

        def busy(source, target):
            replace(newer, target)
            error = PermissionError()
            error.winerror = 5
            raise error

        with patch("os.replace", side_effect=busy) as publish, self.assertRaises(PermissionError):
            atomic_write(self.first, b"old")
        publish.assert_called_once()
        self.assertEqual(self.content(), dict(self.before, **{"Configuration.xml": b"newer"}))

    def test_retry_renaming_the_completed_journal(self):
        replace = os.replace
        attempts = []

        def busy(source, target):
            if target.name == project_writes.WRITTEN:
                attempts.append(source)
                if len(attempts) == 1:
                    error = PermissionError()
                    error.winerror = 32
                    raise error
            replace(source, target)

        with patch("os.replace", busy):
            self.commit()
        self.assertEqual(attempts, [self.folder / project_writes.JOURNAL] * 2)
        self.assertTrue((self.folder / project_writes.WRITTEN).is_file())

    def test_read_only_marker(self):
        marker = self.root / ".BetterTools/.gitignore"
        marker.parent.mkdir()
        marker.write_bytes(b"*\n")
        marker.chmod(0o444)
        self.addCleanup(marker.chmod, 0o644)
        with project_lock(self.root), self.assertRaisesRegex(ValueError, "Другая операция"):
            self.commit()
        self.commit()
        self.assertEqual(marker.read_bytes(), b"*\n")

    def test_lock_and_read_only(self):
        with project_lock(self.root), self.assertRaisesRegex(ValueError, "Другая операция"):
            self.commit()
        self.last.chmod(0o444)
        self.addCleanup(self.last.chmod, 0o644)
        with self.assertRaisesRegex(ValueError, "только для чтения"):
            self.commit()
        self.assertEqual(self.content(), self.before)

    def test_two_workspaces_before_the_first_open(self):
        first, second = (SimpleNamespace(runtime=self.root.parent / name) for name in ("one", "two"))
        with workspace_scope(first), project_lock(self.root):
            with workspace_scope(second), self.assertRaisesRegex(ValueError, "Другая операция"):
                with project_lock(self.root):
                    self.fail("Both workspaces acquired the project lock")
        self.assertFalse((self.root / ".metadata").exists())
        self.assertEqual((self.root / ".BetterTools/.gitignore").read_text(), "*\n")

    def test_names_and_existing_directories(self):
        self.new.parent.mkdir()
        first, second = self.root / "A.png", self.root / "a.png"
        first.write_bytes(b"A")
        if not second.exists():
            second.write_bytes(b"a")
            self.writes = {first: (b"A", None), second: (b"a", None)}
            self.commit()
            self.assertEqual([(self.folder / f"{i}.copy").read_bytes() for i in (0, 1)], [b"A", b"a"])
        else:
            with self.between(lambda: self.last.write_bytes(b"their")), self.assertRaises(ValueError):
                self.commit()
        self.assertTrue(self.new.parent.is_dir())

    def test_one_locked_file_does_not_stop_the_others(self):
        real, locked = project_writes.put, []

        def put(path, old, new, **options):
            if path == self.last and new == b"new last":
                locked.append(self.gone)
                raise OSError("Диск заполнен")
            if path in locked:
                raise PermissionError("Занят")
            real(path, old, new, **options)
        with patch.object(project_writes, "put", put), self.assertRaisesRegex(ValueError, "Диск заполнен. Не удалось вернуть.*Gone.xml"):
            self.commit()
        self.assertEqual(self.content(), {key: raw for key, raw in self.before.items() if key != "Gone.xml"})
        self.assertTrue((self.folder / project_writes.JOURNAL).is_file())
        # The copies are the only old versions now, the next writing must not replace them.
        with self.assertRaisesRegex(ValueError, "прервана"):
            self.commit()
        self.assertEqual((self.folder / "1.copy").read_bytes(), b"old gone")

    def test_disk_full_on_write_close_and_replace(self):
        real, replace = Path.open, os.replace

        class File:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

            def close(self):
                self.stream.close()
                fail("close")

            def write(self, data):
                fail("write")
                return self.stream.write(data)

        def fail(op):
            if op == where:
                calls.append(op)
                if len(calls) == step:
                    raise OSError(errno.ENOSPC, "Диск заполнен")

        def opened(path, mode="r", **options):
            stream = real(path, mode, **options)
            return File(stream) if mode == "xb" and (path.name.endswith(".copy") or path.name.startswith(".bt-")) else stream

        def replaced(src, dst):
            if dst in self.writes:
                fail("replace")
            replace(src, dst)

        for where, steps in (("write", 6), ("close", 6), ("replace", 2)):
            for step in range(1, steps + 1):
                calls = []
                with self.subTest(where=where, step=step), patch.object(Path, "open", opened), \
                        patch("os.replace", replaced), self.assertRaises(OSError):
                    self.commit()
                self.assertEqual(self.content(), self.before)

    def test_another_process_cannot_commit(self):
        code = """import sys
from pathlib import Path
from storage import project_lock
try:
    with project_lock(Path(sys.argv[1])):
        sys.exit(1)
except ValueError:
    pass
"""
        with project_lock(self.root):
            subprocess.run([sys.executable, "-B", "-c", code, str(self.root)], cwd=ROOT / "ide/packages/desktop/one-c", check=True)

    @unittest.skipUnless(os.name == "nt", "Only Windows keeps an open file from being replaced")
    def test_file_open_in_another_program(self):
        for target in self.first, self.gone, self.last:
            with self.subTest(file=target.name), patch.object(creation.time, "sleep"), target.open("rb"), \
                    self.assertRaises(PermissionError):
                self.commit()
            self.assertEqual(self.content(), self.before)
        opened = []
        with patch.object(creation.time, "sleep"), self.between(lambda: opened.append(self.first.open("rb"))), \
                patch.dict(self.writes, {self.last: (b"other", b"new last")}), \
                self.assertRaisesRegex(ValueError, "Не удалось вернуть.*Configuration.xml"):
            self.commit()
        opened[0].close()
        self.assertEqual(self.content(), dict(self.before, **{"Configuration.xml": b"new root"}))


if __name__ == "__main__":
    unittest.main()
