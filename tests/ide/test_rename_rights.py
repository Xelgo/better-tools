"""Access restrictions are advice only, even when a whole condition looks like an XML reference."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import attribute_rename
from check_extension_borrow import describe, descriptor
from check_forms import expect, reader, sync_playwright, write
from check_bsl_extension import update_project
from clean_dump import field
from language import using
from metadata import Dump
from projects import Workspace
from storage import workspace_scope
import usages

ROLE = "Roles/Чтение/Ext/Rights.xml"
CARD = "Catalogs/Товары.xml"
RULE = 'Товары ГДЕ тОВАРЫ.Артикул = "А-1"'


def rights(query, extra=""):
    return (f"<Rights>\n<object><name>Catalog.Товары</name>\n<right><name>Read</name><restrictionByCondition>\n"
            f"<condition>{query}</condition>\n</restrictionByCondition></right></object>\n{extra}</Rights>")


class RenameRights(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(folder / "profile"), ONEC_NO_LSP="1"))
        self.root = folder / "Демо"
        describe(self.root, "Configuration.xml", descriptor("Configuration", "Демо", children=
                 "<Catalog>Товары</Catalog><Role>Чтение</Role>"))
        describe(self.root, "Roles/Чтение.xml", descriptor("Role", "Чтение"))
        fields = field("Артикул") + field("Упаковки", "TabularSection", field("Вес"))
        describe(self.root, CARD, descriptor("Catalog", "Товары", children=fields))
        write(self.root, ROLE, rights(RULE))

    def workspace(self):
        ws = Workspace(Dump(self.root))
        self.addCleanup(ws.close)
        self.enterContext(workspace_scope(ws))
        return ws

    def review(self, ws, suffix=""):
        return attribute_rename.run(ws, dict(path=CARD, fqn="Catalog.Товары" + suffix,
                                             wizard=True, objectRename=not suffix))

    def check_conditions(self, cases, suffix=".Attribute.Артикул", owner="Catalog.Товары"):
        ws = self.workspace()
        for query, count in cases:
            with self.subTest(query=query):
                encoded = escape(query, {'"': "&quot;"})
                write(self.root, ROLE, rights(encoded).replace("<name>Catalog.Товары</name>", f"<name>{owner}</name>"))
                rows = [r for r in self.review(ws, suffix)["attention"] if r["path"] == ROLE]
                self.assertEqual(len(rows), count, rows)

    def test_outer_field_after_subquery(self):
        self.check_conditions([
            ("Т ГДЕ Ссылка В (ВЫБРАТЬ Н.Объект ИЗ РегистрСведений.Настройки КАК Н ГДЕ Н.Польз = &Польз) И Артикул = 1", 1),
            ('Т ГДЕ Ссылка В (ВЫБРАТЬ Н.Объект ИЗ РегистрСведений.Настройки КАК Н ГДЕ Вид = "x") И Артикул = 1', 1),
            ("Т ГДЕ Ссылка В (ВЫБРАТЬ Н.Объект ИЗ РегистрСведений.Настройки КАК Н ГДЕ К <> 1) И Артикул = 1", 1),
            ('#Ш("ИЗ Справочник.Другие КАК Д", "Артикул")', 1),
            ("Т ГДЕ Ссылка В (ВЫБРАТЬ Т.Объект ИЗ РегистрСведений.Настройки КАК Т ГДЕ Т.Польз = &Польз) И Т.Артикул = 1", 1),
        ])

    def test_ambiguous_fields(self):
        self.check_conditions([
            ("ГДЕ Артикул В (ВЫБРАТЬ Н.Код ИЗ РегистрСведений.Настройки КАК Н)", 1),
            ("ИЗ Справочник.Другие КАК Д, Справочник.Товары КАК Т ГДЕ Артикул=1", 1),
            ("Т.Документ.Артикул = 1", 1), ("Документ.Артикул = 1", 1), ('#ПоЗначениям("Документ.Артикул")', 1),
            ("Справочник.Артикул", 1), ("#Артикул(", 0), ("&Артикул", 0),
            ("Код КАК Артикул", 0), ("Code AS Артикул", 0),
            ("// Артикул\nТ.Артикул /* Артикул */", 1),
        ])
        self.check_conditions([
            ("Заказ ГДЕ Заказ.Ссылка В (ВЫБРАТЬ Заказ.Ссылка ИЗ Справочник.Товары КАК Заказ ГДЕ Заказ.Артикул = 1)", 1),
            ("Заказ ГДЕ Т.Заказ.Артикул", 1), ("Заказ ГДЕ Т.Артикул", 1)], owner="Document.Заказ")
        self.check_conditions([("ИЗ Справочник.Товары ГДЕ Товары.Артикул = 1", 1)], owner="InformationRegister.Товары")

    def test_bare_tables(self):
        self.check_conditions([
            ("#Если &А #Тогда Товары #Иначе Товары #КонецЕсли", 2),
            ("#If &A #Then Товары #Else Товары #EndIf", 2),
            ("#Если &А #Тогда Т #КонецЕсли Товары ГДЕ ИСТИНА", 1),
            ("#Если &А #Тогда Т #ИначеЕсли &Б #Тогда Товары #КонецЕсли", 1),
            ('#Ш("ЗначениеРазрешено(Склад)", "Товары.Артикул")', 1),
            ('Т ГДЕ Т.Код = "Товары.Артикул"', 0),
            ("ИЗ Документ.Заказ.Товары КАК Товары ГДЕ Товары.Номенклатура", 1),
        ], suffix="")
        self.check_conditions([
            ("ВЫБРАТЬ Товары.Ссылка ИЗ Справочник.Другие КАК Д, Справочник.Товары ГДЕ Товары.Код = 1", 3),
        ], suffix="", owner="Document.Заказ")
        template = "<restrictionTemplate><name>Отбор</name><condition>Товары ГДЕ Товары.Код = 1</condition></restrictionTemplate>"
        write(self.root, ROLE, rights("Т", template))
        rows = self.review(self.workspace())["attention"]
        self.assertEqual([r["before"] for r in rows], ["Товары", "Товары"])

    def test_constant_and_common_attribute(self):
        ws = self.workspace()
        dump = ws.resolve(CARD)[0]
        for kind, expected in (
                ("Constant", ["Организация", "организация", "ОРГАНИЗАЦИЯ"]),
                ("CommonAttribute", ["Организация", "организация", "ОРГАНИЗАЦИЯ"])):
            target = usages.Object(dump, kind + ".Организация", {(kind, "организация"): "Организация"}, [dump], set())
            scan = usages.Search(target, [(dump, "", True)], {}, [], ws)
            text = rights("Т.Организация = Константы.организация И Constants.ОРГАНИЗАЦИЯ = 1")
            self.assertEqual([m.group() for m, _, _, _ in scan.markup(ROLE, text, True)], expected)
        for kind, query, count in (("Constant", "ВЫБРАТЬ К.Организация ИЗ Константы КАК К", 1),
                                   ("Constant", "Т.Организация = 1", 0),
                                   ("CommonAttribute", "Т.Документ.Организация = 1", 1)):
            with self.subTest(kind=kind, query=query):
                target = usages.Object(dump, kind + ".Организация", {(kind, "организация"): "Организация"}, [dump], set())
                scan = usages.Search(target, [(dump, "", True)], {}, [], ws)
                self.assertEqual(len(list(scan.markup(ROLE, rights(query), True))), count)

    def test_language_change_after_review(self):
        template = "<restrictionTemplate><name>Отбор</name><condition>Т.Артикул</condition></restrictionTemplate>"
        write(self.root, ROLE, rights(RULE, template))
        ws = self.workspace()
        body = dict(path=CARD, fqn="Catalog.Товары.Attribute.Артикул", newName="Маркировка")
        with using("ru"):
            review = attribute_rename.run(ws, body)
            self.assertIn("шаблон Отбор", review["attention"][-1]["reason"])
        with using("en"):
            result = attribute_rename.run(ws, dict(body, reviewToken=review["reviewToken"],
                                          revision=review["revision"], confirmed=True), apply=True)
        self.assertTrue(result["applied"])
        self.assertIn("template Отбор", result["attention"][-1]["reason"])
        self.assertEqual((self.root / ROLE).read_text("utf-8-sig"), rights(RULE, template))

    def test_wizard_language_and_paging(self):
        ws = self.workspace()
        with using("en"):
            review = self.review(ws)
            self.assertIn("manually", review["attention"][0]["reason"])
        body = dict(path=CARD, fqn="Catalog.Товары", wizard=True, objectRename=True,
                    reviewToken=review["reviewToken"], revision=review["revision"])
        with using("ru"):
            page = attribute_rename.run(ws, dict(body, offset=review["changedCount"] + 1, limit=1))
            row, = page["attention"]
            self.assertIn("вручную", row["reason"])
            self.assertEqual(row["column"], 23)
            result = attribute_rename.run(ws, dict(body, newName="Изделия", selected=[], confirmed=True), apply=True)
        self.assertTrue(result["applied"])
        self.assertIn(RULE, (self.root / ROLE).read_text("utf-8-sig"))

    def test_roles_and_queries(self):
        ws = self.workspace()
        write(self.root, ROLE, rights(RULE, "<object><name>Catalog.Товары.Attribute.Артикул</name></object>"))
        rows = self.review(ws)["attention"]
        self.assertEqual([(r["line"], r["column"]) for r in rows], [(4, 12), (4, 23)])
        for row in rows:
            self.assertIn("Роль Чтение, Catalog.Товары", row["reason"])
            self.assertIn("вручную", row["reason"])
            self.assertFalse(row.get("editable"))
        result = usages.request(ws, dict(fqn="Catalog.Товары", searchId=str(uuid4())))
        found = [r for r in result["results"] if r["path"] == ROLE]
        self.assertEqual(sorted((r["group"], r["mentions"]) for r in found), [("Запросы", 2), ("Права", 2)])

    def test_template_and_other_owner(self):
        extra = """<!-- <condition>Catalog.Товары</condition> -->
