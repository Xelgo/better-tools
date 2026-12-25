"""Forecast of a data restructuring. Descriptions and snapshots are synthetic and 1C never starts."""

import json
import os
import shutil
import sqlite3
import threading
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import test_base_status as status
import app
import restructure
from check_forms import descriptor as metadata, expect, sync_playwright, write
from incremental import VersionIndex
from object_kinds import KINDS as TITLES, plural
from restructure import Forecast, StructureCache, changes, describe, described, outline
from restructure_rules import ELEMENTS, KINDS, NEUTRAL, NO, STRUCTURE, UNKNOWN, YES
from storage import root_key

CATALOG = "Catalogs/Товары.xml"
STRING = "<Type><v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>%s</v8:Length></v8:StringQualifiers></Type>"
ADOPTED = "<ObjectBelonging>Adopted</ObjectBelonging>"
# Ожидания записаны здесь, а не взяты из restructure_rules.py: ошибочно перенесённое правило обязано уронить тест.
PROPERTIES = (
    ("Catalog", "CodeLength", "9", "11", YES),
    ("Catalog", "CodeType", "String", "Number", YES),
    ("Catalog", "DescriptionLength", "25", "150", YES),
    ("Catalog", "Hierarchical", "false", "true", YES),
    ("Catalog", "Owners", "<xr:Item>Catalog.А</xr:Item>", "<xr:Item>Catalog.Б</xr:Item>", YES),
    ("Document", "NumberLength", "9", "11", YES),
    ("Document", "NumberType", "String", "Number", YES),
    ("Document", "NumberPeriodicity", "Year", "Month", YES),
    ("DocumentNumerator", "NumberLength", "9", "11", YES),
    ("Constant", "Type", "<v8:Type>xs:string</v8:Type>", "<v8:Type>xs:boolean</v8:Type>", YES),
    ("DefinedType", "Type", "<v8:Type>xs:string</v8:Type>", "<v8:Type>xs:boolean</v8:Type>", YES),
    ("InformationRegister", "InformationRegisterPeriodicity", "Nonperiodical", "Day", YES),
    ("InformationRegister", "WriteMode", "Independent", "RecorderSubordinate", YES),
    ("AccumulationRegister", "RegisterType", "Balance", "Turnovers", YES),
    ("AccountingRegister", "Correspondence", "false", "true", YES),
    ("CommonAttribute", "Content", "<xr:Metadata>Catalog.А</xr:Metadata>", "<xr:Metadata>Catalog.Б</xr:Metadata>", YES),
    ("CommonAttribute", "DataSeparation", "DontUse", "Separate", YES),
    ("Catalog", "Synonym", "1", "2", None),
    ("Catalog", "Comment", "1", "2", None),
    ("Catalog", "FullTextSearch", "Use", "DontUse", None),
    ("Catalog", "DefaultObjectForm", "", "Catalog.А.Form.Ф", None),
    ("Document", "RealTimePosting", "Allow", "Deny", None),
    ("Configuration", "Version", "1", "2", None),
    ("Configuration", "CompatibilityMode", "Version8_3_24", "Version8_3_27", UNKNOWN),
    ("Catalog", "DataHistory", "Use", "DontUse", UNKNOWN),
    ("ScheduledJob", "Use", "false", "true", UNKNOWN),
)
MEMBER_PROPERTIES = (
    ("Attribute", "Type", "<v8:Type>xs:string</v8:Type>", "<v8:Type>xs:boolean</v8:Type>", YES),
    ("Attribute", "Indexing", "DontIndex", "Index", YES),
    ("Attribute", "Use", "ForItem", "ForFolder", YES),
    ("Attribute", "Synonym", "1", "2", None),
    ("Attribute", "Comment", "1", "2", None),
    ("Attribute", "ToolTip", "1", "2", None),
    ("Attribute", "FillChecking", "DontCheck", "ShowError", None),
    ("TabularSection", "LineNumberLength", "5", "9", YES),
)
MEMBERS = {"Attribute": YES, "TabularSection": YES, "Dimension": YES, "Resource": YES, "EnumValue": YES,
           "Form": None, "Command": None, "Template": None}
OBJECTS = {"Catalog": YES, "Document": YES, "Constant": YES, "InformationRegister": YES, "AccumulationRegister": YES,
           "CommonAttribute": YES, "CommonModule": None, "Report": None, "Role": None, "Subsystem": None,
           "DefinedType": None, "ScheduledJob": UNKNOWN}


def files(kind, name, text, **parts):
    folder = f"{plural(kind)}/{name}"
    return {folder + ".xml": text.replace("Старый", name), **{f"{folder}/{path}": value for path, value in parts.items()}}


def typed(*names):
    return "<Type>" + "".join(f"<v8:Type>cfg:{name}</v8:Type>" for name in names) + "</Type>"


def member(kind, name, properties="", children="", internal="", uid=None):
    return (f'<{kind} uuid="{uid or uuid4()}">{internal}<Properties><Name>{name}</Name><Synonym/>{properties}</Properties>'
            f'<ChildObjects>{children}</ChildObjects></{kind}>')


def judge(kind, old, new):
    return list(changes(kind, describe(old.encode()), describe(new.encode())))


