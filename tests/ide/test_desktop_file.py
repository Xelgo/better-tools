"""Запуск IDE с файлом не создаёт рабочую область в подключённом проекте."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

import test_module_panel as browser
from check_forms import descriptor, project, write

sys.path.insert(0, str(browser.ROOT / "ZCode/packages/desktop/one-c"))
from app import Dump, Workspace
from desktop_file import locate
from storage import EXTERNAL_FOLDER_MARKER, exclusive_lock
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
