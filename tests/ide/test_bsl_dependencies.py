"""Candidate selection is independent of the language server and the native reader."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from bsl_dependencies import CallIndex, Dependencies, PythonCalls, interface
from bsl_service import project_files
from metadata import Dump

SOURCE = "CommonModules/Проверки/Ext/Module.bsl"
OLD = "Процедура Найти(Код) Экспорт\nКонецПроцедуры"
NEW = OLD.replace("Найти", "Искать")
USE = "Проверки.Найти(1);"


class Callers(unittest.TestCase):
    def test_declarations(self):
        self.assertEqual(interface(OLD), interface("// Текст\n" + OLD.lower().replace(
            "(код)", "(\r\n  Код // описание\n)") + "\nПроцедура Другая()\nКонецПроцедуры"))
        for text in (NEW, OLD.replace(" Экспорт", ""), OLD.replace("Код", "Код, Имя"),
                     "&НаКлиенте\n" + OLD, OLD.replace("Код", "Знач Код")):
            self.assertNotEqual(interface(OLD), interface(text))
        self.assertEqual(set(interface('''// Процедура Ложная() Экспорт
Перем А Экспорт, Б;
&Before("Method")
Async Function Example(Value P = "a) //") Export
    X = "Method()";
EndFunction''')), {"а", "example"})

    def test_keys(self):
        for engine in {PythonCalls, CallIndex}:
            with self.subTest(engine=engine):
                calls = engine()
                calls.add("a", 'ПРОВЕРКИ // комментарий\n . Найти (1);')
                calls.add("b", 'Найти(1); Другой.Найти();')
                calls.add("c", '// Проверки.Найти()\nX = "Проверки.Найти()";\nX = "текст\n |Проверки.Найти()";')
                calls.add("d", 'Получить().Найти();')
                self.assertEqual(set(calls.find([("проверки", "найти")])), {"a"})
                self.assertEqual(set(calls.find([("проверки", "")])), {"a"})
                self.assertEqual(set(calls.find([("", "найти")])), {"b"})
                self.assertEqual(set(calls.find([(".", "найти")])), {"a", "b", "d"})
                calls.add("a", "Проверки.Искать();")
                self.assertFalse(calls.find([("проверки", "найти")]))

    def test_body_and_rebuild(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            file = root / SOURCE
            file.parent.mkdir(parents=True)
            file.write_text(OLD, "utf8")
            (root / "caller.bsl").write_text(USE, "utf8")
            index = Dependencies(Dump(root), lambda: [SOURCE, "caller.bsl"])
            index._build()
            file.write_text(OLD.replace("Конец", "А = 1;\nКонец"), "utf8")
            self.assertFalse(index.dependents(SOURCE))
            (root / "caller.bsl").write_text("// no call", "utf8")
            index._build(reset=True)
            file.write_text(NEW, "utf8")
            self.assertFalse(index.dependents(SOURCE))

    def test_manager_without_snapshot(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = "Catalogs/Товары/Ext/ManagerModule.bsl"
            (root / path).parent.mkdir(parents=True)
            (root / "caller.bsl").write_text("Справочники.Товары.Найти(1);", "utf8")
            index = Dependencies(Dump(root), lambda: ["caller.bsl"])
            index._build()
            (root / path).write_text(OLD, "utf8")
            self.assertEqual(index.dependents(path), ["caller.bsl"])
            self.assertFalse(index.dependents(path))

    def test_check_before_dependents_after_reset(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / SOURCE).parent.mkdir(parents=True)
            (root / SOURCE).write_text(OLD, "utf8")
            (root / "caller.bsl").write_text(USE, "utf8")
            index = Dependencies(Dump(root), lambda: [SOURCE, "caller.bsl"])
            index.remember(SOURCE, OLD)
            index._build(reset=True)
            (root / SOURCE).write_text(NEW, "utf8")
            index.remember(SOURCE, NEW)
            self.assertEqual(index.dependents(SOURCE), ["caller.bsl"])

    def test_search_failure_keeps_signature(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            file = root / SOURCE
            file.parent.mkdir(parents=True)
            file.write_text(NEW, "utf8")
            (root / "caller.bsl").write_text(USE, "utf8")
            index = Dependencies(Dump(root), lambda: ["caller.bsl"])
            index.remember(SOURCE, OLD)
            with patch.object(index, "files", side_effect=OSError), self.assertRaises(OSError):
                index.dependents(SOURCE)
            self.assertEqual(index.dependents(SOURCE), ["caller.bsl"])

    def test_discard_after_project_check(self):
        with TemporaryDirectory() as tmp, patch("bsl_dependencies.CallIndex", PythonCalls):
            for close in (True, False):
                index = Dependencies(Dump(Path(tmp).resolve()), lambda: [])
                index.draft(SOURCE, NEW, OLD)
                index.remember("caller.bsl", USE)
                with self.subTest(close=close):
                    self.assertEqual((index.close if close else index.draft)(SOURCE, OLD), ["caller.bsl"])

    def test_draft_disk_and_return(self):
        with TemporaryDirectory() as tmp, patch("bsl_dependencies.CallIndex", PythonCalls):
            # 与 Dump 一样使用规范路径，避免 Windows 临时目录的短名或大小写影响目录排除。
            root = Path(tmp).resolve()
            def put(path, text):
                file = root / path
                file.parent.mkdir(exist_ok=True, parents=True)
                file.write_text(text, "utf-8-sig")

            put(SOURCE, OLD)
            put("CommonModules/Проверки.xml", "<Global>false</Global>")
            put("old.bsl", USE)
            put("new.bsl", USE.replace("Найти", "Искать"))
            put("unrelated.bsl", "Другой.Найти(1);")
            put(".metadata/BetterTools/old.bsl", USE)
            put("other/old.bsl", USE)
            dump = Dump(root)
            index = Dependencies(dump, lambda: project_files(dump, skip={str(root / "other")}))
            self.assertFalse(index.draft(SOURCE, OLD))
            index.draft("unsaved.bsl", USE)
            index.draft("old.bsl", "// No call in this draft")
            self.assertFalse(index.draft(SOURCE, OLD + "\n// comment"))
            self.assertEqual(index.draft(SOURCE, NEW), ["unsaved.bsl"])
            self.assertEqual(index.close(SOURCE, OLD), ["unsaved.bsl"])
            self.assertEqual(index.draft(SOURCE, NEW, OLD), ["unsaved.bsl"])
            put(SOURCE, NEW)
            self.assertEqual(index.dependents(SOURCE), ["new.bsl"])
            self.assertFalse(index.dependents(SOURCE))
            index.close("old.bsl", USE)
            put("new.bsl", "Другой.Найти(2);")
            self.assertFalse(index.dependents("new.bsl"))
            put(SOURCE, OLD)
            self.assertEqual(index.dependents(SOURCE), ["old.bsl"])
            self.assertEqual(set(index.dependents("CommonModules/Проверки.xml")), {SOURCE, "old.bsl", "unsaved.bsl"})