class RulesTest(unittest.TestCase):
    def verdict(self, kind, old, new):
        text = metadata(kind, "Объект", old[0], old[1])
        return judge(kind, text, text.replace(old[0] or "\0", new[0]).replace(old[1] or "\0", new[1]))

    def test_known_rules(self):
        def verdicts(kind, *texts):
            return [row[0] for row in judge(kind, *texts)]

        for kind, name, old, new, expected in PROPERTIES:
            with self.subTest(kind, property=name):
                text = metadata(kind, "А", properties=f"<{name}>{old}</{name}>")
                changed = text.replace(f"<{name}>{old}<", f"<{name}>{new}<")
                self.assertNotEqual(text, changed)
                self.assertEqual(verdicts(kind, text, changed), [expected] if expected else [])
        for tag, name, old, new, expected in MEMBER_PROPERTIES:
            with self.subTest(tag, property=name):
                text = metadata("Catalog", "А", member(tag, "Б", f"<{name}>{old}</{name}>"))
                changed = text.replace(f"<{name}>{old}<", f"<{name}>{new}<")
                self.assertNotEqual(text, changed)
                self.assertEqual(verdicts("Catalog", text, changed), [expected] if expected else [])
        # Длина строки и числа лежит внутри типа.
        for old, new in ((STRING % 10, STRING % 20),
                         *[("<Type><v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers><v8:Digits>10</v8:Digits>"
                            f"<v8:FractionDigits>{digits}</v8:FractionDigits></v8:NumberQualifiers></Type>"
                            for digits in (0, 2))]):
            text = metadata("Catalog", "А", member("Attribute", "Б", old))
            self.assertEqual(judge("Catalog", text, text.replace(old, new)), [(YES, "изменён тип реквизита Б")])
        for tag, expected in MEMBERS.items():
            with self.subTest(tag):
                full = metadata("Catalog", "А", member(tag, "Б"))
                empty = full[:full.index("<ChildObjects>")] + "<ChildObjects></ChildObjects></Catalog></MetaDataObject>"
                for pair in ((empty, full), (full, empty)):
                    self.assertEqual(verdicts("Catalog", *pair), [expected] if expected else [])

    def test_every_property_rule(self):
        for names, expected in ((STRUCTURE, YES), (NEUTRAL, None), ({"DefaultListForm", "ListPresentation"}, None),
                                ({"DataHistory", "Posting", "Невиданное"}, UNKNOWN)):
            for name in names:
                with self.subTest(name):
                    rows = self.verdict("Catalog", ("", f"<{name}>1</{name}>"), ("", f"<{name}>2</{name}>"))
                    self.assertEqual([row[0] for row in rows], [expected] if expected else [])
        # Одноимённые свойства объектов без таблиц замка не дают.
        for kind, name in (("ScheduledJob", "Use"), ("FunctionalOption", "Content"), ("FilterCriterion", "Type")):
            rows = self.verdict(kind, ("", f"<{name}>1</{name}>"), ("", f"<{name}>2</{name}>"))
            self.assertEqual([row[0] for row in rows], [UNKNOWN])

    def test_every_element_rule(self):
        for tag, (verdict, *_) in [*ELEMENTS.items(), ("Невиданное", (UNKNOWN,))]:
            with self.subTest(tag):
                item = member(tag, "Часть")
                empty, full = (metadata("Catalog", "А").replace("<ChildObjects>", "<ChildObjects>" + value)
                               for value in ("", item))
                for pair in ((empty, full), (full, empty)):
                    self.assertEqual([row[0] for row in judge("Catalog", *pair)], [] if verdict == NO else [verdict])

    def test_wording(self):
        inner = member("Attribute", "Цена", STRING % 10)
        table = member("TabularSection", "Состав", children=inner)
        plain = member("Attribute", "Артикул", STRING % 10 + "<Indexing>DontIndex</Indexing>")
        for old, new, expected in (
            (plain, plain.replace(">10<", ">20<"), (YES, "изменён тип реквизита Артикул")),
            (plain, plain.replace("DontIndex", "Index"), (YES, "изменено индексирование реквизита Артикул")),
            (plain, plain.replace("Артикул", "Код"), (UNKNOWN, "изменено имя реквизита Код")),
            (table, table.replace(inner, ""), (YES, "удалён реквизит Цена табличной части Состав")),
            (table, table.replace(">10<", ">20<"), (YES, "изменён тип реквизита Цена табличной части Состав")),
            ("<Form>Ф</Form>", table, (YES, "добавлена табличная часть Состав")),
            (table + plain, plain, (YES, "удалена табличная часть Состав")),
            ("<Form>Ф</Form>", member("Dimension", "Склад"), (YES, "добавлено измерение Склад")),
        ):
            with self.subTest(expected[1]):
                self.assertEqual(self.verdict("Catalog", (old, ""), (new, "")), [expected])
        first, second = member("Dimension", "Первое"), member("Dimension", "Второе")
        self.assertEqual(self.verdict("InformationRegister", (first + second, ""), (second + first, "")),
                         [(YES, "изменён порядок измерений")])
        self.assertEqual(self.verdict("Catalog", (plain + table, ""), (table + plain, "")), [])

    def test_harmless_rewriting(self):
        text = metadata("Catalog", "А", member("Attribute", "Б", "<Type><v8:Type>cfg:CatalogRef.В</v8:Type>"
                                               "<v8:Type>xs:string</v8:Type></Type>"))
        other = (text.replace("<v8:Type>cfg:CatalogRef.В</v8:Type><v8:Type>xs:string</v8:Type>",
                              '<v8:Type>xs:string</v8:Type><v8:Type xmlns:d5p1="x">d5p1:CatalogRef.В</v8:Type>'))
        self.assertNotEqual(text, other)
        self.assertEqual(judge("Catalog", text, other), [])

    def test_property_of_another_format(self):
        def pair(kind, element, name, value):
            text = metadata(kind, "А", "<!---->" if element else "")
            if element:
                text = text.replace("<!---->", member(element, "Б", "<!---->"))
            else:
                text = text.replace("<Comment/>", "<!---->")
            return text, text.replace("<!---->", f"<{name}>{value}</{name}>").replace('version="2.20"', 'version="2.21"')

        # Другая версия формата добавила свойство: при значении по умолчанию изменения объекта в этом нет.
        for kind, element, name, value, expected in (
            ("Catalog", "TabularSection", "LineNumberLength", "5", []),
            ("Catalog", "TabularSection", "LineNumberLength", "9", [UNKNOWN]),
            ("Catalog", "", "CodeLength", "9", []),
            ("Catalog", "", "CodeLength", "11", [UNKNOWN]),
            ("InformationRegister", "Dimension", "TypeReductionMode", "TransformValues", []),
            ("InformationRegister", "Dimension", "TypeReductionMode", "Deny", [UNKNOWN]),
            ("Catalog", "", "Невиданное", "", [UNKNOWN]),
            ("Catalog", "Attribute", "ToolTip", "1", []),
        ):
            with self.subTest(kind, property=name, value=value):
                old, new = pair(kind, element, name, value)
                self.assertEqual([row[0] for row in judge(kind, old, new)], expected)
                self.assertEqual([row[0] for row in judge(kind, new, old)], expected)
        # В той же версии формата появление свойства - настоящее изменение.
        old, new = pair("Catalog", "", "CodeLength", "9")
        self.assertEqual(judge("Catalog", old, new.replace("2.21", "2.20"))[0][0], YES)

    def test_index_outline(self):
        attribute = str(uuid4())
        old = outline("U", {attribute: "Catalog.А.Attribute.Б", str(uuid4()): "Catalog.А.TabularSection.В",
                            str(uuid4()): "Catalog.А.TabularSection.В.Attribute.Г", str(uuid4()): "Catalog.А.Command.Д",
                            str(uuid4()): "Непонятное"})
        new = describe(metadata("Catalog", "А", member("Attribute", "Е", STRING % 1, uid=attribute)
                                + member("Attribute", "Ж")).encode())
        self.assertEqual(list(changes("Catalog", old, new)), [
            (UNKNOWN, "изменено имя реквизита Е"), (YES, "добавлен реквизит Ж"), (YES, "удалена табличная часть В")])
        self.assertEqual(list(changes("Catalog", old, new, True))[-1], (UNKNOWN, "удалена табличная часть В"))

    def test_unsafe_descriptions(self):
        for raw in (b"", b"<a/>", b"<MetaDataObject/>", b'<?xml version="1.0" encoding="nope"?><a/>',
                    metadata("Catalog", "А", properties="<Type>" + "<a>" * 200 + "</a>" * 200 + "</Type>").encode()):
            with self.subTest(raw), self.assertRaises((ValueError, LookupError, SyntaxError)):
                describe(raw)


class ForecastTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.folder / "Проект"
        self.cache = StructureCache(self.folder / "cache")
        self.addCleanup(lambda: self.cache.close())

    def forecast(self, old, new, *, learned=True, extension=False, stopped=lambda: False):
        """Compare two sets of files. Learned means that the IDE has seen the old descriptions."""
        def store(path, text):
            write(self.root, path, text)
            return sha256((self.root / path).read_bytes()).hexdigest()

        saved, current = ({path: store(path, text) for path, text in side.items()} for side in (old, new))
        for path, text in old.items():
            if learned and described(path):
                self.cache.put(saved[path], describe(text.encode()))
        paths = {path for path in saved.keys() | current.keys() if saved.get(path) != current.get(path)}
        objects = {}
        for path in sorted(paths):
            objects.setdefault(status.descriptor(path), []).append(path)
        snapshot = SimpleNamespace(files=saved, outlines={}, recall=lambda paths: None)
        forecast = Forecast(self.cache, snapshot, current, self.root, extension, stopped)
        result = forecast.result(objects)
        return forecast, *([f"{row['object']}: {row['text']}" for row in result[key]] for key in ("reasons", "unjudged"))

    def test_every_kind_rule(self):
        for kind in TITLES:
            path, text = f"{plural(kind)}/А.xml", metadata(kind, "А")
            expected = KINDS.get(kind, UNKNOWN)
            for sides, action in ((({}, {path: text}), "новый объект"), (({path: text}, {}), "объект удалён")):
                with self.subTest(kind, action=action):
                    rows = [f"{TITLES[kind]} А: {action}"]
                    _, reasons, unjudged = self.forecast(*sides)
                    self.assertEqual((reasons, unjudged), (rows if expected == YES else [], rows if expected == UNKNOWN else []))
            with self.subTest(kind, action="comment"):
                edited = {path: text.replace("<Comment/>", "<Comment>1</Comment>")}
                self.assertEqual(self.forecast({path: text}, edited)[1:], ([], []))

    def test_known_objects(self):
        for kind, expected in OBJECTS.items():
            files = {f"{plural(kind)}/А.xml": metadata(kind, "А")}
            for sides in (({}, files), (files, {})):
                with self.subTest(kind, added=not sides[0]):
                    _, reasons, unjudged = self.forecast(*sides)
                    self.assertEqual((len(reasons), len(unjudged)), (expected == YES, expected == UNKNOWN))

    def test_replaced_object(self):
        replaced = "Справочник Товары: объект заменён другим с тем же именем"
        text = metadata("Catalog", "Товары", member("Attribute", "Б", STRING % 1))
        for extension in (False, True):
            self.assertEqual(self.forecast({CATALOG: text}, {CATALOG: metadata("Catalog", "Товары")}, extension=extension)[1:],
                             ([replaced], []))
        path = "DefinedTypes/А.xml"
        self.assertEqual(self.forecast({path: metadata("DefinedType", "А")}, {path: metadata("DefinedType", "А")})[1:],
                         ([], ["Определяемый тип А: объект заменён другим с тем же именем"]))
        # Повторное заимствование меняет UUID, а таблица остаётся у расширяемой конфигурации.
        borrowed = [metadata("Catalog", "Товары", properties=ADOPTED) for _ in range(2)]
        self.assertEqual(self.forecast({CATALOG: borrowed[0]}, {CATALOG: borrowed[1]}, extension=True)[1:], ([], []))
        self.assertEqual(self.forecast({CATALOG: text}, {CATALOG: borrowed[0]}, extension=True)[1:], ([replaced], []))
        # Без UUID с любой стороны утверждать замену нельзя.
        uid = describe(text.encode())["uuid"]
        nameless = text.replace(f' uuid="{uid}"', "")
        for sides in ((nameless, text), (text, nameless)):
            self.assertEqual(self.forecast(*({CATALOG: side} for side in sides))[1:],
                             ([], ["Справочник Товары: не удалось сравнить UUID объекта"]))

    def test_every_file_rule(self):
        for path, reason, unjudged in (
            ("Catalogs/А/Ext/ObjectModule.bsl", "", ""),
            ("Catalogs/А/Forms/Ф.xml", "", ""),
            ("Catalogs/А/Forms/Ф/Ext/Form.xml", "", ""),
            ("Catalogs/А/Templates/М/Ext/Template.xml", "", ""),
            ("Catalogs/А/Ext/Help/ru.html", "", ""),
            ("Reports/А/Ext/Невиданное.xml", "", ""),
            ("Roles/А/Ext/Rights.xml", "", ""),
            ("Subsystems/А/Subsystems/Б.xml", "", ""),
            ("Ext/ClientApplicationInterface.xml", "", ""),
            ("ExchangePlans/А/Ext/Content.xml", "План обмена А: изменён состав плана обмена", ""),
            ("AccumulationRegisters/А/Ext/Aggregates.xml", "Регистр накопления А: изменены агрегаты", ""),
            ("Catalogs/А/Ext/Predefined.xml", "", "Справочник А: изменены предопределённые данные"),
            ("BusinessProcesses/А/Ext/Flowchart.xml", "", "Бизнес-процесс А: изменена карта маршрута"),
            ("ScheduledJobs/А/Ext/Schedule.xml", "", "Регламентное задание А: изменено расписание"),
            ("Ext/ParentConfigurations.bin", "", "Свойства конфигурации: изменены настройки поддержки"),
            ("Catalogs/А/Ext/Невиданное.xml", "", "Справочник А: изменён файл Невиданное.xml"),
            ("Невиданное/А.xml", "", "Невиданное/А.xml: изменён файл А.xml"),
        ):
            with self.subTest(path):
                owner = {status.descriptor(path): "<a/>"} if "/А/" in path else {}
                _, *rows = self.forecast({**owner, path: "1"}, {**owner, path: "2"}, learned=False)
                if path.startswith("Невиданное"):
                    self.assertEqual((rows[0], len(rows[1])), ([], 1))
                    continue
                self.assertEqual(rows, [[reason] if reason else [], [unjudged] if unjudged else []])

    def test_recalculation(self):
        path = "CalculationRegisters/А/Recalculations/Б.xml"
        text = metadata("Recalculation", "Б")
        title = "Перерасчёт Б регистра расчёта А: "
        owner = {"CalculationRegisters/А.xml": metadata("CalculationRegister", "А")}
        self.assertEqual(self.forecast(owner, {**owner, path: text})[1], [title + "новый объект"])
        changed = text.replace("<ChildObjects>", "<ChildObjects>" + member("Dimension", "В"))
        self.assertEqual(self.forecast({**owner, path: text}, {**owner, path: changed})[1], [title + "добавлено измерение В"])
        self.assertEqual(self.forecast({}, {**owner, path: text})[1], ["Регистр расчёта А: новый объект"])

    def test_rename(self):
        text = metadata("Catalog", "Старый", member("Attribute", "Б", STRING % 1))
        module = {"Catalogs/Старый/Ext/Predefined.xml": "1"}
        for new, expected in ((text, []), (text.replace(">1<", ">2<"), ["Справочник Новый: изменён тип реквизита Б"])):
            forecast, reasons, unjudged = self.forecast({"Catalogs/Старый.xml": text, **module}, {
                "Catalogs/Новый.xml": new.replace("Старый", "Новый"), "Catalogs/Новый/Ext/Predefined.xml": "1"})
            self.assertEqual((reasons, unjudged), (expected, ["Справочник Новый: изменено имя"]))

    def test_references_to_a_renamed_object(self):
        # Имена выбраны так, чтобы после переименования порядок ссылок стал другим.
        old, new = "Аист", "Ястреб"
        catalog = metadata("Catalog", old)
        others = [f"Catalog.Общий{i:02}" for i in range(9)]
        items = "".join(f"<xr:Item>{name}</xr:Item>" for name in (f"Catalog.{old}", *others))
        content = "".join(f"<xr:Item><xr:Metadata>{name}</xr:Metadata><xr:Use>{use}</xr:Use></xr:Item>"
                          for name, use in ((f"Catalog.{old}", "Use"), ("Catalog.Общий", "DontUse")))
        users = {
            "Documents/Д.xml": metadata("Document", "Д", member(
                "Attribute", "Р", typed(f"CatalogRef.{old}", *(name.replace(".", "Ref.") for name in others)))),
            "Catalogs/П.xml": metadata("Catalog", "П", properties=f"<Owners>{items}</Owners>"),
            "CommonAttributes/О.xml": metadata("CommonAttribute", "О", properties=f"<Content>{content}</Content>"),
            "DocumentJournals/Ж.xml": metadata("DocumentJournal", "Ж", member(
                "Column", "Г", f"<References><xr:Item>Catalog.{old}.Attribute.Р</xr:Item></References>")),
        }
        before = {f"Catalogs/{old}.xml": catalog, **users}

        def rename(text):
            head, item, rest = text.replace(old, new).partition(f"<v8:Type>cfg:CatalogRef.{new}</v8:Type>")
            return head + rest.replace("</Type>", item + "</Type>", 1) if item else head

        after = {f"Catalogs/{new}.xml": catalog.replace(old, new), **{path: rename(text) for path, text in users.items()}}
        self.assertTrue(all(before[path] != after[path] for path in users))
        renamed = [f"Справочник {new}: изменено имя"]
        self.assertEqual(self.forecast(before, after)[1:], ([], renamed))
        # Настоящие изменения вместе с переименованием видны.
        for path, change, reason in (
            ("Documents/Д.xml", (f"CatalogRef.{new}", f"DocumentRef.{new}"), "Документ Д: изменён тип реквизита Р"),
            ("Documents/Д.xml", ("CatalogRef.Общий00", "CatalogRef.Другой"), "Документ Д: изменён тип реквизита Р"),
            ("CommonAttributes/О.xml", ("DontUse", "Use"), "Общий реквизит О: изменено свойство"),
        ):
            with self.subTest(change=change):
                self.assertIn(change[0], after[path])
                _, reasons, unjudged = self.forecast(before, {**after, path: after[path].replace(*change)})
                self.assertEqual((len(reasons), unjudged), (1, renamed))
                self.assertTrue(reasons[0].startswith(reason))
        # Одноимённый объект другого вида не переименован.
        path = "Constants/К.xml"
        constant = metadata("Constant", "К", properties=typed(f"DocumentRef.{old}"))
        self.assertEqual(self.forecast({**before, path: constant}, {**after, path: constant.replace(old, new)})[1],
                         ["Константа К: изменён тип"])

    def test_references_by_other_prefixes(self):
        for kind, prefix in (("ChartOfCharacteristicTypes", "Characteristic"), ("DefinedType", "DefinedType"),
                             ("BusinessProcess", "BusinessProcessRoutePointRef"), ("Enum", "EnumRef")):
            with self.subTest(kind):
                text, user = metadata(kind, "Старый"), metadata("Constant", "К", properties=typed(prefix + ".Старый"))
                _, reasons, _ = self.forecast(
                    {f"{plural(kind)}/Старый.xml": text, "Constants/К.xml": user},
                    {f"{plural(kind)}/Новый.xml": text.replace("Старый", "Новый"),
                     "Constants/К.xml": user.replace("Старый", "Новый")})
                self.assertEqual(reasons, [])

    def test_exchange_plan_content_after_a_rename(self):
        catalog, path = metadata("Catalog", "Старый"), "ExchangePlans/П/Ext/Content.xml"
        plan = {"ExchangePlans/П.xml": metadata("ExchangePlan", "П")}

        def content(name):
            return f"<ExchangePlanContent><Item><Metadata>Catalog.{name}</Metadata></Item></ExchangePlanContent>"

        before = {"Catalogs/Старый.xml": catalog, **plan, path: content("Старый")}
        after = {"Catalogs/Новый.xml": catalog.replace("Старый", "Новый"), **plan}
        text = "План обмена П: изменён состав плана обмена"
        renamed = "Справочник Новый: изменено имя"
        self.assertEqual(self.forecast(before, {**after, path: content("Новый")})[1:],
                         ([], [renamed, text + ", возможно, только из-за переименования"]))
        self.assertEqual(self.forecast(before, {**after, path: content("Другой")})[1:], ([text], [renamed]))

    def test_other_files_of_a_renamed_object(self):
        for kind, title, path, reason in (
            ("ExchangePlan", "План обмена", "Ext/Content.xml", "изменён состав плана обмена"),
            ("AccumulationRegister", "Регистр накопления", "Ext/Aggregates.xml", "изменены агрегаты"),
        ):
            text, rename = metadata(kind, "Старый"), f"{title} Новый: изменено имя"
            for old, new, expected in (("1", "1", []), ("1", "2", [f"{title} Новый: {reason}"]),
                                       (None, "1", [f"{title} Новый: {reason}"]), ("1", None, [f"{title} Новый: {reason}"])):
                with self.subTest(kind, old=old, new=new):
                    sides = (files(kind, name, text, **({path: value} if value else {}))
                             for name, value in (("Старый", old), ("Новый", new)))
                    self.assertEqual(self.forecast(*sides)[1:], (expected, [rename]))
        text, path = metadata("Catalog", "Старый"), "Ext/Predefined.xml"
        self.assertEqual(self.forecast(files("Catalog", "Старый", text, **{path: "1"}),
                                       files("Catalog", "Новый", text, **{path: "2"}))[1:],
                         ([], ["Справочник Новый: изменено имя", "Справочник Новый: изменены предопределённые данные"]))

    def test_recalculations_of_a_renamed_register(self):
        text, part, path = metadata("CalculationRegister", "Старый"), metadata("Recalculation", "Б"), "Recalculations/Б.xml"
        wider = part.replace("<ChildObjects>", "<ChildObjects>" + member("Dimension", "В"))
        title = "Перерасчёт Б регистра расчёта Новый: "
        for old, new, expected in ((part, part, []), (part, wider, [title + "добавлено измерение В"]),
                                   (part, None, [title + "объект удалён"]), (None, part, [title + "новый объект"])):
            with self.subTest(recalculation=expected):
                sides = (files("CalculationRegister", name, text, **({path: value} if value else {}))
                         for name, value in (("Старый", old), ("Новый", new)))
                self.assertEqual(self.forecast(*sides)[1], expected)

    def test_extension(self):
        def borrowed(children="", properties=""):
            return metadata("Catalog", "Товары", children, ADOPTED + properties)

        own = member("Attribute", "Свой", STRING % 1)
        same = member("Attribute", "Чужой", ADOPTED + STRING % 1)
        extend = "<InternalInfo><PropertyState><Property>Type</Property><State>Extend</State></PropertyState></InternalInfo>"
        wider = member("Attribute", "Чужой", ADOPTED + STRING % 1, internal=extend)
        section = member("TabularSection", "Состав", ADOPTED, children=own)
        module = {"Catalogs/Товары/Ext/ObjectModule.bsl": "1"}
        for title, old, new, expected in (
            ("borrowed", {}, {CATALOG: borrowed(same), **module}, []),
            ("returned", {CATALOG: borrowed(same)}, {}, []),
            ("own object", {}, {CATALOG: metadata("Catalog", "Товары")}, ["новый объект"]),
            ("own object deleted", {CATALOG: metadata("Catalog", "Товары")}, {}, ["объект удалён"]),
            ("own attribute", {}, {CATALOG: borrowed(same + own)}, ["добавлен реквизит Свой"]),
            ("own attribute deleted", {CATALOG: borrowed(own)}, {}, ["удалён реквизит Свой"]),
            ("own attribute in a borrowed section", {}, {CATALOG: borrowed(section)},
             ["добавлен реквизит Свой табличной части Состав"]),
            ("wider type", {}, {CATALOG: borrowed(wider)}, ["изменён тип реквизита Чужой"]),
        ):
            with self.subTest(title):
                _, reasons, unjudged = self.forecast(old, new, extension=True)
                self.assertEqual((reasons, unjudged), ([f"Справочник Товары: {text}" for text in expected], []))
        # Тип заимствованного реквизита лишь повторяет расширяемую конфигурацию.
        text = borrowed(same)
        self.assertEqual(self.forecast({CATALOG: text}, {CATALOG: text.replace(">1<", ">2<")}, extension=True)[1:], ([], []))
        # Без прежнего описания неизвестно, был ли удалённый объект собственным.
        self.assertEqual(self.forecast({CATALOG: borrowed()}, {}, learned=False, extension=True)[1:],
                         ([], ["Справочник Товары: прежнее описание неизвестно"]))

    def test_limits(self):
        old = {f"Catalogs/А{i}.xml": metadata("Catalog", f"А{i}") for i in range(5)}
        new = {path: text.replace("<ChildObjects>", "<ChildObjects>" + member("Attribute", "Б"))
               for path, text in old.items()}
        with patch.object(restructure, "MAX_OBJECTS", 3), patch.object(restructure, "MAX_REASONS", 2):
            forecast, reasons, unjudged = self.forecast(old, new)
            repeated = self.forecast(old, new)[0]
        # Прочитанное в прошлый раз берётся из кеша и в предел не входит.
        self.assertEqual((repeated.reasons_total, repeated.unjudged_total, repeated.read), (5, 0, 2))
        self.assertEqual((len(reasons), forecast.reasons_total, len(forecast.objects)), (2, 3, 3))
        self.assertEqual((forecast.unjudged_total, unjudged[0]),
                         (2, "Справочник А3: слишком много изменённых описаний"))
        # Предел размера действует до разбора.
        path = "Catalogs/Большой.xml"
        with patch.object(restructure, "MAX_SIZE", 100), patch.object(restructure, "describe") as parse:
            rows = self.forecast({path: "1"}, {path: metadata("Catalog", "Большой")}, learned=False)
            parse.assert_not_called()
        self.assertEqual(rows[1:], ([], ["Справочник Большой: файл описания больше 8 МБ"]))
        rows = self.forecast({path: "1"}, {path: "<"}, learned=False)
        self.assertEqual(rows[1:], ([], ["Справочник Большой: не удалось разобрать файл описания"]))

    def test_stop_while_reading(self):
        new = {f"Catalogs/А{i}.xml": metadata("Catalog", f"А{i}") for i in range(5)}
        old = {path: text.replace("<Comment/>", "<Comment>1</Comment>") for path, text in new.items()}
        forecast, *_ = self.forecast(old, new, stopped=lambda: len(self.cache.known) > 6)
        self.assertEqual(forecast.read, 2)

    def test_damaged_and_outdated_cache(self):
        digest, value = "ab" * 32, describe(metadata("Catalog", "А").encode())

        def reopen():
            self.cache.close()
            self.cache = StructureCache(self.folder / "cache")
            return self.cache.get(digest)

        def store():
            self.cache.put(digest, value)
            self.cache.commit()

        path = self.cache.path
        store()
        self.assertEqual(reopen(), value)
        for title, damage in (
            ("text", lambda: path.write_bytes(b"not a database" * 1000)),
            ("tail", lambda: path.write_bytes(path.read_bytes()[:5000])),
            ("version", lambda: self.query("PRAGMA user_version=1")),
        ):
            with self.subTest(title):
                store()
                self.cache.close()
                damage()
                self.assertIsNone(reopen())
                store()
                self.assertEqual(reopen(), value)
        # Повреждённая строка не мешает остальным.
        self.cache.close()
        self.query("UPDATE structure SET data=x'00'")
        self.assertIsNone(reopen())
        self.assertNotIn(digest, self.cache.known)
        # Занятый файл не считается повреждённым.
        store()
        self.cache.close()
        with closing(sqlite3.connect(path)) as db:
            db.execute("BEGIN EXCLUSIVE")
            self.assertIsNone(reopen())
        self.assertEqual(reopen(), value)

    def query(self, text):
        with closing(sqlite3.connect(self.cache.path)) as db, db:
            db.execute(text)

    def test_cache_is_bounded(self):
        for i in range(1100):
            self.cache.put(f"{i:064x}", {})
        needed = {f"{i:064x}" for i in range(10)}
        self.cache.prune(needed)
        self.assertEqual(self.cache.known, needed)
        self.assertEqual(self.cache.get(f"{5:064x}"), {})


