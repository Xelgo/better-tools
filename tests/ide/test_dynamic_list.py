"""List sources in the form editor, with a real draft and the usual partial import plan."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from app import revision, save
from check_forms import descriptor, expect, project, reader, sync_playwright, write
from dynamic_list import settings
from form_elements import data_paths, list_reference, project as project_form
from incremental import VersionIndex
from managed_forms import list_settings
from metadata import Dump, Support, xml
from projects import Workspace
from properties import inspect_xml, patch_xml
from storage import workspace_scope
from test_mcp_extension import support


KEEP = '<ListSettings>\n\t<!-- keep -->\n\t<filter a="1"/><order/><conditionalAppearance/>\n</ListSettings>'
QUERY = """ВЫБРАТЬ
    Д.Ссылка КАК Заказ, // КАК Нет,
    Т.Наименование КАК Товар,
    ЕСТЬNULL(Т.Код, "КАК Текст, ИЗ") КАК Код
ИЗ
    Документ.Заказы КАК Д
    ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Товары КАК Т
    ПО Д.Товар = Т.Ссылка
ГДЕ Д.Дата < &Граница"""


class DynamicList(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "Проект"
        data = project(self.root, extra="<Catalog>Товары</Catalog><Document>Заказы</Document>")
        self.path = data["path"] + "/Ext/Form.xml"
        self.file = self.root / self.path
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        field = "<Attribute><Properties><Name>Товар</Name><Type><Type>cfg:CatalogRef.Товары</Type></Type></Properties></Attribute>"
        field += "<Attribute><Properties><Name>Артикул</Name></Properties></Attribute>"
        write(self.root, "Documents/Заказы.xml", descriptor("Document", "Заказы", field))
        body = list_settings("Document.Заказы").replace("<ListSettings/>", KEEP)
        self.attr = ('<Attribute name="Список" id="1"><Type><Type>cfg:DynamicList</Type></Type>'
                     f'<MainAttribute>true</MainAttribute>{body}</Attribute>')
        self.raw = ('<Form xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="2.20">\n'
                    '<ChildItems><Table name="Список" id="3"><DataPath>Список</DataPath><ChildItems>'
                    '<LabelField name="Дата" id="4"><DataPath>Список.Date</DataPath></LabelField>'
                    '</ChildItems></Table></ChildItems>\n'
                    f'<Attributes>{self.attr}</Attributes>\n</Form>').encode("utf-8-sig")
        self.file.write_bytes(self.raw)
        self.dump = Dump(self.root)

    @staticmethod
    def step(raw, **changes):
        before = settings(xml(raw).find("Attributes/Attribute"))
        return dict(dynamicList=dict(name="Список", settings=before | changes))

    def edit(self, raw, mode=2, **changes):
        step = self.step(raw, **changes)
        return project_form(self.dump, self.path, raw, dict(formSteps=[step]), None, Support(), mode)

    def test_long_imported_name(self):
        old = "С" * 81
        raw = self.raw.replace("Список".encode(), old.encode())
        step = self.step(raw, read=False)
        step["dynamicList"]["name"] = old
        result, _, _ = project_form(self.dump, self.path, raw, dict(formSteps=[step]), None, Support(), 1)
        self.assertFalse(settings(xml(result).find("Attributes/Attribute"))["read"])

    def test_list_and_base_are_preserved(self):
        for nl in (b"\n", b"\r\n"):
            base = f"<BaseForm><Attributes>{self.attr}</Attributes></BaseForm>".encode()
            raw = self.raw.replace(b"</Form>", base + b"</Form>").replace(b"\n", nl)
            result, _, paths = self.edit(raw, manual=True, query=QUERY, read=False)
            self.assertIn(base.replace(b"\n", nl), result)
            self.assertEqual(result.count(KEEP.encode().replace(b"\n", nl)), 2)
            self.assertIn(b"&lt; &amp;", result)
            self.assertIn(QUERY.encode().split(b"//")[0], result)
            outside = result.split(b"<QueryText>")[0] + result.split(b"</QueryText>")[1]
            self.assertEqual(outside.count(b"\n"), outside.count(nl))
            changed, _, _ = self.edit(result, query=QUERY.replace("Граница", "Начало"))
            self.assertEqual(changed, result.replace("Граница".encode(), "Начало".encode()))
            box = xml(result).find("Attributes/Attribute/Settings")
            self.assertEqual([n.tag for n in box], ["ManualQuery", "DynamicDataRead", "QueryText", "MainTable", "ListSettings"])
            self.assertEqual(box.findtext("QueryText"), QUERY)
            self.assertEqual({k for k, v in paths.items() if not v.get("nested") and not v.get("standard")}, {"Список", "Список.Заказ", "Список.Товар", "Список.Код"})
            self.assertEqual(paths["Список.Товар"]["dataType"], "Строка")
            self.assertNotIn("Список.Заказ.Number", paths)
            nested = list_reference(self.dump, self.path, result, None, "Список.Заказ")
            self.assertEqual(nested["Список.Заказ.Number"]["alias"], "Список.Заказ.Номер")
            self.assertEqual(xml(result).findtext(".//LabelField/DataPath"), "Список.Date")
            keyed, _, _ = self.edit(result, table="", keyType="RowKey", keys=["Заказ", "Код"])
            box = xml(keyed).find("Attributes/Attribute/Settings")
            self.assertEqual([n.tag for n in box][-4:], ["KeyType", "KeyField", "KeyField", "ListSettings"])
            self.assertEqual([n.text for n in box.findall("KeyField")], ["Заказ", "Код"])
            plain, _, paths = self.edit(keyed, manual=False, query="", table="Catalog.Товары", keyType="", keys=[])
            self.assertIn("Список.Description", paths)
            self.assertNotIn("Список.Заказ", paths)
            box = xml(plain).find("Attributes/Attribute/Settings")
            self.assertEqual([n.tag for n in box], ["ManualQuery", "DynamicDataRead", "MainTable", "ListSettings"])
            self.assertEqual(box.findtext("DynamicDataRead"), "false")
            self.assertEqual(box.findtext("MainTable"), "Catalog.Товары")

    def test_query_sources_without_main_table(self):
        query = "ВЫБРАТЬ Т.*, Д.Ссылка КАК Документ ИЗ Справочник.Товары КАК Т СОЕДИНЕНИЕ Документ.Заказы КАК Д ПО ИСТИНА"
        _, _, paths = self.edit(self.raw, table="", manual=True, query=query)
        self.assertEqual(paths["Список.Description"]["alias"], "Список.Наименование")
        self.assertNotIn("Список.Date", paths)
        self.assertEqual(paths["Список.Документ"]["dataType"], "ДокументСсылка.Заказы")

    def with_paths(self):
        always = "<UseAlways><Field>Список.Ref</Field><Field>Список.Артикул</Field></UseAlways>"
        picture = "<RowPictureDataPath>Список.Number</RowPictureDataPath>"
        return self.raw.replace(b"<Settings ", always.encode() + b"<Settings ").replace(
            b"</DataPath>", b"</DataPath>" + picture.encode(), 1)

    def remove_always(self, raw, fields):
        step = dict(dynamicList=dict(name="Список", removeAlways=fields))
        return project_form(self.dump, self.path, raw, dict(formSteps=[step]), None, Support(), 2)

    def check_fields(self, table, query, valid, lost=()):
        marks = "".join(f"<Field>Список.{name}</Field>" for name in [*valid, *lost])
        always = f"<UseAlways>{marks}</UseAlways>".encode()
        raw = self.raw.replace(b"<Settings ", always + b"<Settings ")
        result, _, paths = self.edit(raw, manual=bool(query), table=table, query=query)
        self.assertIn(always, result)
        self.assertFalse(paths["Список"]["unchecked"])
        self.assertEqual(paths["Список"]["lostAlways"], ["Список." + name for name in lost])
        return paths

    def test_main_table_supplies_only_unselected_keys(self):
        catalog = "Catalog.Товары"
        query = "ВЫБРАТЬ Т.Наименование КАК Имя ИЗ Справочник.Товары КАК Т"
        keys = ["Ссылка", "Ref", "ПометкаУдаления", "DeletionMark"]
        self.check_fields(catalog, query, keys, ["Код", "Наименование", "Предопределенный", "ЭтоГруппа"])
        self.check_fields("", query, ["Имя"], keys)
        self.check_fields(catalog, query.replace("Т.Наименование КАК Имя", "Т.Ссылка КАК Ссылка"), ["Ссылка"], ["Ref"])
        self.check_fields(catalog, query.replace("Т.Наименование КАК Имя", "Т.Ref КАК Товар"), ["Товар"], ["Ссылка", "Ref"])
        self.check_fields(catalog, "ВЫБРАТЬ Д.Ссылка КАК Заказ ИЗ Справочник.Товары КАК Т "
                          "СОЕДИНЕНИЕ Документ.Заказы КАК Д ПО Д.Товар = Т.Ссылка", keys)
        write(self.root, "Catalogs/Группы.xml", descriptor("Catalog", "Группы", properties="<Hierarchical>true</Hierarchical>"))
        self.check_fields("Catalog.Группы", query.replace("Товары", "Группы"), ["IsFolder", "ЭтоГруппа"])
        self.check_fields("Document.Заказы", "ВЫБРАТЬ Д.Товар ИЗ Документ.Заказы КАК Д",
                          keys + ["Date", "Дата", "Posted", "Проведен"], ["Номер", "Артикул"])

    def test_register_keys_and_resource(self):
        fields = ("<Dimension><Properties><Name>Товар</Name></Properties></Dimension>"
                  "<Resource><Properties><Name>Цена</Name></Properties></Resource>")
        props = "<WriteMode>RecorderSubordinate</WriteMode><InformationRegisterPeriodicity>Day</InformationRegisterPeriodicity>"
        write(self.root, "InformationRegisters/Цены.xml", descriptor("InformationRegister", "Цены", fields, props))
        query = "ВЫБРАТЬ Р.Цена КАК Сумма ИЗ РегистрСведений.Цены КАК Р"
        self.check_fields("InformationRegister.Цены", query, ["Товар", "Period", "Период", "Recorder", "Регистратор",
                          "LineNumber", "НомерСтроки"], ["Цена"])
        self.check_fields("InformationRegister.Цены", query.replace("Р.Цена", "Р.Товар"), ["Сумма"], ["Товар"])

    def test_numbered_fields_and_first_union_selection(self):
        for fields in ("Т.Ссылка, Д.Ссылка", "Т.*, Д.*", "*"):
            query = f"ВЫБРАТЬ {fields} ИЗ Справочник.Товары КАК Т СОЕДИНЕНИЕ Документ.Заказы КАК Д ПО Т.Ссылка = Д.Товар"
            paths = self.check_fields("", query, ["Ссылка", "Ref", "Ссылка1", "Ref1"], ["Ref2"])
            self.assertEqual(paths["Список.Ref1"]["alias"], "Список.Ссылка1")
            self.assertEqual(paths["Список.Ref1"]["dataType"], "ДокументСсылка.Заказы")
        self.check_fields("", "ВЫБРАТЬ Д.ВерсияДанных, Д.МоментВремени ИЗ Документ.Заказы КАК Д "
                          "ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ Д.ВерсияДанных КАК Версия, Д.МоментВремени ИЗ Документ.Заказы КАК Д",
                          ["ВерсияДанных", "DataVersion", "МоментВремени", "PointInTime"], ["Версия"])

    def test_tabular_section_in_plain_list_and_star(self):
        section = "<TabularSection><Properties><Name>Строки</Name></Properties></TabularSection>"
        write(self.root, "Documents/Счета.xml", descriptor("Document", "Счета", section))
        for query in ("", "ВЫБРАТЬ * ИЗ Документ.Счета", "ВЫБРАТЬ С.* ИЗ Документ.Счета КАК С"):
            self.check_fields("Document.Счета", query, ["Строки"], ["Старое"])

    def test_paths_and_last_selection(self):
        raw = self.with_paths()
        for select in ("Д.Ссылка, Д.Дата, Д.Артикул, Д.Номер", "Д.*", "*"):
            result, _, paths = self.edit(raw, manual=True, query=f"ВЫБРАТЬ {select} ИЗ Документ.Заказы КАК Д")
            self.assertEqual(paths["Список.Ref"]["alias"], "Список.Ссылка")
            self.assertEqual(paths["Список.Date"]["listField"], "Дата")
            self.assertFalse(paths["Список"]["unchecked"])
            self.assertEqual([e.text for e in xml(result).iterfind(".//UseAlways/Field")], ["Список.Ref", "Список.Артикул"])
        query = ('ВЫБРАТЬ Д.Ссылка КАК Временная ПОМЕСТИТЬ ВТ ИЗ Документ.Заказы КАК Д; // ;\n'
                 'ВЫБРАТЬ Д.Ссылка, Вр.Временная КАК Итог, ";" КАК Знак ИЗ Документ.Заказы КАК Д '
                 'СОЕДИНЕНИЕ ВТ КАК Вр ПО Д.Ссылка = Вр.Временная; ; // конец')
        result, _, paths = self.edit(raw, manual=True, query=query)
        self.assertEqual({k for k, v in paths.items() if not v.get("nested") and not v.get("standard")}, {"Список", "Список.Ref", "Список.Итог", "Список.Знак"})
        self.assertEqual(paths["Список"]["lostAlways"], ["Список.Артикул"])
        self.assertEqual([e.text for e in xml(result).iterfind(".//UseAlways/Field")], ["Список.Ref", "Список.Артикул"])
        with self.assertRaisesRegex(ValueError, "Состав полей"):
            self.remove_always(result, ["Список.Ref", "Список.Артикул"])
        result, _, paths = self.remove_always(result, ["Список.Артикул"])
        self.assertEqual(paths["Список"]["lostAlways"], [])
        self.assertEqual([e.text for e in xml(result).iterfind(".//UseAlways/Field")], ["Список.Ref"])
        self.assertEqual(xml(result).findtext(".//RowPictureDataPath"), "Список.Number")
        prop = next(p for n in inspect_xml(result)["nodes"] for p in n["props"] if p["key"] == "RowPictureDataPath")
        fixed = patch_xml(result, {prop["id"]: ""}, {}, [])
        self.assertIsNone(xml(fixed).find(".//RowPictureDataPath"))
        result, _, paths = self.edit(fixed, query="ВЫБРАТЬ Д.Ссылка КАК Ссылка ИЗ Документ.Заказы КАК Д")
        self.assertEqual({k for k, v in paths.items() if not v.get("nested") and not v.get("standard")}, {"Список", "Список.Ссылка"})
        nested = list_reference(self.dump, self.path, result, None, "Список.Ссылка")
        self.assertTrue(nested["Список.Ссылка.Date"]["nested"])
        result, _, _ = self.remove_always(result, ["Список.Ref"])
        self.assertIsNone(xml(result).find(".//UseAlways"))

    def test_uncertain_selection_preserves_bindings(self):
        raw = self.with_paths()
        for query in ("ВЫБРАТЬ Д.Дата, Д.Номер + Д.Артикул ИЗ Документ.Заказы КАК Д",
                      "ВЫБРАТЬ Д.Дата, ГОД(Д.Дата) ИЗ Документ.Заказы КАК Д",
                      "ВЫБРАТЬ Вр.* ИЗ (ВЫБРАТЬ Д.Дата ИЗ Документ.Заказы КАК Д) КАК Вр",
                      "ВЫБРАТЬ 1 КАК Номер ПОМЕСТИТЬ ВТ; ВЫБРАТЬ * ИЗ ВТ",
                      "ВЫБРАТЬ 1 КАК Номер ПОМЕСТИТЬ ВТ; ВЫБРАТЬ * ИЗ ВТ СОЕДИНЕНИЕ Документ.Заказы КАК Д ПО ИСТИНА",
                      "ВЫБРАТЬ 1 КАК Номер ПОМЕСТИТЬ ВТ;"):
            with self.subTest(query=query):
                result, _, paths = self.edit(raw, manual=True, query=query)
                self.assertTrue(paths["Список"]["unchecked"])
                self.assertNotIn("Список.Артикул", paths)
                self.assertNotIn("Список.Поле2", paths)
                self.assertIn(raw.split(b"<Settings ")[0], result)
                self.assertIn(KEEP.encode(), result)

    def test_uncertain_stars_do_not_expand_the_base_table(self):
        resource = "<Resource><Properties><Name>Количество</Name></Properties></Resource>"
        write(self.root, "AccumulationRegisters/Запасы.xml", descriptor("AccumulationRegister", "Запасы", resource))
        raw = self.with_paths().replace("Список.Артикул".encode(), "Список.КоличествоОстаток".encode())
        for query in ("ВЫБРАТЬ * ИЗ РегистрНакопления.Запасы.Остатки",
                      "ВЫБРАТЬ Запасы.* ИЗ РегистрНакопления.Запасы.Остатки КАК Запасы",
                      "ВЫБРАТЬ * ИЗ Справочник.Товары КАК Т, Документ.Заказы КАК Д",
                      "ВЫБРАТЬ * ИЗ Документ.Заказы.Строки"):
            with self.subTest(query=query):
                result, _, paths = self.edit(raw, table="", manual=True, query=query)
                self.assertEqual({k for k, v in paths.items() if not v.get("listPart")}, {"Список"})
                self.assertTrue(paths["Список"]["unchecked"])
                self.assertFalse(paths["Список"]["lostAlways"])
                with self.assertRaisesRegex(ValueError, "Состав полей"):
                    self.remove_always(result, ["Список.КоличествоОстаток"])

    def test_implicit_fields_and_existing_stale_path(self):
        write(self.root, "CommonAttributes/Область.xml", descriptor("CommonAttribute", "Область"))
        fields = ["Список.DefaultPicture", "Список.SettingsComposer", "Список.Область", "Список.Товар.Код"]
        always = "".join(f"<Field>{name}</Field>" for name in fields)
        raw = self.with_paths().replace(b"</UseAlways>", always.encode() + b"</UseAlways>")
        raw = raw.replace("Список.Артикул".encode(), "Список.Старое".encode())
        before = data_paths(xml(raw), None, self.dump)["Список"]
        self.assertEqual(before["lostAlways"], ["Список.Старое"])
        self.assertIn("defaultpicture", before["implicitFields"])
        result, _, paths = self.edit(raw)
        self.assertEqual(result, raw)
        self.assertEqual(paths["Список"]["lostAlways"], ["Список.Старое"])
        result, _, _ = self.remove_always(result, ["Список.Старое"])
        self.assertIn(always.encode(), result)

    def test_journal_and_calculated_fields(self):
        column = "<Column><Properties><Name>Склад</Name></Properties></Column>"
        write(self.root, "DocumentJournals/Учет.xml", descriptor("DocumentJournal", "Учет", column))
        calc = "<CalculatedField><dataPath>Итог</dataPath><expression>1</expression></CalculatedField>"
        raw = self.raw.replace(b"<MainTable>", calc.encode() + b"<MainTable>")
        raw, _, paths = self.edit(raw, table="DocumentJournal.Учет")
        self.assertIn("Список.Склад", paths)
        result, _, paths = self.edit(raw, manual=True, query="ВЫБРАТЬ * ИЗ ЖурналДокументов.Учет")
        self.assertIn("Список.Итог", paths)
        self.assertLess(result.index(b"<QueryText>"), result.index(b"<CalculatedField>"))

    def test_extension_uses_linked_tables_and_can_add_missing_settings(self):
        extension = self.root.parent / "Расширение"
        write(extension, "Configuration.xml", descriptor("Configuration", "Расширение"))
        base = xml(self.root / "Catalogs/Товары.xml")[0].get("uuid")
        props = (f"<ObjectBelonging>Adopted</ObjectBelonging>"
                 f"<ExtendedConfigurationObject>{base}</ExtendedConfigurationObject>")
        field = "<Attribute><Properties><Name>Расш_Цвет</Name></Properties></Attribute>"
        write(extension, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", field, props))
        dump = Dump(extension)
        dump.base_dump = self.dump
        self.dump = dump
        raw = self.raw.replace(list_settings("Document.Заказы").replace("<ListSettings/>", KEEP).encode(), b"")
        result, _, paths = self.edit(raw, table="Catalog.Товары")
        self.assertIn("Список.Расш_Цвет", paths)
        self.assertIn("Список.Description", paths)
        self.assertEqual(xml(result).find(".//Settings").get("{http://www.w3.org/2001/XMLSchema-instance}type"), "DynamicList")
        _, _, paths = self.edit(result, table="Document.Заказы")
        self.assertIn("Список.Товар", paths)

    def test_invalid_settings_and_support(self):
        for changes in (dict(mode=0), dict(table="Catalog.Нет"), dict(table=""), dict(manual=True),
                        dict(keys=["Код"]), dict(read="false"), dict(manual=True, query=QUERY, table="",
                                                                    keyType="RowKey", keys=["Код", "код"])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.edit(self.raw, **changes)
        with self.assertRaisesRegex(ValueError, "ДинамическийСписок"):
            self.edit(self.raw.replace(b"cfg:DynamicList", b"cfg:ValueTable"), read=False)

        support(self.root, self.path.removesuffix("/Ext/Form.xml") + ".xml", 0)
        self.assertEqual(self.dump.permission(self.path), (0, self.dump.owner_id(self.path)))
        body = dict(path=self.path, revision=revision(self.raw), changes={},
                    structure=dict(formSteps=[self.step(self.raw, manual=True, query=QUERY)]))
        for preview in (True, False):
            with self.assertRaisesRegex(ValueError, "правилам поддержки"):
                save(self.dump, body, preview=preview)
        self.assertEqual(self.file.read_bytes(), self.raw)

    def test_partial_load_outside_workspace(self):
        folder = self.root.parent / "Рабочая область"
        folder.mkdir()
        ws = Workspace(Dump(folder), self.root.parent / "profile/workspaces/ide.json")
        self.addCleanup(ws.close)
        rel = self.path.removesuffix("/Ext/Form.xml")
        desc, module = rel + ".xml", rel + "/Ext/Form/Module.bsl"
        uid = xml(self.root / desc)[0].get("uuid")
        name = "Document." + rel.split("/")[1] + ".Form." + rel.split("/")[-1]
        index = VersionIndex(f'<ConfigDumpInfo><ConfigVersions><Metadata name="{name}" id="{uid}" configVersion="1"/>'
                             f'<Metadata name="{name}.Form" id="layout" configVersion="2"/></ConfigVersions></ConfigDumpInfo>')
        with workspace_scope(ws):
            step = self.step(self.raw, manual=True, query=QUERY)
            body = dict(path=self.path, revision=revision(self.raw), changes={}, structure=dict(formSteps=[step]))
            preview = save(self.dump, body, preview=True)
            self.assertEqual(self.file.read_bytes(), self.raw)
            step["previewRevision"] = preview["previewRevision"]
            saved = save(self.dump, body)
            self.assertIn("Список.Заказ", saved["formPaths"])
            self.assertFalse((self.root / ".metadata").exists())
            before = {self.path: body["revision"], desc: "1", module: "2"}
            plan = index.plan(self.root, before, before | {self.path: saved["revision"]})
            self.assertEqual(set(plan.files), set(before))
            self.assertEqual(plan.existing, {uid, "layout"})

    def test_form_editor(self):
        self.file.write_bytes(self.with_paths().replace(b"</UseAlways>", "<Field>Список.Date</Field></UseAlways>".encode()))
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1510, "height": 960})
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.path.removesuffix("/Ext/Form.xml") + ".xml")
        row = page.locator('#formData [data-form-path="Список"] [data-field]')
        row.dblclick()
        expect(page.locator("#listTable")).to_have_value("Document.Заказы")
        page.check("#listManual")
        offer = page.input_value("#listQuery")
        self.assertIn("Документ.Заказы", offer)
        self.assertIn("Т.Ссылка", offer)
        self.assertNotIn("КАК Ref", offer)
        page.fill("#listQuery", "ВЫБРАТЬ Д.Дата, ГОД(Д.Дата) ИЗ Документ.Заказы КАК Д")
        page.click("#wsApply")
        expect(page.locator('#palette [data-key="ListNotice"]')).to_contain_text("не удалось проверить")
        errors = page.locator('#palette [data-key="MissingPaths"]')
        remove = page.get_by_role("button", name="Убрать из списка", exact=True)
        expect(errors).to_have_count(0)
        expect(remove).to_have_count(0)
        expect(page.locator("#status.error")).to_have_count(0)
        self.assertIn("Список.Артикул", page.evaluate("active.doc.layout.always"))
        page.click("#undoDraft")
        row.dblclick()
        page.check("#listManual")
        page.click("#listBuilder")
        expect(page.locator("#queryTables button")).to_have_count(1)
        page.click("#queryCancel")
        page.uncheck("#listRead")
        page.click("#listText")
        page.fill("#queryText", "ВЫБРАТЬ * ИЗ Справочник.")
        page.keyboard.press("Control+Space")
        expect(page.locator("#queryHints")).to_contain_text("Товары")
        page.keyboard.press("Escape")
        page.fill("#queryText", QUERY)
        page.click("#queryApply")
        expect(page.locator("#listQuery")).to_have_value(QUERY)
        page.click("#listBuilder")
        expect(page.locator("#queryTables button")).to_have_count(2)
        page.click("#queryCancel")
        expect(page.locator("#listQuery")).to_have_value(QUERY)
        with page.expect_request(lambda req: req.url.endswith("/api/events") and req.method == "POST") as event:
            page.click("#wsApply")
        self.assertEqual(event.value.post_data_json["level"], "error")
        self.assertIn("Список.Number", event.value.post_data_json["message"])
        expect(page.locator("#wsDialog")).to_be_hidden()
        field = page.locator('#formData [data-form-path="Список.Заказ"]')
        expect(field).to_be_visible()
        for message in ("1С не загрузит форму, пока путь не исправлен", "Данные картинки строки — Список.Number",
                        '"Использовать всегда" — Список.Ref', "Список.Артикул", "Проверьте отбор"):
            expect(errors).to_contain_text(message)
        expect(errors).not_to_contain_text("Список.Date")
        self.assertIn("Список.Артикул", page.evaluate("active.doc.layout.always"))
        remove.click()
        expect(remove).to_have_count(0)
        self.assertEqual(page.evaluate("active.doc.layout.always"), ["Список.Date"])
        expect(errors).to_contain_text("Список.Number")
        page.click("#undoDraft")
        expect(remove).to_be_visible()
        expect(field).to_be_visible()
        self.assertIn("Список.Артикул", page.evaluate("active.doc.layout.always"))
        page.click("#redoDraft")
        expect(remove).to_have_count(0)
        self.assertEqual(page.evaluate("active.doc.layout.always"), ["Список.Date"])
        page.click("#undoDraft")
        expect(remove).to_be_visible()
        page.click("#undoDraft")
        expect(field).to_have_count(0)
        self.assertFalse(page.evaluate("active.dirty"))
        self.assertIn("Список.Артикул", page.evaluate("active.doc.layout.always"))
        page.click("#redoDraft")
        expect(field).to_be_visible()
        page.click("#redoDraft")
        expect(remove).to_have_count(0)
        page.locator('#palette [data-key="Settings"] button').click()
        page.select_option("#listTable", "")
        page.select_option("#listKeyType", "FieldValue")
        page.fill("#listKeys", "Заказ")
        page.click("#wsApply")
        expect(page.locator('#palette [data-key="KeyField"]')).to_contain_text("Заказ")
        page.locator('#palette [data-key="KeyField"] button').click()
        expect(page.locator("#listKeyType")).to_have_value("FieldValue")
        page.select_option("#listTable", "Catalog.Товары")
        expect(page.locator("#listQuery")).to_have_value(QUERY)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        field.drag_to(page.locator("#outline .part").filter(has_text="Список").first)
        page.wait_for_function("!active.previewing && active.doc.nodes.some(n => n.name === 'СписокЗаказ')")
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        raw = self.file.read_bytes()
        self.assertIn(KEEP.encode(), raw)
        self.assertEqual(xml(raw).findtext(".//QueryText"), QUERY)
        self.assertEqual(xml(raw).findtext(".//MainTable"), "Catalog.Товары")
        self.assertEqual([e.text for e in xml(raw).iterfind(".//UseAlways/Field")], ["Список.Date"])
        self.assertIn("Список.Заказ", [n.text for n in xml(raw).iter("DataPath")])
        row.click()
        page.locator('#palette [data-key="ManualQuery"] button').click()
        page.uncheck("#listManual")
        expect(page.locator("#listNotice")).to_be_visible()
        page.click("#wsApply")
        expect(page.locator('#formData [data-form-path="Список.Description"]')).to_be_visible()
        expect(field).to_have_count(0)
        expect(page.locator('#palette [data-key="MissingPaths"]')).to_contain_text("Список.Заказ")
        self.assertIn("Список.Заказ", [n.text for n in xml(self.file.read_bytes()).iter("DataPath")])