<object><name>Document.Товары</name><right><restrictionByCondition>
<condition>Товары WHERE Товары.Код = Т.Товары AND Document.Товары.Код = 0
 AND Т.Ссылка REFS catalog.ТОВАРЫ // Catalog.Товары
 AND Т.Ссылка ССЫЛКА Справочник.То&#1074;ары</condition></restrictionByCondition></right></object>
<restrictionTemplate><name>Фильтр</name><condition><![CDATA[Т.Товары = 1 AND Товары = 1
 AND Т.Ссылка REFS Catalog.Товары AND Т.Вес > 1 /* Справочник.Товары */
 AND Т.Ссылка IN (SELECT Товары.Ref FROM Catalog.Товары)]]></condition></restrictionTemplate>"""
        write(self.root, ROLE, rights('#Фильтр(&quot;Справочник.Товары&quot;, &quot;Т.Артикул&quot;) '
                                      'И Т . Товары = 1 И ТоварыНовые = 1', extra))
        ws = self.workspace()
        with using("en"):
            rows = self.review(ws)["attention"]
            # The document has the same name. Its own table cannot be told from the catalog, so the row stays.
            self.assertEqual([r["before"] for r in rows],
                             ["Товары", "Товары", "ТОВАРЫ", "Товары", "Товары", "Товары", "Товары"])
            self.assertIn("Document.Товары", rows[2]["reason"])
            self.assertIn("template Фильтр", rows[4]["reason"])
            self.assertIn("manually", rows[4]["reason"])
        for suffix, owner in ((".Attribute.Артикул", "Catalog.Товары"),
                              (".TabularSection.Упаковки.Attribute.Вес", "шаблон Фильтр")):
            row, = self.review(ws, suffix)["attention"]
            self.assertIn(owner, row["reason"])
            self.assertIn("вручную", row["reason"])

    def test_decoded_positions_and_roles_without_direct_links(self):
        encoded = "То&#1074;ар&#1099;"
        text = rights('Т ГДЕ Т.Название = "📦" И Т.Ссылка ССЫЛКА Справочник.' + encoded)
        text = text.replace("Catalog.Товары", "Document.Заказ")
        write(self.root, ROLE, text)
        ws = self.workspace()
        row, = self.review(ws)["attention"]
        column = 1 + len(text.splitlines()[3].split(encoded)[0].encode("utf-16-le")) // 2
        self.assertEqual((row["column"], row["length"]), (column, len(encoded)))
        result = usages.request(ws, dict(fqn="Catalog.Товары", searchId=str(uuid4())))
        row, = [r for r in result["results"] if r["path"] == ROLE]
        self.assertEqual((row["group"], row["column"]), ("Запросы", column))

    def test_restriction_kinds(self):
        ws = self.workspace()
        dump = ws.resolve(CARD)[0]
        for kind in ("Catalog", "Document", "DocumentJournal", "Sequence", "ExchangePlan",
                     "BusinessProcess", "Task", "ChartOfAccounts", "ChartOfCalculationTypes",
                     "ChartOfCharacteristicTypes", "ExternalDataSource", *usages.REGISTERS):
            with self.subTest(kind=kind):
                owner = usages.Object(dump, kind + ".Goods", {(kind, "goods"): "Goods"}, [dump], set())
                scan = usages.Search(owner, [(dump, "", True)], {}, [], ws)
                text = rights('Goods WHERE goods.Code = 1 AND T.Goods = 1 AND T.Ref REFS '
                              + usages.SINGULAR[kind][0] + '.GOODS').replace("Catalog.Товары", owner.fqn)
                self.assertEqual([m.group() for m, _, title, _ in scan.markup(ROLE, text, True) if title],
                                 ["Goods", "goods", "GOODS"])

    def test_reference_shaped_condition(self):
        write(self.root, ROLE, rights("Catalog.Товары"))
        ws = self.workspace()
        result = self.review(ws)
        self.assertEqual([r["line"] for r in result["changes"] if r["path"] == ROLE], [2])
        self.assertEqual([r["line"] for r in result["attention"]], [4])

    def test_wizard(self):
        write(self.root, "Catalogs/Товары/Ext/ObjectModule.bsl", "А = Справочники.Товары.ПустаяСсылка();")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            with browser.new_page() as page:
                for outside in (False, True):
                    area = self.root.parent / "Область" if outside else self.root
                    area.mkdir(exist_ok=True)
                    with reader(area) as url:
                        if outside:
                            update_project(page, url, self.root, kind="configuration")
                        page.goto(url)
                        page.fill("#filter", "Товары")
                        page.locator("#tree .label", has_text="Товары").first.click()
                        page.locator('#palette [data-key="Name"] button').first.click()
                        page.fill("#renameNew", "Изделия")
                        expect(page.locator("#renameRestrictions")).to_be_visible()
                        expect(page.locator("#renameRestrictions")).to_contain_text("вручную")
                        page.click("#renameAll")
                        manual = page.locator("#renameList > div", has_text="Роль Чтение, Catalog.Товары")
                        expect(manual).to_have_count(2)
                        for box in manual.locator("input").all():
                            expect(box).to_be_disabled()
                            expect(box).not_to_be_checked()
                        if outside:
                            page.click("#renameApply")
                            expect(page.locator("#renameAttribute")).not_to_be_visible()
                            self.assertEqual((self.root / ROLE).read_text("utf-8-sig"),
                                             rights(RULE).replace("Catalog.Товары", "Catalog.Изделия"))
                        else:
                            page.keyboard.press("Escape")
                            write(self.root, ROLE, rights("Т ГДЕ Т.Код = 1"))
                            page.locator('#palette [data-key="Name"] button').first.click()
                            expect(page.locator("#renameAll")).to_be_enabled()
                            expect(page.locator("#renameRestrictions")).to_be_hidden()
                            page.keyboard.press("Escape")
                            write(self.root, ROLE, rights(RULE))
            browser.close()
