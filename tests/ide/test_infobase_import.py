"""Import admission, exclusive publication and rollback with a stand-in for Designer."""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]

import app
from check_forms import descriptor, write
from language import using
from project_setup import destination
import storage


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
        self.assertFalse(options["extension"])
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
        self.assertEqual(self.db.read_bytes(), b"fixture")
        self.assertTrue((self.area / result["configurationPath"]).is_file())
        with self.assertRaisesRegex(ValueError, "уже привязана"):
            self.change(folder=str(self.base / ".." / self.base.name), projectName="Other")
        self.assertEqual(self.export.call_count, 1)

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
            target.mkdir()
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
