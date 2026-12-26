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
from form_elements import project as project_form
from incremental import VersionIndex
from managed_forms import list_settings
from metadata import Dump, Support, xml
from projects import Workspace
from storage import workspace_scope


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

    def test_list_and_base_are_preserved(self):
        for nl in (b"\n", b"\r\n"):
            base = f"<BaseForm><Attributes>{self.attr}</Attributes></BaseForm>".encode()
            raw = self.raw.replace(b"</Form>", base + b"</Form>").replace(b"\n", nl)
            result, _, paths = self.edit(raw, manual=True, query=QUERY, read=False)
            self.assertIn(base.replace(b"\n", nl), result)
            self.assertEqual(result.count(KEEP.encode().replace(b"\n", nl)), 2)
            self.assertIn(b"&lt; &amp;", result)
            self.assertEqual(result.count(b"\n"), result.count(nl))
            box = xml(result).find("Attributes/Attribute/Settings")
            self.assertEqual([n.tag for n in box], ["ManualQuery", "DynamicDataRead", "QueryText", "MainTable", "ListSettings"])
            self.assertEqual(box.findtext("QueryText"), QUERY)
            self.assertEqual(set(paths), {"Список", "Список.Заказ", "Список.Товар", "Список.Код"})
            self.assertEqual(paths["Список.Товар"]["dataType"], "Строка")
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
        self.assertIn("Список.Наименование", paths)
        self.assertNotIn("Список.Дата", paths)
        self.assertEqual(paths["Список.Документ"]["dataType"], "ДокументСсылка.Заказы")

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
        self.assertIn("Документ.Заказы", page.input_value("#listQuery"))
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
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        field = page.locator('#formData [data-form-path="Список.Заказ"]')
        expect(field).to_be_visible()
        expect(page.locator('#palette [data-key="MissingPaths"]')).to_contain_text("Список.Date")
        page.click("#undoDraft")
        expect(field).to_have_count(0)
        self.assertFalse(page.evaluate("active.dirty"))
        page.click("#redoDraft")
        expect(field).to_be_visible()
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
