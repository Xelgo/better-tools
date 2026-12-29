"""Import admission, exclusive publication and rollback with a stand-in for Designer."""

import errno
import json
import shutil
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]

import app
import attribute_removal
import bsl_service
import sources
from check_forms import descriptor, write
from language import using
from process_log import ProcessLog
from project_setup import destination, export_projects
from reader_processes import OperationStopped
import storage
import project_removal
import project_setup


class InfobaseImport(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.area = self.root / "workspace"
        self.area.mkdir()
        self.base = self.root / "database"
        self.base.mkdir()
        self.db = self.base / "1Cv8.1CD"
        self.db.write_bytes(b"fixture")
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / "profile")))
        self.enterContext(patch("project_setup.generation_id", return_value="a" * 40))
        self.export = self.enterContext(patch("project_setup.export", side_effect=self.dump))
        self.ws = app.Workspace(app.Dump(self.area))
        self.addCleanup(self.ws.close)
        self.ws.platform.versions = {"8.3.27.2130": self.root}
        self.request = dict(op="mcpImportInfobase", action="start", folder=str(self.base),
                            version="8.3.27.2130", projectName="Imported")

    def dump(self, folder, base, target, **options):
        self.assertEqual(folder, self.root)
        self.assertEqual(base["folder"], str(self.base))
        self.assertNotIn("useStandalone", base)
        self.assertIs(base.get("fastExport", False), False)
        self.assertFalse(options["extension"])
        if target != self.area / "Imported/cf":
            self.assertTrue(target.is_relative_to(self.ws.runtime / "tmp"))
        write(target, "Configuration.xml", descriptor("Configuration", "Fixture"))
        write(target, "ConfigDumpInfo.xml", "<ConfigDumpInfo><ConfigVersions/></ConfigDumpInfo>")

    def change(self, **body):
        return self.ws.change(dict(self.request, **body), writer=self.ws.writer)

    def finish(self, started):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = self.ws.infobase_import_status(started["operationId"])
            if result["state"] != "running" and not self.ws.busy():
                return result
            time.sleep(0.02)
        self.fail("Import worker did not finish")

    def assert_empty_registry(self):
        for state in (self.ws.state, json.loads(self.ws.file.read_bytes()), json.loads(self.ws.index.read_bytes())):
            self.assertEqual((state["projects"], state["apps"], state["defaults"], state["revision"]), ([], [], {}, 0))
        self.assertEqual(self.db.read_bytes(), b"fixture")

    def test_mcp_counts_files_while_exporting(self):
        release = threading.Event()

        def paused(*args, **options):
            self.dump(*args, **options)
            if not release.wait(5):
                raise ValueError("Missing test signal")
            options["on_return"](0)

        self.export.side_effect = paused
        started = self.change()
        try:
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                current = self.ws.infobase_import_status(started["operationId"])
                if current["steps"] and current["steps"][-1].get("files") == 2:
                    break
                time.sleep(0.02)
            self.assertEqual(current["state"], "running")
            step = current["steps"][-1]
            self.assertEqual((step["engine"], step["threads"], step["files"]), ("designer", 1, 2))
            self.assertNotIn("fileCount", step)
            self.assertGreater(step["durationMs"], 0)
        finally:
            release.set()
        result = self.finish(started)
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(result["steps"][0]["files"], 2)
        self.assertEqual(result["durationMs"], result["platformMs"] + result["ideMs"])
        self.assertTrue(all(step["durationMs"] >= 0 for step in result["steps"]))

    def test_import_registers_once_and_rejects_duplicate(self):
        entered, release = threading.Event(), threading.Event()

        def paused(*args, **options):
            entered.set()
            if not release.wait(5):
                raise ValueError("Missing test signal")
            self.dump(*args, **options)

        self.export.side_effect = paused
        started = self.change()
        try:
            self.assertTrue(entered.wait(5))
            self.assert_empty_registry()
            with self.assertRaisesRegex(ValueError, "Дождитесь завершения"):
                self.change(projectName="Other")
        finally:
            release.set()
        result = self.finish(started)
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(result["projectId"], self.ws.state["projects"][0]["id"])
        self.assertEqual(result["applicationId"], self.ws.state["apps"][0]["id"])
        self.assertEqual(self.ws.state["apps"][0]["base"]["folder"], str(self.base))
        self.assertIs(self.ws.state["apps"][0]["base"].get("fastExport", False), False)
        self.assertEqual(self.db.read_bytes(), b"fixture")
        self.assertTrue((self.area / result["configurationPath"]).is_file())
        with self.assertRaisesRegex(ValueError, "уже привязана"):
            self.change(folder=str(self.base / ".." / self.base.name), projectName="Other")
        self.assertEqual(self.export.call_count, 1)

    def test_live_counts_belong_to_the_hash_step(self):
        snapshots = []
        activity = ProcessLog(snapshots.append, "import", 1)

        def scan(*args, progress):
            progress(128)
            progress(1)  # A delayed report from another worker.
            return [], dict.fromkeys(range(130)), []

        with patch("project_setup.core", SimpleNamespace(export_tree=scan, ExportLink=ValueError)):
            from project_setup import scan_export
            scan_export(self.root, {}, "", activity, self.area, "a" * 40, 2)
        steps = [item["steps"][-1] for item in snapshots if item["steps"] and "files" in item["steps"][-1]]
        self.assertEqual([step["files"] for step in steps], [128, 130])
        self.assertTrue(all("SHA-256" in step["title"] for step in steps))
        self.assertEqual(steps[-1]["fileCount"], 130)

    def test_worker_failure_releases_queue(self):
        def scan(*args, progress):
            raise RuntimeError("worker failed")

        with patch("project_setup.core", SimpleNamespace(export_tree=scan, ExportLink=ValueError)):
            result = self.finish(self.change())
        self.assertEqual(result["state"], "error")
        self.assertIn("Не удалось проверить выгрузку из базы", result["message"])
        self.assertFalse((self.area / "Imported").exists())
        self.assert_empty_registry()
        self.assertEqual(self.finish(self.change())["state"], "done")

    def test_cancel_native_scan_before_publication(self):
        def scan(*args, progress):
            self.ws.platform.active.stop()
            args[-1].check()
            self.fail("parallel scan did not receive stop")

        with patch("project_setup.core", SimpleNamespace(export_tree=scan, ExportLink=ValueError)):
            result = self.finish(self.change())
        self.assertEqual(result["state"], "cancelled")
        self.assertFalse((self.area / "Imported").exists())
        self.assert_empty_registry()

    def test_generation_mismatch_stops_parallel_scan(self):
        scanning = threading.Event()
        interrupted = threading.Event()

        def scan(*args, progress):
            child = args[-1]
            scanning.set()
            if child.stopped.wait(5):
                interrupted.set()
            child.check()
            self.fail("scan was not interrupted")

        calls = []

        def generation(*args):
            calls.append(args[-1])
            if len(calls) == 1:
                return "a" * 40
            self.assertTrue(scanning.wait(5))
            return "b" * 40

        with (patch("project_setup.core", SimpleNamespace(export_tree=scan, ExportLink=ValueError)),
              patch("project_setup.generation_id", generation)):
            result = self.finish(self.change())
        self.assertIn("изменились данные", result["message"])
        self.assertTrue(interrupted.is_set())
        self.assertFalse((self.area / "Imported").exists())
        self.assert_empty_registry()

    def test_import_messages(self):
        def cancel(*args, **kwargs):
            self.ws.platform.active.stop()
            raise ValueError

        self.export.side_effect = cancel
        for lang, text in (("ru", "Импорт ИБ остановлен."), ("en", "Infobase import stopped.")):
            with using(lang):
                result = self.finish(self.change())
                self.assertEqual(result["state"], "cancelled")
                self.assertTrue(result["message"].startswith(text), result)

        save = self.ws.save

        def fail_after_save(state):
            save(state)
            raise OSError("watcher")

        self.export.side_effect = self.dump
        with using("en"), patch.object(self.ws, "save", fail_after_save):
            self.assertEqual(self.finish(self.change())["state"], "done")
        warning, = [e for e in self.ws.events.read(0)["entries"] if e["details"] == "watcher"]
        self.assertEqual(warning["source"], "Projects")
        self.assertEqual(warning["message"], "Project imported. Could not refresh file watchers.")

    def test_direct_import_preserves_identity_and_settings(self):
        target = self.area / "Imported"
        original = []

        def capture(*args, **options):
            self.dump(*args, **options)
            self.assertEqual(args[2], target / "cf")
            original.append(args[2].parent.stat())

        self.export.side_effect = capture
        with (patch("project_setup.import_staging", side_effect=AssertionError("staging")),
              patch("project_setup.copy_project", side_effect=AssertionError("copy")),
              patch("shutil.copyfileobj", wraps=shutil.copyfileobj) as copies):
            result = self.finish(self.change())
        self.assertEqual(result["state"], "done", result)
        copies.assert_not_called()
        self.assertTrue(os.path.samestat(original[0], target.stat()))
        self.assertTrue((target / "cf/.BetterTools/.gitignore").is_file())
        self.assertNotIn("Перенос файлов в проект", [s["title"] for s in result["steps"]])

    def test_interrupted_direct_export_keeps_other_writes_and_can_retry(self):
        target = self.area / "Imported/cf"

        def interrupt(*args, **options):
            self.assertEqual(args[2], target)
            write(target, "Configuration.xml", "partial")
            write(target, "notes.txt", "mine")
            self.ws.platform.active.stop()
            self.ws.platform.active.check()

        self.export.side_effect = interrupt
        self.assertEqual(self.finish(self.change())["state"], "cancelled")
        self.assert_empty_registry()
        self.assertFalse(target.parent.exists())
        saved, = (self.ws.runtime / "imports").rglob("Configuration.xml")
        self.assertEqual(saved.read_text("utf-8-sig"), "partial")
        self.assertEqual((saved.parent / "notes.txt").read_text("utf-8-sig"), "mine")
        self.assertTrue(any(str(saved.parent.relative_to(self.area)) in e["message"] for e in self.ws.events.read(0)["entries"]))
        self.export.side_effect = self.dump
        self.assertEqual(self.finish(self.change())["state"], "done")

    def test_direct_batch_fails_on_second_extension(self):
        paths = {"": self.root / "New/cf", "One": self.root / "New/cfe/One", "Two": self.root / "New/cfe/Two"}
        activity = ProcessLog(lambda _: None, "test", 7)

        def dump(folder, base, target, *, extension, **kwargs):
            self.assertEqual(target, paths[extension])
            self.assertTrue(all(path.is_dir() for path in paths.values()))
            fields = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>" if extension else ""
            write(target, "Configuration.xml", descriptor("Configuration", extension or "Main", properties=fields))
            if extension == "Two":
                raise ValueError("failed second extension")

        self.export.side_effect = dump
        with storage.workspace_scope(self.ws), self.assertRaisesRegex(ValueError, "failed second extension"):
            with export_projects(self.root, {}, self.root, paths, activity):
                self.fail("partial registration")
        self.assertFalse((self.root / "New").exists())

    def test_file_added_before_platform_launch_is_not_overwritten(self):
        target = self.area / "Imported/cf/Configuration.xml"

        def generation(*args):
            write(target.parent, target.name, "mine")
            return "a" * 40

        with patch("project_setup.generation_id", generation):
            self.assertEqual(self.finish(self.change())["state"], "error")
        self.export.assert_not_called()
        self.assertEqual(target.read_text("utf-8-sig"), "mine")
        self.assert_empty_registry()

    def test_reserved_empty_folder_is_restored(self):
        target = self.area / "Imported"
        target.mkdir()
        with patch.object(self.ws, "save", side_effect=ValueError("registration failure")):
            result = self.finish(self.change())
        self.assertIn("registration failure", result["message"])
        self.assertEqual(list(target.iterdir()), [])
        self.assertEqual(self.finish(self.change())["state"], "done")

    def test_busy_windows_folder_uses_verified_copy(self):
        (self.area / "Imported/cf").mkdir(parents=True)  # Reimport with an existing layout.
        busy = PermissionError("sharing violation")
        busy.winerror = 32
        with patch("project_setup.rename_new", side_effect=busy) as moves:
            result = self.finish(self.change())
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(moves.call_count, 3)
        step, = [s for s in result["steps"] if s["title"] == "Перенос файлов в проект"]
        self.assertEqual((step["files"], step["fileCount"]), (3, 3))

    if os.name == "nt":
        def test_shared_folder_inherits_windows_access(self):
            shared = self.root / "Shared"
            shared.mkdir()

            def acl(file):
                raw = subprocess.check_output(["icacls", file])
                return raw[len(os.fsencode(file)):].split()

            # 一个额外的可继承读取授权。用同级新建文件作为参照，避免依赖系统语言。
            subprocess.run(["icacls", shared, "/grant", "*S-1-5-11:(OI)(CI)(RX)"], check=True,
                           stdout=subprocess.PIPE)
            reference = shared / "Reference"
            reference.mkdir()
            sample = reference / "Configuration.xml"
            sample.touch()
            with storage.workspace_scope(self.ws), self.extensions(ProcessLog(lambda _: None, "test", 1), shared):
                for name in ("One", "Two"):
                    actual = shared / name / "Configuration.xml"
                    self.assertEqual(acl(actual), acl(sample))
                    self.assertEqual(acl(shared / name), acl(reference))

    def test_cleanup_failure_does_not_undo_registration_or_notification(self):
        (self.area / "Imported/cf").mkdir(parents=True)  # Reimport with an existing layout.
        remove = shutil.rmtree
        locked = []

        def fail(path, *args, **kwargs):
            if Path(path).name.startswith("bt-import-"):
                locked.append(path)
                raise PermissionError("busy export")
            return remove(path, *args, **kwargs)

        with (patch("project_setup.rename_new", side_effect=OSError(errno.EXDEV, "volume")),
              patch("storage.shutil.rmtree", fail),
              patch.object(self.ws, "initialize_git", return_value={}) as git,
              patch.object(self.ws, "notify_import") as notify,
              patch.object(self.ws.events, "add", wraps=self.ws.events.add) as events):
            result = self.finish(self.change())
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(result["projectId"], self.ws.state["projects"][0]["id"])
        self.assertTrue((self.area / result["configurationPath"]).is_file())
        git.assert_called_once()
        notify.assert_called_once_with(1, projectId=result["projectId"], refresh=True)
        self.assertEqual(len(locked), 1)
        self.assertTrue(any(call.args[0] == "warning" and "busy export" in str(call) and any(str(locked[0]) in arg for arg in call.args)
                            for call in events.call_args_list))

    def test_corrupt_copy_stops_registration(self):
        (self.area / "Imported/cf").mkdir(parents=True)  # Reimport with an existing layout.
        with (patch("project_setup.rename_new", side_effect=OSError(errno.EXDEV, "volume")),
              patch("project_setup.file_digest") as digest):
            digest.return_value.digest.return_value = b"corrupt"
            result = self.finish(self.change())
        self.assertIn("Копия не прошла проверку", result["message"])
        self.assert_empty_registry()
        self.assertEqual(list((self.area / "Imported/cf").iterdir()), [])

    def test_foreign_files_survive_rollback(self):
        target = self.area / "Imported/cf"

        def fail(state):
            (target / "Configuration.xml").write_bytes(b"changed by user")
            (target / "extra").write_bytes(b"new")
            raise ValueError("registration failure")

        with patch.object(self.ws, "save", fail):
            self.assertEqual(self.finish(self.change())["state"], "error")
        self.assert_empty_registry()
        self.assertEqual((target / "Configuration.xml").read_bytes(), b"changed by user")
        self.assertEqual((target / "extra").read_bytes(), b"new")
        self.assertFalse((target / "ConfigDumpInfo.xml").exists())

    def test_save_during_return_survives_staging_cleanup(self):
        (self.area / "Imported/cf").mkdir(parents=True)  # Reimport with an existing layout.
        target = self.area / "Imported"

        def race(source, destination):
            if source == target / "cf":
                write(source, "Ext/Late.bsl", "// saved at rollback")
                (source / "Configuration.xml").write_bytes(b"later version")
            storage.rename_new(source, destination)

        with (patch("project_setup.rename_new", side_effect=race),
              patch.object(self.ws, "save", side_effect=ValueError("registration failure"))):
            self.assertEqual(self.finish(self.change())["state"], "error")
        self.assert_empty_registry()
        self.assertEqual((target / "cf/Ext/Late.bsl").read_text("utf-8-sig"), "// saved at rollback")
        self.assertEqual((target / "cf/Configuration.xml").read_bytes(), b"later version")
        self.assertFalse((target / "cf/ConfigDumpInfo.xml").exists())

    def test_late_file_wins(self):
        target = self.area / "Imported"

        def claim(parent, name):
            path = destination(parent, name)
            path.write_bytes(b"claimed")
            return path

        with patch("project_setup.destination", side_effect=claim):
            self.assertEqual(self.finish(self.change())["state"], "error")
        self.assertEqual(target.read_bytes(), b"claimed")
        self.assert_empty_registry()

    def extensions(self, activity, parent, *, staged=False):
        paths = {name: parent / name for name in ("One", "Two")}

        def export(folder, base, path, *, extension, **options):
            fields = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"
            write(path, "Configuration.xml", descriptor("Configuration", extension, properties=fields))
            write(path, "Ext/Module.bsl", "// " + extension)
        self.export.side_effect = export
        if staged:
            return project_setup.staged_export_projects(self.root, {}, parent, paths, activity)
        return export_projects(self.root, {}, parent, paths, activity)

    def test_return_both_extensions_by_rename(self):
        with storage.workspace_scope(self.ws), patch("project_setup.rename_new", wraps=storage.rename_new) as moves:
            with self.assertRaisesRegex(ValueError, "registration failure"):
                with self.extensions(ProcessLog(lambda _: None, "test", 1), self.root, staged=True):
                    self.assertTrue((self.root / "One/.BetterTools/.gitignore").is_file())
                    self.assertTrue((self.root / "Two/Ext/Module.bsl").is_file())
                    raise ValueError("registration failure")
            self.assertEqual(moves.call_count, 4)
            self.assertEqual([c.args for c in moves.call_args_list[2:]],
                             [c.args[::-1] for c in reversed(moves.call_args_list[:2])])
        for name in ("One", "Two"):
            self.assertFalse((self.root / name).exists())

    def test_cross_volume_verified_copy_and_cancel(self):
        def transfer(snapshot):
            step = snapshot["steps"][-1]
            return step if step["title"] == "Перенос файлов в проект" and "files" in step else None

        snapshots = []
        activity = ProcessLog(snapshots.append, "test", 1)
        with storage.workspace_scope(self.ws), patch("project_setup.rename_new", side_effect=OSError(errno.EXDEV, "volume")):
            with self.extensions(activity, self.root, staged=True):
                self.assertEqual((self.root / "Two/Ext/Module.bsl").read_text("utf-8-sig"), "// Two")
            counts = [(step["files"], step["fileCount"]) for s in snapshots if (step := transfer(s))]
            self.assertEqual(counts, sorted(counts))
            self.assertEqual(counts[-1], (6, 6))
            self.assertEqual({total for _, total in counts}, {6})

        def stop(snapshot):
            if (step := transfer(snapshot)) and step["files"]:
                self.assertEqual(step["fileCount"], 6)
                activity.control.stop()

        activity = ProcessLog(stop, "test", 1)
        with storage.workspace_scope(self.ws), patch("project_setup.rename_new", side_effect=OSError(errno.EXDEV, "volume")):
            with self.assertRaises(OperationStopped), self.extensions(activity, self.area, staged=True):
                self.fail("cancelled export reached registration")
        self.assertFalse((self.area / "One").exists())
        self.assertFalse((self.area / "Two").exists())

    def fail_old_removal(self):
        self.assertEqual(self.finish(self.change())["state"], "done")
        root = self.area / "Imported/cf"
        write(root, "Reports/Old.xml", "old report")
        entered, release = threading.Event(), threading.Event()

        def held(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise AssertionError("Missing test signal")
            raise PermissionError("busy")

        self.enterContext(patch("project_removal.delete_directory", held))
        self.addCleanup(release.set)
        self.ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        self.assertTrue(entered.wait(5))
        return root, release

    def test_failed_removal_cannot_mix_old_reports_into_reimport(self):
        root, release = self.fail_old_removal()
        second = self.finish(self.change())
        self.assertEqual(second["state"], "done", second)
        release.set()
        self.ws.removals.worker.join()
        self.assertFalse((root / "Reports").exists())
        old, = root.rglob("Old.xml")
        job, = self.ws.progress()["removals"]
        self.assertEqual(job["state"], "error")
        self.assertIn(str(old.parent), job["message"])
        self.assertTrue((root / "Configuration.xml").is_file())
        self.assertEqual(len(list((self.ws.runtime / "removals").glob("*.json"))), 1)

    def test_failed_removal_interrupts_export_before_publication(self):
        root, release = self.fail_old_removal()
        stopped = threading.Event()

        def exporting(*args, **kwargs):
            control = self.ws.platform.active
            release.set()
            if control.stopped.wait(5):
                stopped.set()
            control.check()
            self.fail("export ran to completion")

        self.export.side_effect = exporting
        result = self.finish(self.change())
        self.assertTrue(stopped.is_set(), result)
        self.assertEqual(result["state"], "cancelled")
        self.ws.removals.worker.join()
        self.assertEqual(self.ws.state["projects"], [])
        self.assertTrue((root / "Reports/Old.xml").is_file())
        self.assertTrue((root / "Configuration.xml").is_file())

    def test_import_while_old_files_are_being_removed(self):
        def dump(*args, **options):
            self.dump(*args, **options)
            write(args[2], "Ext/SessionModule.bsl", "// old" if self.export.call_count == 1 else "// new")

        self.export.side_effect = dump
        self.assertEqual(self.finish(self.change())["state"], "done")
        root = self.area / "Imported/cf"
        marker = root / ".BetterTools/.gitignore"
        before = marker.stat()
        entered, release = threading.Event(), threading.Event()
        caller = threading.current_thread()
        delete = project_removal.delete_directory

        def held(*args, **kwargs):
            self.assertIsNot(threading.current_thread(), caller)
            entered.set()
            if not release.wait(10):
                raise AssertionError("Missing test signal")
            return delete(*args, **kwargs)

        with patch("project_removal.delete_directory", held):
            try:
                result = self.ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
                self.assertEqual(result["projects"], [])
                self.assertTrue(entered.wait(5))
                self.assertFalse((root / "Configuration.xml").exists())
                self.assertFalse(self.ws.busy())
                self.assertEqual(self.ws.progress()["removals"][0]["state"], "running")
                second = self.finish(self.change())
                self.assertEqual(second["state"], "done", second)
                current = app.Dump(root)
                module = "Ext/SessionModule.bsl"
                old, = (p for p in root.rglob("SessionModule.bsl") if p != root / module)
                self.assertTrue(sources.git_excluded(old))
                self.assertEqual(list(bsl_service.project_files(current)), [module])
                self.assertEqual({rel for rel, _ in attribute_removal.files(current) if rel.endswith(".bsl")}, {module})
                self.assertEqual(set(sources.inventory(root)), {"Configuration.xml", module})
                self.assertEqual(bsl_service.search_code(current, "old", False, 10)["results"], [])
                hit, = bsl_service.search_code(current, "new", False, 10)["results"]
                self.assertEqual(hit["modulePath"], module)
                found = sources.discover(dict(mode="folder", path=str(root)), set())
                self.assertEqual([p["relative"] for p in found["projects"]], ["."])
                self.assertEqual(found["skipped"], [])
            finally:
                release.set()
        self.ws.removals.worker.join()
        job, = self.ws.progress()["removals"]
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["process"]["steps"][-1]["files"], 3)
        self.assertTrue(os.path.samestat(before, marker.stat()))
        self.assertTrue((root / "Configuration.xml").is_file())
        self.assertTrue((root / "Ext/SessionModule.bsl").is_file())

    def test_finder_file_and_copy_progress_with_saved_settings(self):
        root = self.area / "Imported/cf"
        write(root, ".BetterTools/settings", "keep")
        write(root, ".DS_Store", "finder")

        def finder(*args, **options):
            self.dump(*args, **options)
            write(args[2], "Ext/SessionModule.bsl", "// source")
            write(root.parent, ".DS_Store", "late")

        self.export.side_effect = finder
        with patch("project_setup.rename_new", side_effect=OSError(errno.EXDEV, "volume")):
            result = self.finish(self.change())
        self.assertEqual(result["state"], "done", result)
        step, = [s for s in result["steps"] if s["title"] == "Перенос файлов в проект"]
        self.assertEqual((step["files"], step["fileCount"]), (3, 3))
        self.assertEqual((root / ".BetterTools/settings").read_text("utf-8-sig"), "keep")
        self.assertEqual((root / ".DS_Store").read_text("utf-8-sig"), "finder")
        self.assertEqual((root.parent / ".DS_Store").read_text("utf-8-sig"), "late")

    def second_window(self):
        old = self.ws
        self.ws = app.Workspace(app.Dump(self.area))
        self.addCleanup(self.ws.close)
        self.ws.platform.versions = old.platform.versions
        return old

    def test_second_window_export_retains_old_files_separately_on_failure(self):
        root, release = self.fail_old_removal()
        first = self.second_window()

        def exporting(*args, **options):
            release.set()
            first.removals.worker.join()
            self.dump(*args, **options)

        self.export.side_effect = exporting
        result = self.finish(self.change())
        self.assertEqual(result["state"], "done", result)
        self.assertTrue((root / "Configuration.xml").is_file())
        self.assertFalse((root / "Reports").exists())
        old, = root.rglob("Old.xml")
        self.assertIn(str(old.parent), first.progress()["removals"][0]["message"])

    def test_second_window_reimports_during_removal(self):
        root, release = self.fail_old_removal()
        first = self.second_window()
        try:
            result = self.finish(self.change())
            self.assertEqual(result["state"], "done", result)
        finally:
            release.set()
        first.removals.worker.join()
        self.assertFalse((root / "Reports").exists())
        self.assertTrue((root / "Configuration.xml").is_file())
        self.assertEqual(first.progress()["removals"][0]["state"], "error")

    def test_export_error_leaves_no_project(self):
        self.export.side_effect = OSError("Export failure")
        result = self.finish(self.change())
        self.assertEqual(result["state"], "error")
        self.assertIn("Export failure", result["message"])
        self.assert_empty_registry()
        self.assertFalse((self.area / "Imported").exists())
        self.assertEqual(list((self.ws.runtime / "tmp").iterdir()), [])

    def test_destination_claimed_during_export_is_preserved(self):
        target = self.area / "Imported"

        def competing_export(*args, **options):
            (target / "mine.txt").write_bytes(b"mine")
            self.dump(*args, **options)

        self.export.side_effect = competing_export
        result = self.finish(self.change())
        self.assertEqual(result["state"], "error")
        self.assertIn("Папка уже существует", result["message"])
        self.assert_empty_registry()
        self.assertEqual([(p.name, p.read_bytes()) for p in target.iterdir()], [("mine.txt", b"mine")])

    def test_empty_destination_claimed_after_final_check_is_preserved(self):
        def claim(parent, name):
            target = destination(parent, name)
            target.mkdir()
            return target

        with patch("project_setup.destination", side_effect=claim):
            result = self.finish(self.change())
        self.assertEqual(result["state"], "error")
        self.assert_empty_registry()
        self.assertEqual(list((self.area / "Imported").iterdir()), [])

    def test_failed_registry_publication_rolls_back_sources_and_binding(self):
        write_json = storage.write_json

        def fail_index(path, data):
            if path == self.ws.index:
                raise OSError("Registry failure")
            write_json(path, data)

        with patch("storage.write_json", side_effect=fail_index):
            result = self.finish(self.change())
        self.assertEqual(result["state"], "error")
        self.assertIn("Registry failure", result["message"])
        self.assert_empty_registry()
        self.assertFalse((self.area / "Imported").exists())
        self.assertEqual(list((self.ws.runtime / "sync").glob("import-*.json")), [])
        result = self.finish(self.change())
        self.assertEqual(result["state"], "done", result)


if __name__ == "__main__":
    unittest.main()
