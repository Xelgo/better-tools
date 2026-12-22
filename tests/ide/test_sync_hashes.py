"""Check the local file cache without Git, an installed platform or a running IDE."""

import os
import stat
import sys
import threading
import time
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import sync_hashes
from process_log import ProcessLog
from sources import inventory


class SyncHashes(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "src"
        self.folder = self.base / "sync"
        self.project = {"label": "Sample", "path": str(self.root)}
        self.module = self.root / "Catalogs/Sample/Ext/ObjectModule.bsl"
        self.module.parent.mkdir(parents=True)
        self.module.write_bytes(b"first")
        (self.root / "Configuration.xml").write_bytes(b"config")
        (self.root / "ConfigDumpInfo.xml").write_bytes(b"ignored")
        (self.root / ".git").mkdir()
        archive = self.root / "Ext/ParentConfigurations/Supplier.cf"
        archive.parent.mkdir(parents=True)
        archive.write_bytes(b"cf")

    def scan(self, **kwargs):
        self.log = ProcessLog(lambda _: self.assertIs(threading.current_thread(), threading.main_thread()), "sync", 1)
        hashes = sync_hashes.project_hashes(self.project, self.folder, self.log, **kwargs)
        self.assertEqual(hashes, {
            rel: sha256((self.root / rel).read_bytes()).hexdigest()
            for rel in inventory(self.root, full_copy=True)
        })
        self.assertEqual(self.log.current["files"], len(hashes))
        return hashes

    def test_reuse_and_invalidation(self):
        original = self.scan()
        self.assertEqual(len(original), 3)
        self.assertIn("Потоков: 16", self.log.current["title"])
        self.assertEqual(self.log.current["reused"], 0)
        if not (self.folder / "file-cache").exists():
            self.skipTest("No stable file stamps on this filesystem")
        with patch.object(sync_hashes, "file_digest", side_effect=AssertionError("unexpected read")):
            self.assertEqual(self.scan(threads=1), original)
        self.assertIn("Потоков: 1", self.log.current["title"])
        self.assertEqual(self.log.current["reused"], 3)
        previous = self.module.stat()
        time.sleep(0.02)
        self.module.write_bytes(b"other")
        os.utime(self.module, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        changed = self.scan()
        self.assertNotEqual(changed, original)
        self.assertEqual(self.log.current["reused"], 2)
        self.assertEqual(self.scan(), changed)
        replacement = self.base / "new"
        replacement.write_bytes(b"first")
        os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        os.replace(replacement, self.module)
        self.assertEqual(self.scan(), original)
        self.module.rename(self.module.with_name("ManagerModule.bsl"))
        self.assertNotEqual(self.scan(), original)
        self.assertEqual(self.log.current["reused"], 2)
        self.module.with_name("ManagerModule.bsl").unlink()
        self.assertEqual(len(self.scan()), 2)

    def test_cache_is_disposable(self):
        self.scan()
        self.scan(refresh=True)
        self.assertEqual(self.log.current["reused"], 0)
        for path in self.folder.glob("file-cache/*.json"):
            path.write_bytes(b"{")
        self.scan()
        self.assertEqual(self.log.current["reused"], 0)
        with patch.object(sync_hashes, "atomic_write", side_effect=PermissionError):
            self.scan(refresh=True)
        with patch.object(sync_hashes, "windows_stamp_reader", return_value=None), \
                patch.object(sync_hashes, "posix_stamp", return_value=None):
            self.scan()
            self.assertEqual(self.log.current["reused"], 0)

    def test_unavailable_stamp_for_one_file(self):
        self.scan()
        stamp = sync_hashes.stamp_reader(self.root)
        if not stamp or stamp(str(self.module)) is None:
            self.skipTest("No stable file stamps on this filesystem")

        def selective(path):
            return None if Path(path) == self.module else stamp(path)

        with patch.object(sync_hashes, "stamp_reader", return_value=selective):
            self.scan()
            self.assertEqual(self.log.current["reused"], 2)

    @unittest.skipUnless(os.name == "nt", "Windows compatibility reader")
    def test_ntfs_cache_without_query_by_name(self):
        import ctypes

        library = ctypes.WinDLL

        class WithoutQueryByName(library):
            def __getattr__(self, name):
                if name == "GetFileInformationByName":
                    raise AttributeError(name)
                return super().__getattr__(name)

        kernel = library("kernel32")
        filesystem = ctypes.create_unicode_buffer(32)
        if (kernel.GetDriveTypeW(self.root.anchor) != 3
                or not kernel.GetVolumeInformationW(self.root.anchor, None, 0, None, None, None,
                                                     filesystem, len(filesystem))
                or filesystem.value != "NTFS"):
            self.skipTest("Requires a local NTFS test directory")

        with patch.object(ctypes, "WinDLL", WithoutQueryByName):
            original = self.scan()
            self.assertEqual(self.log.current["reused"], 0)
            with patch.object(sync_hashes, "file_digest", side_effect=AssertionError("unexpected read")):
                self.assertEqual(self.scan(), original)
            self.assertEqual(self.log.current["reused"], 3)
            previous = self.module.stat()
            self.module.write_bytes(b"other")
            os.utime(self.module, ns=(previous.st_atime_ns, previous.st_mtime_ns))
            self.assertNotEqual(self.scan(), original)
            self.assertEqual(self.log.current["reused"], 2)
            alias = self.base / "alias"
            os.link(self.module, alias)
            self.scan()
            self.assertEqual(self.log.current["reused"], 2)

    def test_links_and_failed_read(self):
        self.scan()
        alias = self.base / "alias"
        os.link(self.module, alias)
        alias.write_bytes(b"other")
        self.scan()
        self.scan()
        self.assertLess(self.log.current["reused"], 3)
        before = {f: f.read_bytes() for f in self.folder.glob("file-cache/*.json")}
        with patch.object(sync_hashes, "file_digest", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.scan(refresh=True)
        self.assertEqual(before, {f: f.read_bytes() for f in self.folder.glob("file-cache/*.json")})

    def test_posix_change_time_and_link_count(self):
        info = SimpleNamespace(st_mode=stat.S_IFREG, st_dev=5, st_ino=42, st_size=512,
                               st_ctime_ns=100, st_mtime_ns=50, st_nlink=1)
        with patch.object(os, "stat", return_value=info):
            old = sync_hashes.posix_stamp("module")
            info.st_ctime_ns += 1
            self.assertNotEqual(old, sync_hashes.posix_stamp("module"))
            info.st_nlink = 2
            self.assertIsNone(sync_hashes.posix_stamp("module"))
            info.st_mode = stat.S_IFLNK
            with self.assertRaises(ValueError):
                sync_hashes.posix_stamp("module")

    def test_parallelism_is_bounded_by_workspace(self):
        ready = threading.Barrier(2, timeout=5)
        workers = set()
        lock = threading.Lock()
        digest = sync_hashes.file_digest

        def read(path, stop=None):
            with lock:
                first = threading.get_ident() not in workers
                workers.add(threading.get_ident())
            if first:
                ready.wait()
            return digest(path, stop)

        with patch.object(sync_hashes, "file_digest", side_effect=read):
            self.scan(threads=2)
        self.assertEqual(len(workers), 2)