@unittest.skipUnless(os.name == "nt" or shutil.which("node"), "No native watcher")
class BaseForecastTest(unittest.TestCase):
    for name in ("workspace", "change", "base", "bind", "until", "check", "open", "synchronize", "row", "wait", "icon",
                 "screenshot"):
        locals()[name] = getattr(status.BaseStatusTest, name)
    del name

    def setUp(self):
        status.BaseStatusTest.setUp(self)
        self.attribute = member("Attribute", "Артикул", STRING % 10)
        self.catalog = metadata("Catalog", "Товары", self.attribute)
        self.wider = self.catalog.replace(">10<", ">20<")
        write(self.root, CATALOG, self.catalog)

    def learned(self, ws, *paths):
        """The background pass has remembered the current descriptions of these files."""
        digests = [sha256((self.root / path).read_bytes()).hexdigest() for path in paths or (CATALOG,)]
        self.until(lambda: ws.base_status.structure and ws.base_status.structure.known.issuperset(digests))

    def reasons(self, row, key="reasons"):
        return [f"{item['object']}: {item['text']}" for group in row["groups"] for item in group.get(key, ())]

    def test_edit_undo_and_update(self):
        for area in (self.outside, None):
            with self.subTest(outside=bool(area)):
                write(self.root, CATALOG, self.catalog)
                ws = self.open(area)
                key = self.bind(ws, "Batch")
                self.synchronize(ws, key)
                self.check(ws, key)
                self.wait(ws, key, "none")
                self.learned(ws)
                write(self.root, CATALOG, self.wider)
                row = self.wait(ws, key, "restructure", counts=dict(added=0, changed=1, deleted=0, restructure=1))
                self.assertEqual(self.reasons(row), ["Справочник Товары: изменён тип реквизита Артикул"])
                write(self.root, CATALOG, self.catalog)
                self.wait(ws, key, "none")
                write(self.root, CATALOG, self.catalog.replace("<Synonym/>", "<Synonym>1</Synonym>"))
                self.assertEqual(self.reasons(self.wait(ws, key, "pending"), "unjudged"), [])
                write(self.root, CATALOG, self.wider)
                self.wait(ws, key, "restructure")
                # Обновление базы: новый снимок, прежние причины исчезают, следующая правка оценивается от него.
                self.synchronize(ws, key)
                self.check(ws, key)
                self.wait(ws, key, "none")
                write(self.root, CATALOG, self.wider.replace(self.attribute.replace(">10<", ">20<"), ""))
                self.assertEqual(self.reasons(self.wait(ws, key, "restructure")), ["Справочник Товары: удалён реквизит Артикул"])
                self.assertTrue((ws.runtime / "base-status/structure.sqlite3").is_file())
                self.assertFalse((self.root / ".build").exists())
                if area:
                    self.assertFalse((self.root / ".metadata").exists())
                ws.close()

    def before_first_pass(self, dump=False):
        """The file was changed after the update and before this version of the IDE first saw it."""
        ws = self.workspace()
        key = self.bind(ws, "Batch")
        update = self.synchronize(ws, key)
        if dump:
            uid = app.configuration_descriptor(self.root)[0].get("uuid")
            catalog = describe(self.catalog.encode())
            nested = "".join(f'<Metadata id="{i}" name="Catalog.Товары.Attribute.Артикул"/>' for i in catalog["elements"])
            text = (f'<ConfigDumpInfo><ConfigVersions><Metadata name="Configuration.К" id="{uid}" configVersion="1"/>'
                    f'<Metadata name="Catalog.Товары" id="{catalog["uuid"]}" configVersion="1">{nested}</Metadata>'
                    '</ConfigVersions></ConfigDumpInfo>')
            file = update.state_file("")
            file.write_text(json.dumps(dict(json.loads(file.read_text("utf8")), dump=text,
                                            version=VersionIndex(text).version)), "utf8")
        return ws, key

    def test_changed_before_the_first_pass(self):
        ws, key = self.before_first_pass()
        write(self.root, CATALOG, self.wider)
        write(self.root, "Catalogs/Новый.xml", metadata("Catalog", "Новый"))
        status.move(self.root / "Catalogs/Склады.xml", self.folder / "Склады.xml")
        ws.start_guard()
        row = self.wait(ws, key, "restructure")
        self.assertEqual(self.reasons(row), ["Справочник Новый: новый объект", "Справочник Склады: объект удалён"])
        self.assertEqual(self.reasons(row, "unjudged"), ["Справочник Товары: прежнее описание неизвестно"])
        self.assertTrue(row["groups"][0]["unlearned"])
        # Отмена правки возвращает прежнее описание, и та же правка уже оценивается.
        write(self.root, CATALOG, self.catalog)
        self.learned(ws)
        write(self.root, CATALOG, self.wider)
        self.until(lambda: "Справочник Товары: изменён тип реквизита Артикул" in self.reasons(self.row(ws, key)))
        self.assertFalse(self.row(ws, key)["groups"][0]["unlearned"])

    def test_index_knows_added_and_deleted_attributes(self):
        ws, key = self.before_first_pass(dump=True)
        write(self.root, CATALOG, self.catalog.replace("<Attribute", member("Attribute", "Вес") + "<Attribute", 1))
        ws.start_guard()
        row = self.wait(ws, key, "restructure")
        self.assertEqual(self.reasons(row), ["Справочник Товары: добавлен реквизит Вес"])
        self.assertEqual(self.reasons(row, "unjudged"), [])
        write(self.root, CATALOG, self.wider)
        row = self.wait(ws, key, "pending")
        self.assertEqual(self.reasons(row, "unjudged"), ["Справочник Товары: прежнее описание неизвестно"])

    def test_two_bases_and_an_extension(self):
        ws = self.open(self.outside)
        root = self.folder / "Расширение"
        write(root, "Configuration.xml", metadata("Configuration", "Дополнение", properties=status.EXTENSION))
        write(root, CATALOG, metadata("Catalog", "Товары", properties=ADOPTED))
        owner = ws.state["projects"][0]["id"]
        self.change(ws, op="project", kind="extension", path=str(root), owner=owner)
        first, second = self.bind(ws, "First"), self.bind(ws, "Second")
        self.change(ws, op="updates", id=second, updates=[owner])
        for key in (first, second):
            self.synchronize(ws, key)
        self.check(ws, first)
        self.wait(ws, first, "none")
        self.wait(ws, second, "none")
        self.learned(ws)
        write(self.root, CATALOG, self.wider)
        self.wait(ws, first, "restructure")
        self.wait(ws, second, "restructure")
        self.synchronize(ws, second)
        self.check(ws, second)
        self.wait(ws, second, "none")
        self.wait(ws, first, "restructure")
        self.synchronize(ws, first)
        self.check(ws, first)
        self.wait(ws, first, "none")
        write(root, "CommonModules/Общий/Ext/Module.bsl", "// 1")
        self.assertEqual(self.reasons(self.wait(ws, first, "pending"), "unjudged"), [])
        write(root, CATALOG, metadata("Catalog", "Товары", member("Attribute", "Свой"), ADOPTED))
        row = self.wait(ws, first, "restructure")
        self.assertEqual([g["counts"]["restructure"] for g in row["groups"]], [0, 1])
        self.assertEqual(self.reasons(row), ["Справочник Товары: добавлен реквизит Свой"])
        self.assertEqual(self.row(ws, second)["state"], "none")

    def test_close_while_learning(self):
        reading, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        count = []
        parse = restructure.describe

        def slow(raw):
            count.append(1)
            reading.set()
            release.wait(8)
            return parse(raw)

        ws = self.workspace()
        self.bind(ws, "Batch")
        with patch.object(restructure, "describe", slow):
            ws.start_guard()
            self.assertTrue(reading.wait(8))
            ws.base_status.stopped = True
            release.set()
            ws.base_status.worker.join(8)
        self.assertFalse(ws.base_status.worker.is_alive())
        self.assertEqual(len(count), 1)

    def test_window(self):
        ws = self.open(self.outside)
        keys = {name: self.bind(ws, name, **values) for name, values in (("Batch", {}), ("Agent", dict(keepConnection=True)))}
        for key in keys.values():
            self.synchronize(ws, key)
        self.check(ws, keys["Batch"])
        self.wait(ws, keys["Batch"], "none")
        self.learned(ws)
        write(self.root, CATALOG, self.wider)
        write(self.root, "Catalogs/Товары/Ext/Predefined.xml", "<a/>")
        for i in range(60):
            write(self.root, f"Constants/К{i:02}.xml", metadata("Constant", f"К{i:02}"))
        self.wait(ws, keys["Batch"], "restructure", counts=dict(added=60, changed=1, deleted=0, restructure=61))
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.outside), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(20000)
                page.goto(f"http://127.0.0.1:{server.server_port}")
                self.window(page)
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def window(self, page):
        unjudged = ". Реструктуризацию оценить не удалось: 1"
        locked = self.icon(page, "Batch", "Ожидают изменения: 61. Ожидается реструктуризация базы" + unjudged)
        expect(locked.locator(".wsLock svg")).to_be_visible()
        # Список перерисовывается в фоне, у заменённого значка стиля уже нет. Проверка с ожиданием находит новый.
        expect(locked.locator(".wsLock svg")).to_have_css("color", "rgb(220, 80, 80)")
        self.screenshot(page, "lock")
        locked.focus()
        page.keyboard.press("Enter")
        dialog = page.locator("#wsDialog")
        kinds = dialog.locator(".wsChanges > details")
        expect(kinds).to_have_count(2)
        dialog.get_by_text("Справочники", exact=True).click()
        dialog.get_by_text("Товары", exact=True).click()
        rows = dialog.locator(".wsRows .wsRows li")
        expect(rows).to_have_count(2)
        expect(rows.first.locator(".wsForecast")).to_have_attribute("title",
            "Ожидается реструктуризация: изменён тип реквизита Артикул")
        expect(rows.last.locator(".wsForecast")).to_have_attribute("title",
            "Оценить не удалось: изменены предопределённые данные")
        expect(dialog).not_to_contain_text("монопольного доступа")
        for i in range(60):
            status.move(self.root / f"Constants/К{i:02}.xml", self.folder / f"К{i:02}.xml")
        expect(kinds).to_have_count(1)
        self.screenshot(page, "reasons")
        # Без причин замок исчезает, синий значок остаётся, а подсказка говорит о неоценённом изменении.
        write(self.root, CATALOG, self.catalog)
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text("Предопределённые данные")
        page.keyboard.press("Escape")
        button = self.icon(page, "Batch", "Ожидают изменения: 1" + unjudged)
        expect(button).to_be_focused()
        expect(button.locator(".wsLock")).to_have_count(0)
        self.screenshot(page, "unjudged")
        write(self.root, CATALOG, self.wider)
        self.icon(page, "Agent", "Ожидают изменения: 1. Ожидается реструктуризация базы" + unjudged).click()
        self.assertIn("монопольного доступа", dialog.locator(".wsSummary").get_attribute("title"))


if __name__ == "__main__":
    unittest.main()
