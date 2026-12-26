"""Exercise workspace admission and publication using supervised stand-in platform commands."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]

from check_forms import descriptor, write
from language import using
from metadata import Dump
from process_log import PlatformFailure
from projects import Workspace
from storage import project_data


class DatabaseDump(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        area = self.root / "workspace"
        area.mkdir()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.root / "profile")))
        self.ws = Workspace(Dump(area))
        self.addCleanup(self.ws.close)
        self.version = "8.3.27.2130"
        self.ws.platform.versions = {self.version: self.root}
        self.main = self.project("Main")
        self.other = self.project("Other")
        self.addon = self.project("Addon", "NativeExtension", owner=self.main["id"])
        self.orphan = self.project("Orphan", "UnboundExtension")
        self.db, self.app = self.application(self.main, "Selected")
        self.other_db, self.other_app = self.application(self.other, "Other base")
        self.calls = []
        self.designer = self.enterContext(patch("platform_execution.DesignerBatch.run", side_effect=self.run_batch))
        self.ibcmd = self.enterContext(patch("platform_execution.IbcmdBatch.run", side_effect=self.run_batch))

    def change(self, op, **body):
        return self.ws.change(dict(op=op, revision=self.ws.state["revision"], **body), writer=self.ws.writer)

    def project(self, label, native="", owner=""):
        path = self.root / label
        tag = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>" if native else ""
        write(path, "Configuration.xml", descriptor("Configuration", native or label, properties=tag))
        return self.change("project", path=str(path), kind="extension" if native else "configuration", owner=owner,
                           label=label)["projects"][-1]

    def application(self, project, label, **options):
        folder = self.root / label
        folder.mkdir()
        db = folder / "1Cv8.1CD"
        db.write_bytes(label.encode())
        result = self.change("bind", owner=project["id"], base=dict(kind="file", folder=str(folder), name=label,
                                                                       version=self.version, **options))
        return db, result["apps"][-1]["id"]

    def run_batch(self, folder, base, common, title, flags, activity, event):
        self.assertEqual(folder, self.root)
        self.calls.append((base["name"], list(flags)))
        output = Path(flags[1] if flags[0] == "/DumpCfg" else flags[-1])
        self.assertTrue(output.is_relative_to(self.ws.runtime / "tmp"))
        output.write_bytes(Path(base["folder"], "1Cv8.1CD").read_bytes())
        activity.returned(0)
        return []

    def start(self, project, **body):
        return self.change("databaseDump", action="start", projectName=project["label"], **body)

    def finish(self, started):
        deadline = monotonic() + 10
        while monotonic() < deadline:
            result = self.change("databaseDump", action="status", operationId=started["operationId"])
            if result["state"] != "running" and not self.ws.busy():
                return result
            sleep(0.02)
        self.fail("Export did not finish")

    def verify(self, project, app, extension, content):
        result = self.finish(self.start(project, applicationId=app))
        self.assertEqual(result["state"], "done", result)
        self.assertEqual((result["projectId"], result["applicationId"], result["format"]), (project["id"], app, extension))
        out = Path(result["path"])
        self.assertEqual(out, project_data(Path(project["path"]), self.ws) / "bin" / f"{app}.{extension}")
        self.assertEqual(out.read_bytes(), content)
        return out

    def test_dump_step_language(self):
        for lang, main, addon in (("ru", "Выгрузка основной конфигурации", "Выгрузка расширения"),
                                  ("en", "Dumping the main configuration", "Dumping extension")):
            with using(lang):
                for project, title in ((self.main, main), (self.addon, addon + " · NativeExtension")):
                    result = self.finish(self.start(project, applicationId=self.app))
                    self.assertEqual(result["steps"][0]["title"], title)

    def test_uses_bound_database_and_native_extension_name(self):
        self.verify(self.main, self.app, "cf", b"Selected")
        self.verify(self.addon, self.app, "cfe", b"Selected")
        self.verify(self.other, self.other_app, "cf", b"Other base")
        self.assertEqual([name for name, _ in self.calls], ["Selected", "Selected", "Other base"])
        self.assertEqual([flags[:1] + flags[2:] for _, flags in self.calls],
                         [["/DumpCfg"], ["/DumpCfg", "-Extension", "NativeExtension"], ["/DumpCfg"]])
        self.assertFalse((Path(self.addon["path"]) / "bin").exists())
        self.assertEqual(self.db.read_bytes(), b"Selected")

    def test_uses_same_saved_ibcmd_mode_for_cf_and_cfe(self):
        _, app = self.application(self.main, "Autonomous", useStandalone=True)
        self.verify(self.main, app, "cf", b"Autonomous")
        self.verify(self.addon, app, "cfe", b"Autonomous")
        self.assertEqual([flags[:-1] for _, flags in self.calls],
                         [["config", "save"], ["config", "save", "--extension=NativeExtension"]])
        self.designer.assert_not_called()

    def test_rejects_cross_binding_ambiguous_project_and_orphan(self):
        with self.assertRaisesRegex(ValueError, "не привязана"):
            self.start(self.addon, applicationId=self.other_app)
        with self.assertRaisesRegex(ValueError, "основной конфигурацией"):
            self.start(self.orphan)
        with self.assertRaisesRegex(ValueError, "projectId"):
            self.start(self.addon, projectId=self.main["id"])
        self.change("project", kind="configuration", id=self.other["id"], path=self.other["path"], label=self.main["label"])
        with self.assertRaisesRegex(ValueError, "однозначный"):
            self.start(self.main)
        with self.assertRaisesRegex(ValueError, "устарела"):
            self.change("databaseDump", action="status", operationId="unknown")
        self.designer.assert_not_called()

    def test_failed_or_empty_output_cannot_replace_previous_file(self):
        previous = self.verify(self.main, self.app, "cf", b"Selected")

        def fail(*args):
            self.run_batch(*args)
            Path(args[4][1]).write_bytes(b"partial")
            raise PlatformFailure("Команда остановилась с ошибкой", "fixture")

        for action, message in ((fail, "Команда остановилась"), (lambda *args: [], "непустой файл CF")):
            with self.subTest(message=message):
                self.designer.side_effect = action
                result = self.finish(self.start(self.main))
                self.assertEqual(result["state"], "error", result)
                self.assertIn(message, result["message"])
                self.assertNotIn("path", result)
                self.assertEqual(previous.read_bytes(), b"Selected")
                self.assertEqual(list((self.ws.runtime / "tmp").iterdir()), [])

    def test_publication_failure_keeps_previous_file(self):
        previous = self.verify(self.main, self.app, "cf", b"Selected")
        previous.write_bytes(b"previous")
        with patch("database_dump.replace_file", side_effect=PermissionError("Файл занят")):
            result = self.finish(self.start(self.main))
        self.assertEqual(result["state"], "error", result)
        self.assertIn("Файл занят", result["message"])
        self.assertNotIn("path", result)
        self.assertEqual(previous.read_bytes(), b"previous")
        self.assertEqual(list((self.ws.runtime / "tmp").iterdir()), [])

    def test_extension_changed_while_export_running_keeps_previous_file(self):
        previous = self.verify(self.addon, self.app, "cfe", b"Selected")
        descriptor_path = Path(self.addon["path"]) / "Configuration.xml"

        def renamed(*args):
            result = self.run_batch(*args)
            descriptor_path.write_bytes(descriptor_path.read_bytes().replace(b"NativeExtension", b"NewExtension"))
            return result

        self.designer.side_effect = renamed
        result = self.finish(self.start(self.addon))
        self.assertEqual(result["state"], "error", result)
        self.assertIn("изменились", result["message"])
        self.assertEqual(previous.read_bytes(), b"Selected")


if __name__ == "__main__":
    unittest.main()
