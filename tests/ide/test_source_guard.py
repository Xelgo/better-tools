"""A real workspace watcher on temporary files. No platform process or working database."""

import ctypes
import json
import os
import shutil
import signal
import sys
import threading
import time
import unittest
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import sync_hashes
from infobase_sync import Update
from process_log import ProcessLog
from source_guard import SOURCE_WATCH, ProjectIndex, SourceGuard, watcher_command
from storage import root_key


# Reports the project as ready, then ends with an error or waits for the reader.
WATCHER = """import json, sys
for project in json.loads(sys.stdin.readline()):
    print(json.dumps(dict(id=project["id"], ready=True)), flush=True)
if sys.argv[1:]:
    sys.exit(int(sys.argv[1]))
sys.stdin.read()"""


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.root = self.folder / "src"
        self.root.mkdir()
        self.config = self.root / "Configuration.xml"
        self.config.write_bytes(b"cfg")
        self.rel = "Catalogs/Sample/Ext/ObjectModule.bsl"
        self.module = self.root / self.rel
        self.module.parent.mkdir(parents=True)
        self.module.write_bytes(b"old")
        self.project = {"id": "main", "path": str(self.root), "kind": "configuration", "label": "sample"}
        self.logs = []

    def start(self):
        self.guard = SourceGuard([self.project], self.folder / "sync",
                                 SimpleNamespace(add=lambda *args: self.logs.append(args)))
        self.addCleanup(self.guard.close)
        self.index = self.guard.projects["main"]
        self.until(lambda: self.index.hashes is not None)

    def until(self, predicate):
        deadline = time.monotonic() + 20
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail(str(self.logs) or "No source notification")
            time.sleep(0.02)

    @unittest.skipUnless(os.name == "nt" or shutil.which("node"), "No native watcher")
    def test_warmup_change_delete_and_stop(self):
        self.start()
        self.assertTrue(self.index.native)
        self.assertEqual(self.index.hashes[self.rel], sha256(b"old").hexdigest())
        reads = []
        digest = sync_hashes.file_digest

        def record(path, stop=None):
            reads.append(Path(path))
            return digest(path, stop)

        with patch.object(sync_hashes, "file_digest", side_effect=record):
            self.module.write_bytes(b"new")
            self.until(lambda: self.index.hashes.get(self.rel) == sha256(b"new").hexdigest())
            self.assertEqual(set(reads), {self.module})
            changes = self.guard.changes(0, self.guard.token)
            self.assertEqual(changes["paths"], [self.rel])
            if self.index.reusable:
                update = SimpleNamespace(sources=self.guard, projects={"": self.project}, mode="auto", hash_threads=3,
                                         folder=self.folder / "sync", check_only=False)
                activity = ProcessLog(lambda _: None, "test", 1)
                self.module.write_bytes(b"later")
                # Without a reliable barrier macOS checks every file stamp and reads only the changed file.
                barrier = sys.platform != "darwin"
                full = AssertionError("full pass") if barrier else sync_hashes.inventory
                with patch.object(sync_hashes, "inventory", side_effect=full):
                    hashes = Update.file_hashes(update, "", activity)
                self.assertEqual(hashes[self.rel], sha256(b"later").hexdigest())
                self.assertIn("Потоков: 3", activity.current["title"])
                self.assertEqual(activity.current["reused"], 2 if barrier else 1)
            self.module.unlink()
            self.until(lambda: self.rel not in self.index.hashes)
            self.assertTrue(self.guard.changes(0, "previous")["reset"])
            self.assertFalse((self.root / ".build").exists())
            self.assertFalse((self.root / ".BetterTools").exists())
        self.guard.close()
        self.assertFalse(self.guard.listener.is_alive())
        self.assertFalse(self.guard.worker.is_alive())
        self.assertIsNotNone(self.guard.process.poll())

    @unittest.skipUnless(os.name == "nt", "Windows access time notifications")
    def test_mass_read_does_not_invalidate_warm_index(self):
        stamp = sync_hashes.stamp_reader(self.root)
        if not stamp:
            self.skipTest("Requires a local NTFS volume with reusable stamps")
        cache = self.folder / "sync/file-cache"
        cache.mkdir(parents=True)
        entries = {}
        files = []
        for i in range(1500):
            file = self.root / "Catalogs" / f"Item{i}.xml"
            file.write_bytes(b"xml")
            os.utime(file, (time.time() - 86400, file.stat().st_mtime))
            entries[file.relative_to(self.root).as_posix()] = [stamp(str(file)), sha256(b"xml").hexdigest()]
            files.append(file)
        (cache / (root_key(self.root) + ".json")).write_text(json.dumps(entries), "utf8")
        with patch("source_guard.project_hashes", wraps=sync_hashes.project_hashes) as scan:
            self.start()
            self.assertTrue(self.index.native)
            revision = self.guard.revision
            for file in files:
                file.read_bytes()
            self.assertEqual(self.guard.snapshot(self.project), self.index.hashes)
            self.assertEqual(self.guard.revision, revision)
            self.assertEqual(scan.call_count, 1)
            original = self.module.stat()
            self.module.write_bytes(b"new")
            os.utime(self.module, ns=(original.st_atime_ns, original.st_mtime_ns))
            self.assertEqual(self.guard.snapshot(self.project)[self.rel], sha256(b"new").hexdigest())
            self.assertEqual(scan.call_count, 1)

    def test_overflow_after_dequeue_forces_full_scan(self):
        guard = SourceGuard([], self.folder / "sync", None)
        index = guard.projects["main"] = ProjectIndex(self.project, guard.stopped)
        index.hashes = {self.rel: "stale"}
        guard.enqueue("main", {"Configuration.xml"})
        guard.work.put(None)
        batch = guard.pending["main"]
        # The watcher reports an overflow just before the worker takes the lock.
        with patch.object(guard, "lock") as lock:
            lock.__enter__.side_effect = lambda: setattr(batch, "paths", None)
            guard.run()
        self.assertEqual(index.hashes[self.rel], sha256(b"old").hexdigest())

    def test_deleted_file_needs_no_subtree_search(self):
        class Hashes(dict):
            def __iter__(self):
                raise AssertionError("scanned the entire index")

        index = ProjectIndex(self.project, threading.Event())
        index.hashes = Hashes({self.rel: "old", "Configuration.xml": "keep"})
        self.module.unlink()
        index.update({self.rel}, ProcessLog(lambda _: None, "test", 1), 1)
        self.assertEqual(index.hashes, {"Configuration.xml": "keep"})

    def test_deleted_folders_need_one_search(self):
        searches = []

        class Hashes(dict):
            def __iter__(self):
                searches.append(1)
                return super().__iter__()

        names = ["Catalogs/Нет1", "Catalogs/Нет1/Ext", "Catalogs/Нет2", "Catalogs/Нет2/Ext"]
        index = ProjectIndex(self.project, threading.Event())
        index.hashes = Hashes({name + "/Ext/ObjectModule.bsl": "old" for name in names[::2]})
        index.hashes["Catalogs/Нет10.xml"] = "keep"
        index.update(set(names), ProcessLog(lambda _: None, "test", 1), 1)
        self.assertEqual(dict(index.hashes.items()), {"Catalogs/Нет10.xml": "keep"})
        self.assertEqual(len(searches), 1)

    def test_file_replaces_indexed_directory(self):
        index = ProjectIndex(self.project, threading.Event())
        index.hashes = {self.rel + "/Old.xml": "old"}
        index.update({self.rel}, ProcessLog(lambda _: None, "test", 1), 1)
        self.assertEqual(index.hashes, {self.rel: sha256(b"old").hexdigest()})

    def test_directory_replaces_indexed_file(self):
        index = ProjectIndex(self.project, threading.Event())
        index.hashes = {self.rel: "old"}
        self.module.unlink()
        self.module.mkdir()
        (self.module / "New.xml").write_bytes(b"new")
        index.update({self.rel}, ProcessLog(lambda _: None, "test", 1), 1)
        self.assertEqual(index.hashes, {self.rel + "/New.xml": sha256(b"new").hexdigest()})

    def test_overflows_during_scan_require_one_followup_per_project(self):
        other = self.folder / "other"
        other.mkdir()
        (other / "Configuration.xml").write_bytes(b"cfg")
        projects = [self.project, dict(self.project, id="second", path=str(other))]
        started, resume = threading.Event(), threading.Event()
        calls = []

        def scan(project, *args, **kwargs):
            result = sync_hashes.project_hashes(project, *args, **kwargs)
            calls.append(project["id"])
            if len(calls) == 1:
                started.set()
                resume.wait(8)
            return result

        with patch.object(SourceGuard, "observe"), patch("source_guard.project_hashes", side_effect=scan):
            guard = SourceGuard(projects, self.folder / "sync", SimpleNamespace(add=lambda *a: self.logs.append(a)))
            try:
                guard.notify("main", None)
                self.assertTrue(started.wait(5))
                self.module.write_bytes(b"new")
                guard.notify("main", {self.rel})
                for _ in range(20):
                    guard.notify("main", None)
                    guard.notify("second", None)
                resume.set()
                self.until(lambda: guard.work.empty() and guard.projects["second"].initialized.is_set()
                           and guard.activity is None)
                self.assertEqual(calls, ["main", "main", "second"])
                self.assertEqual(guard.projects["main"].hashes[self.rel], sha256(b"new").hexdigest())
                self.assertFalse(self.logs)
            finally:
                resume.set()
                guard.close()

    def test_snapshot_separates_pending_scans(self):
        started, resume = threading.Event(), threading.Event()
        values = iter(("initial", "before", "after"))

        def scan(project, folder, activity, *, background, threads):
            self.assertEqual(threads, 6)
            value = next(values)
            if value == "initial":
                started.set()
                resume.wait(8)
            background.reusable = True
            return {self.rel: value}

        with patch.object(SourceGuard, "observe"), patch("source_guard.project_hashes", side_effect=scan):
            guard = SourceGuard([self.project], self.folder / "sync",
                                SimpleNamespace(add=lambda *a: self.logs.append(a)), threads=6)
            try:
                guard.notify("main", None)
                self.assertTrue(started.wait(5))
                results = []
                for marker in ("first", "second"):
                    done, result = threading.Event(), []
                    results.append((done, result))
                    with guard.lock:
                        guard.requests[marker] = (done, result)
                    guard.notify("main", None)
                    guard.notify("main", None)
                    guard.enqueue("main", None, marker)
                resume.set()
                for (done, result), expected in zip(results, ("before", "after")):
                    self.assertTrue(done.wait(5))
                    self.assertEqual(result, [{self.rel: expected}])
            finally:
                resume.set()
                guard.close()

    @unittest.skipUnless(os.name == "nt" or shutil.which("node"), "No native watcher")
    def test_native_directory_move_and_atomic_replacement(self):
        self.start()
        self.assertTrue(self.index.native)
        source = self.root / "Catalogs/Sample"
        target = source.with_name("Перенесённый")
        source.rename(target)
        moved = self.rel.replace("Sample", target.name)
        self.until(lambda: moved in self.index.hashes and self.rel not in self.index.hashes)
        replacement = self.folder / "temp"
        replacement.write_bytes(b"replacement")
        replacement.replace(self.root / moved)
        self.until(lambda: self.index.hashes.get(moved) == sha256(b"replacement").hexdigest())
        self.assertFalse(self.logs)

    @unittest.skipUnless(os.name == "nt" or shutil.which("node"), "No native watcher")
    def test_native_repeated_atomic_replacement(self):
        self.start()
        self.assertTrue(self.index.native)
        created = self.root / "Documents/New/Ext/ObjectModule.bsl"
        created.parent.mkdir(parents=True)
        for file in (self.module, self.config, created):
            rel = file.relative_to(self.root).as_posix()
            for i in range(3):
                text = f"{rel} {i}".encode()
                replacement = self.folder / "temp"
                replacement.write_bytes(text)
                replacement.replace(file)
                self.until(lambda: self.index.hashes.get(rel) == sha256(text).hexdigest())
        self.assertTrue(self.index.native)
        self.assertFalse(self.logs)

    @contextmanager
    def paused(self):
        """The watcher sees everything done inside only afterwards, whatever the speed of the machine."""
        process = self.guard.process
        if os.name == "nt":
            handle = ctypes.c_void_p(int(process._handle))
            self.assertEqual(ctypes.windll.ntdll.NtSuspendProcess(handle), 0)
        else:
            process.send_signal(signal.SIGSTOP)
        try:
            yield
        finally:
            if os.name == "nt":
                ctypes.windll.ntdll.NtResumeProcess(handle)
            else:
                process.send_signal(signal.SIGCONT)

    def edits_are_seen(self, *files):
        for file in files:
            rel = file.relative_to(self.root).as_posix()
            for text in (b"first " + rel.encode(), b"second " + rel.encode()):
                file.write_bytes(text)
                self.until(lambda: self.index.hashes.get(rel) == sha256(text).hexdigest())
                # A scan still in progress gives no snapshot, but a stale one is never given.
                hashes = self.guard.snapshot(self.project)
                self.assertTrue(hashes is None or hashes[rel] == sha256(text).hexdigest())

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("node") or watcher_command() == [str(SOURCE_WATCH)],
                         "The Python watcher and macOS do not follow a new folder")
    def test_replaced_root(self):
        self.start()
        fresh = self.folder / "fresh"
        shutil.copytree(self.root, fresh)
        with self.paused():
            self.root.rename(self.folder / "previous")
            fresh.rename(self.root)
            self.module.write_bytes(b"moved in")
        self.until(lambda: self.index.hashes.get(self.rel) == sha256(b"moved in").hexdigest())
        self.edits_are_seen(self.config, self.module)
        with self.paused():
            shutil.rmtree(self.root)
            self.module.parent.mkdir(parents=True)
            self.config.write_bytes(b"created again")
            self.module.write_bytes(b"created again")
        self.until(lambda: self.index.hashes.get(self.rel) == sha256(b"created again").hexdigest())
        self.edits_are_seen(self.config, self.module)
        self.assertTrue(self.index.native)
        self.assertFalse(self.logs)
        shutil.rmtree(self.root)
        self.until(lambda: not self.index.native)
        self.assertIsNone(self.guard.snapshot(self.project))

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("node"), "One watch per directory")
    def test_mass_delete_overflows_system_queue(self):
        documents, reports = self.root / "Documents", self.root / "Reports"
        for i in range(6000):
            (documents / str(i)).mkdir(parents=True)
        for i in range(20000):
            (reports / str(i)).mkdir(parents=True)
        self.start()
        self.until(lambda: self.index.native)

        def spent():
            """Processor time of the watcher. Neighbours on the same cores can make it two times longer."""
            fields = Path(f"/proc/{self.guard.process.pid}/stat").read_text().rsplit(")", 1)[1].split()
            return int(fields[11]) + int(fields[12])

        def delete(name, folders):
            """Return the new module and the time that the watcher has spent."""
            before = spent()
            with self.paused():
                for folder in folders:
                    shutil.rmtree(folder)
                created = self.root / "Catalogs" / name / "Ext/ObjectModule.bsl"
                created.parent.mkdir(parents=True)
                created.write_bytes(b"new")
            rel = created.relative_to(self.root).as_posix()
            self.until(lambda: rel in (self.guard.snapshot(self.project) or ()))
            return created, spent() - before

        setup = spent()
        # Too few paths to set the watches again. Closing 400 of them took up to 0.12 of setting all of them,
        # with a pass over all of them for each folder at least 0.47.
        _, few = delete("Few", [reports / str(i) for i in range(400)])
        self.assertLess(few, setup / 4)
        # Three events for a folder overflow the queue of 16384, so the new folder is not reported.
        created, mass = delete("New", [documents])
        # All watches are closed and set again: up to 1.6 of the first time, with such a pass at least 3.7.
        self.assertLess(mass, setup * 3)
        self.edits_are_seen(created, self.module)
        self.assertTrue(self.index.native)
        self.assertFalse(self.logs)

    @unittest.skipUnless(os.name == "nt" or shutil.which("node"), "No native watcher")
    def test_native_external_scope(self):
        descriptor = self.root / "Example.xml"
        descriptor.write_bytes(b"xml")
        self.project.update(kind="external", path=str(descriptor))
        self.guard = SourceGuard([self.project], self.folder / "sync",
                                 SimpleNamespace(add=lambda *args: self.logs.append(args)))
        self.addCleanup(self.guard.close)
        self.index = self.guard.projects["main"]
        self.until(lambda: self.index.native)
        module = self.root / "Example/Ext/ObjectModule.bsl"
        module.parent.mkdir(parents=True)
        for i in range(3):
            self.module.write_bytes(b"neighbour")
            for file in (module, descriptor):
                revision = self.guard.revision
                replacement = self.folder / "temp"
                replacement.write_bytes(str(i).encode())
                replacement.replace(file)
                rel = file.relative_to(self.root).as_posix()
                self.until(lambda: rel in self.guard.changes(revision, self.guard.token)["paths"])
        paths = self.guard.changes(0, self.guard.token)["paths"]
        self.assertEqual([p for p in paths if p.split("/")[0] not in ("Example", "Example.xml")], [])
        self.assertFalse(self.logs)

    def test_fallback_and_scope(self):
        with patch("source_guard.watcher_command", return_value=None):
            self.start()
        self.assertFalse(self.index.native)
        self.assertIsNone(self.guard.snapshot(self.project))
        self.assertTrue(self.guard.changes(0, "")["polling"])
        for rel in (".git/config", ".build/file", "../file", "Ext/../abc", "unrelated.txt", "/a"):
            self.assertFalse(self.index.accepts(rel))
        self.assertTrue(self.index.accepts(self.rel))
        self.assertTrue(self.index.accepts("Configuration.xml"))
        self.assertEqual(self.index.hashes[self.rel], sha256(b"old").hexdigest())

    @unittest.skipIf(sys.platform == "win32" or not shutil.which("node"), "Windows has its own watcher")
    def test_program_of_the_package_works_as_node(self):
        with patch.dict(os.environ, ONEC_NODE=shutil.which("node"), PATH=""):
            self.start()
        self.assertTrue(self.index.native)
        self.assertFalse(self.logs)

    def test_blocked_watcher_is_replaced_once(self):
        fallback = [sys.executable, "-c", WATCHER]
        silent = [sys.executable, "-c", "raise SystemExit(3)"]
        for command, reason in (([str(self.folder / "missing")], "missing"), (silent, "Код завершения: 3")):
            with self.subTest(reason=reason), \
                    patch("source_guard.watcher_command", side_effect=lambda rust=True: command if rust else fallback):
                self.logs.clear()
                self.start()
                self.assertTrue(self.index.native)
                self.assertEqual([log[2] for log in self.logs], ["Программа слежения не запустилась, работает запасная"])
                if command is silent:
                    self.assertEqual(self.logs[0][3], reason)
                self.guard.close()

    def test_blocked_fallback_is_not_repeated(self):
        silent = [[sys.executable, "-c", f"raise SystemExit({code})"] for code in (3, 4)]
        with patch("source_guard.watcher_command", side_effect=lambda rust=True: silent[not rust]):
            self.start()
            self.guard.listener.join(8)
        self.assertFalse(self.index.native)
        self.assertEqual([log[3] for log in self.logs], ["Код завершения: 3", "Код завершения: 4"])

    def test_watcher_that_ended_later_is_not_replaced(self):
        with patch("source_guard.watcher_command",
                   side_effect=lambda rust=True: [sys.executable, "-c", WATCHER, *(["5"] if rust else [])]):
            self.start()
            self.guard.listener.join(8)
        self.assertFalse(self.index.native)
        self.assertEqual([log[2:] for log in self.logs],
                         [("Наблюдение недоступно, включена периодическая сверка", "Код завершения: 5")])

    def test_move_subtree_and_recover_missed_history(self):
        with patch("source_guard.watcher_command", return_value=None):
            self.start()
        source = self.root / "Catalogs/Sample"
        target = source.with_name("Moved")
        source.rename(target)
        new_rel = self.rel.replace("Sample", "Moved")
        with patch.object(sync_hashes, "inventory", side_effect=AssertionError("unexpected full scan")):
            self.guard.notify("main", {"Catalogs/Sample", "Catalogs/Moved"})
            self.until(lambda: new_rel in self.index.hashes)
        self.assertNotIn(self.rel, self.index.hashes)
        self.assertEqual(self.index.hashes[new_rel], sha256(b"old").hexdigest())
        for i in range(130):
            self.guard.publish("main", {self.rel})
        self.assertTrue(self.guard.changes(0, self.guard.token)["reset"])

    def test_external_scope(self):
        self.project.update(kind="external", path=str(self.root / "Example.xml"))
        with patch("source_guard.watcher_command", return_value=None):
            self.guard = SourceGuard([self.project], self.folder, SimpleNamespace(add=lambda *_: None))
            self.addCleanup(self.guard.close)
            self.guard.listener.join(2)
        index = self.guard.projects["main"]
        self.assertTrue(index.accepts("Example.xml"))
        self.assertTrue(index.accepts("Example/Ext/ObjectModule.bsl"))
        self.assertFalse(index.accepts("Other/Ext/ObjectModule.bsl"))
        self.assertFalse(index.accepts("Examples.xml"))
        self.assertIsNone(index.hashes)
