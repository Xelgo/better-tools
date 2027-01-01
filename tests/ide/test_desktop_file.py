"""Запуск IDE с файлом не создаёт рабочую область в подключённом проекте."""

from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
from unicodedata import normalize
import unittest
from unittest.mock import patch

import test_module_panel as browser
from check_forms import descriptor, project, write

sys.path.insert(0, str(browser.ROOT / "ide/packages/desktop/one-c"))
from app import Dump, Workspace
from desktop_file import locate
from storage import EXTERNAL_FOLDER_MARKER, exclusive_lock, profile, root_key
from workspace_mcp import reader_lock, window_file, window_open


class DesktopFile(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")))
        self.source = self.folder / "Отдельный проект"
        self.data = project(self.source)

    def test_direct_and_registered(self):
        rel = self.data["path"] + "/Ext/Form.xml"
        file = self.source / rel
        expected = dict(root=str(self.source), project=str(self.source), path=rel)
        self.assertEqual(locate(file), expected)
        area = self.folder / "Рабочая область"
        area.mkdir()
        ws = Workspace(Dump(area))
        self.addCleanup(ws.close)
        ws.change(dict(op="project", revision=0, kind="configuration", path=str(self.source)))
        self.assertEqual(locate(file), dict(expected, root=str(area)))
        self.assertFalse((self.source / ".metadata").exists())
        self.assertFalse((self.source / ".build").exists())
        report = self.folder / "МойОтчёт.xml"
        write(self.folder, report.name, descriptor("ExternalReport", report.stem))
        ws.change(dict(op="project", revision=ws.state["revision"], kind="external", path=str(report)))
        self.assertEqual(locate(report), dict(root=str(area), project=str(report), path=report.name))

    @unittest.skipUnless(sys.platform == "darwin", "macOS preserves canonically equivalent APFS names")
    def test_disk_spelling(self):
        for disk, incoming in (("NFC", "NFD"), ("NFD", "NFC")):
            with self.subTest(disk=disk):
                source = self.folder / normalize(disk, "Мой учёт " + disk)
                area = self.folder / normalize(disk, "Рабочий отчёт " + disk)
                area.mkdir()
                project(source)
                rel = normalize(disk, "Мой отдел/Новый отчёт.bsl")
                write(source, rel, "// Текст")
                file = Path(normalize(incoming, str(source / rel)))
                self.assertTrue(file.samefile(source / rel))
                expected = dict(root=str(source), project=str(source), path=rel)
                self.assertEqual(locate(file), expected)
                ws = Workspace(Dump(area))
                self.addCleanup(ws.close)
                ws.change(dict(op="project", revision=0, kind="configuration", path=str(source)))
                with reader_lock(area, desktop=True):
                    self.assertEqual(locate(file), dict(expected, root=str(area)))
                    self.assertTrue(window_open(Path(normalize(incoming, str(area)))))

    @unittest.skipUnless(sys.platform == "darwin", "macOS workspace saved with a decomposed path")
    def test_saved_spelling(self):
        area = self.folder / "Мой учёт"
        area.mkdir()
        saved = Path(normalize("NFD", str(area)))
        key = sha256(os.fsencode(saved)).hexdigest()
        ws = Workspace(Dump(saved), profile() / "workspaces" / (key + ".json"))
        self.addCleanup(ws.close)
        old_source = normalize("NFD", str(self.source))
        ws.change(dict(op="project", revision=0, kind="configuration", path=old_source))
        self.assertEqual(root_key(area), key)
        self.assertEqual(locate(self.source / "Configuration.xml"),
                         dict(root=str(saved), project=old_source, path="Configuration.xml"))

    def test_ambiguous_project(self):
        for name in ("Первая", "Вторая"):
            area = self.folder / name
            area.mkdir()
            ws = Workspace(Dump(area))
            self.addCleanup(ws.close)
            ws.change(dict(op="project", revision=0, kind="configuration", path=str(self.source)))
        first, second = (self.folder / name for name in ("Первая", "Вторая"))
        file = self.source / "Configuration.xml"
        ambiguous = dict(workspaces=sorted([str(first), str(second)]))
        self.assertEqual(locate(file), ambiguous)
        with reader_lock(first):
            self.assertEqual(locate(file), ambiguous)
        with reader_lock(second, desktop=True):
            self.assertEqual(locate(file), dict(root=str(second), project=str(self.source), path=file.name))
            with reader_lock(first, desktop=True):
                self.assertEqual(locate(file), ambiguous)
        with reader_lock(first, desktop=True):
            self.assertEqual(locate(file)["root"], str(first))
        self.assertEqual(locate(file), ambiguous)
        self.assertFalse((self.source / ".metadata").exists())

    def test_short_reader_collision(self):
        for suffix in (".lock", ".window"):
            with self.subTest(suffix=suffix), ExitStack() as other:
                other.enter_context(exclusive_lock(window_file(self.source).with_suffix(suffix), "busy"))
                with patch("time.sleep", side_effect=lambda delay: other.close()) as pause:
                    with reader_lock(self.source, desktop=True):
                        self.assertTrue(window_open(self.source))
                    pause.assert_called_once()
                self.assertFalse(window_open(self.source))

    def test_reader_stays_busy(self):
        with reader_lock(self.source), patch("time.sleep") as pause:
            with self.assertRaisesRegex(ValueError, "Рабочая область уже открыта"):
                with reader_lock(self.source):
                    self.fail("second reader")
            self.assertGreater(pause.call_count, 0)
            self.assertLessEqual(sum(call.args[0] for call in pause.call_args_list), 0.5)

    def test_external_folder(self):
        group = self.folder / "Внешние"
        report = group / "Отчёт/Отчёт.xml"
        write(group, report.relative_to(group), descriptor("ExternalReport", report.stem))
        self.assertIsNone(locate(report))
        (group / EXTERNAL_FOLDER_MARKER).parent.mkdir()
        (group / EXTERNAL_FOLDER_MARKER).write_text(json.dumps(dict(format=1, version="2.20")))
        self.assertEqual(locate(report), dict(root=str(group), project=str(report), path=report.name))
        module = report.with_suffix("") / "Ext/ObjectModule.bsl"
        write(group, module.relative_to(group), "// Текст")
        self.assertEqual(locate(module)["path"], "Отчёт/Ext/ObjectModule.bsl")
        self.assertFalse((group / ".metadata").exists())

    def test_open_folder_instead(self):
        for name in ("Отдельный.bsl", "Форма.xml", "Пример.epf", "Отчёт.erf",
                     "Отдельный проект/.metadata/BetterTools/tmp/Модуль.bsl",
                     "Отдельный проект/.BetterTools/Настройки.xml",
                     "Отдельный проект/.git/Служебный.xml", "Отдельный проект/Проверка.epf"):
            with self.subTest(name=name):
                write(self.folder, name, "")
                self.assertIsNone(locate(self.folder / name))
        self.assertIsNone(locate(self.source / "Нет.xml"))


@unittest.skipUnless(sys.platform == "darwin", "macOS open document event")
class DesktopTabs(browser.Browser):
    def test_reuse_navigator_tab(self):
        name = "НовыйОтчёт"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример",
              f"<CommonModule>{name}</CommonModule><CommonModule>Другой</CommonModule>"))
        for module in (name, "Другой"):
            write(self.root, f"CommonModules/{module}.xml", descriptor("CommonModule", module))
            write(self.root, f"CommonModules/{module}/Ext/Module.bsl", "// " + module)
        rel = f"CommonModules/{name}/Ext/Module.bsl"
        with self.session() as page, patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")):
            browser.open_module(page, rel)
            browser.open_module(page, "CommonModules/Другой/Ext/Module.bsl")
            target = locate(Path(normalize("NFD", str(self.root / rel))))
            self.assertEqual(target["path"], rel)
            page.evaluate("t => tabBar.openDocument(t.project, t.path)", target)
            page.wait_for_function("path => active?.ready && active.path === path", arg=rel)
            browser.expect(page.locator("#tabs .tab")).to_have_count(2)
