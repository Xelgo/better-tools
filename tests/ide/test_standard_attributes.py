"""Standard attributes of objects whose XML has no StandardAttributes node: object data, form and saved paths."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from check_forms import descriptor, expect, project, reader, sync_playwright, write
from extension_fields import standards
from form_elements import data_paths, place
from managed_forms import place_fields
from metadata import xml
from properties import inspect_xml, patch_xml
from tree_properties import fields

TABLE = ('<TabularSection uuid="1"><Properties><Name>Товары</Name><LineNumberLength>5</LineNumberLength></Properties>'
         '<ChildObjects><Attribute uuid="2"><Properties><Name>Цена</Name></Properties></Attribute></ChildObjects>'
         "</TabularSection>")
REF = "DeletionMark Ref"
PREDEFINED = "Predefined PredefinedDataName"
TREE = "<Hierarchical>true</Hierarchical><HierarchyType>{}</HierarchyType>"
CASES = [
    ("Document", "<NumberLength>9</NumberLength>", f"Number Date {REF} Posted"),
    ("Document", "<NumberLength>0</NumberLength>", f"Date {REF} Posted"),
    ("Catalog", "<Hierarchical>false</Hierarchical><Owners/><CodeLength>9</CodeLength>",
     f"Code Description {REF} {PREDEFINED}"),
    ("Catalog", TREE.format("HierarchyFoldersAndItems") + "<CodeLength>0</CodeLength>",
     f"Description Parent IsFolder {REF} {PREDEFINED}"),
    ("Catalog", TREE.format("HierarchyOfItems") + "<Owners><xr:Item>Catalog.Склады</xr:Item></Owners>",
     f"Code Description Parent Owner {REF} {PREDEFINED}"),
    ("InformationRegister", "<InformationRegisterPeriodicity>Nonperiodical</InformationRegisterPeriodicity>"
     "<WriteMode>Independent</WriteMode>", ""),
    ("InformationRegister", "<InformationRegisterPeriodicity>Day</InformationRegisterPeriodicity>"
     "<WriteMode>Independent</WriteMode>", "Period"),
    ("InformationRegister", "<InformationRegisterPeriodicity>RecorderPosition</InformationRegisterPeriodicity>"
     "<WriteMode>RecorderSubordinate</WriteMode>", "Period Recorder LineNumber Active"),
    ("AccumulationRegister", "<RegisterType>Balance</RegisterType>", "Period Recorder LineNumber Active RecordType"),
    ("AccumulationRegister", "<RegisterType>Turnovers</RegisterType>", "Period Recorder LineNumber Active"),
    ("ChartOfCharacteristicTypes", "<Hierarchical>true</Hierarchical>",
     f"Code Description Parent IsFolder ValueType {REF} {PREDEFINED}"),
    ("ChartOfAccounts", "", f"Code Description Parent Order Type OffBalance {REF} {PREDEFINED}"),
    ("Enum", "", "Ref Order"),
    ("Report", "", ""),
]


def described(kind, properties="", children=""):
    return descriptor(kind, "Пример", children, properties).encode()


def shown(raw, parent="0.0"):
    """Names in the order of the data page, which turns the order of the XML round."""
    return [n["sourceName"] for n in reversed(inspect_xml(raw)["nodes"])
            if n["kind"] == "StandardAttribute" and n["parent"] == parent]


def form(kind):
    return (f'<Form version="2.20" xmlns:v8="v8"><ChildItems/><Attributes><Attribute name="Объект" id="1"><Type>'
            f"<v8:Type>cfg:{kind}Object.Пример</v8:Type></Type><MainAttribute>true</MainAttribute></Attribute>"
            "</Attributes></Form>").encode()


class StandardAttributes(unittest.TestCase):
    def test_composition_by_kind(self):
        for kind, properties, names in CASES:
            with self.subTest(kind=kind, properties=properties):
                raw = described(kind, properties)
                self.assertEqual(shown(raw), names.split())
                # The form tree and the object data follow the same rules.
                self.assertEqual([n["dataName"] for n in standards(xml(raw)[0], "")], names.split())

    def test_catalog_fields_in_tree_properties(self):
        for hierarchy in ("HierarchyOfItems", "HierarchyFoldersAndItems"):
            catalog = xml(described("Catalog", TREE.format(hierarchy)))[0]
            names = fields(catalog)
            self.assertIn("Parent", names)
            self.assertEqual("IsFolder" in names, hierarchy == "HierarchyFoldersAndItems")

    def test_tabular_section(self):
        for length, names in (("5", ["LineNumber"]), ("0", [])):
            raw = described("Document", children=TABLE.replace(">5<", f">{length}<"))
            section = next(n["id"] for n in inspect_xml(raw)["nodes"] if n["kind"] == "TabularSection")
            self.assertEqual(shown(raw, section), names)

    def test_values_of_the_xml_are_kept(self):
        raw = described("Document", '<StandardAttributes><xr:StandardAttribute name="Date"><xr:Comment>Своё</xr:Comment>'
                                    "</xr:StandardAttribute></StandardAttributes>")
        self.assertEqual(shown(raw), ["Date"])
        node = next(n for n in inspect_xml(raw)["nodes"] if n["kind"] == "StandardAttribute")
        self.assertNotIn("implicit", node)
        self.assertEqual(next(p["value"] for p in node["props"] if p["key"] == "Comment"), "Своё")

    def test_absent_attributes_are_read_only(self):
        raw = described("Document", "<NumberLength>9</NumberLength>")
        nodes = [n for n in inspect_xml(raw)["nodes"] if n.get("implicit")]
        self.assertEqual(len(nodes), 5)
        self.assertEqual(patch_xml(raw, {}), raw)
        for node in nodes:
            self.assertIn("StandardAttributes", next(p["value"] for p in node["props"] if p["key"] == "Default"))
            for prop in node["props"]:
                self.assertEqual(prop["kind"], "readonly")
                with self.assertRaises(ValueError):
                    patch_xml(raw, {prop["id"]: "Новое"})

    def test_form_paths_are_stored_in_english(self):
        owner = xml(described("Document", "<NumberLength>9</NumberLength>", TABLE))[0]
        raw = form("Document")
        paths = data_paths(xml(raw), owner)
        self.assertEqual(paths["Объект.Posted"]["kind"], "CheckBoxField")
        self.assertNotIn("Объект.Номер", paths)
        # The Russian name is accepted from MCP and from the dialog.
        for path in ("Объект.Number", "Объект.Номер"):
            result, name = place(raw, dict(dataPath=path), paths)
            self.assertEqual(name, "Номер")
            self.assertEqual(xml(result).findtext("ChildItems/InputField/DataPath"), "Объект.Number")
        # A dragged table gets its own columns, the line number is a separate choice.
        result, table = place(raw, dict(dataPath="Объект.Товары"), paths)
        self.assertEqual([e.text for e in xml(result).findall("ChildItems/Table/ChildItems/*/DataPath")],
                         ["Объект.Товары.Цена"])
        result, name = place(result, dict(dataPath="Объект.Товары.LineNumber", parent=table), paths)
        self.assertEqual(name, "ТоварыНомерСтроки")
        self.assertEqual(xml(result).findtext("ChildItems/Table/ChildItems/LabelField/DataPath"),
                         "Объект.Товары.LineNumber")

    def test_catalog_wizard(self):
        owner = xml(described("Catalog", "<CodeLength>9</CodeLength>", TABLE))[0]
        result = place_fields(form("Catalog"), owner, ["Код", "Наименование", "Товары"])
        items = xml(result).find("ChildItems")
        self.assertEqual([(e.get("name"), e.findtext("DataPath")) for e in items], [
            ("Код", "Объект.Code"), ("Наименование", "Объект.Description"), ("Товары", "Объект.Товары")])
        self.assertEqual([(e.tag, e.findtext("DataPath"), e.findtext("Title/item/content"))
                          for e in items.find("Table/ChildItems")][0],
                         ("LabelField", "Объект.Товары.LineNumber", "N"))
        with self.assertRaisesRegex(ValueError, "уже размещено"):
            place_fields(result, owner, ["Код"])

    def test_additional_fields(self):
        with TemporaryDirectory() as temp, sync_playwright() as pw:
            root = Path(temp).resolve() / "Проект"
            write(root, "Configuration.xml", descriptor("Configuration", "Тест", "<Catalog>Пример</Catalog>"))
            owner = descriptor("Catalog", "Пример", "<Form>Карточка</Form>", "<CodeLength>9</CodeLength>")
            write(root, "Catalogs/Пример.xml", owner)
            path = "Catalogs/Пример/Forms/Карточка"
            write(root, path + ".xml", descriptor("Form", "Карточка"))
            layout = place_fields(form("Catalog"), xml(owner.encode())[0], ["Код"])
            write(root, path + "/Ext/Form.xml", layout.decode("utf-8-sig"))
            with reader(root) as url:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page()
                    page.goto(url)
                    page.wait_for_selector("#tree .row")
                    page.evaluate("path => window.openReference(path)", path + ".xml")
                    page.click("#placeFormFields")
                    expect(page.locator("#additionalFields label")).to_have_text(["Наименование"])
                finally:
                    browser.close()

    def test_editor(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, ONEC_NO_LSP="1"):
            root = Path(temp).resolve() / "Проект"
            data = project(root, '<UsualGroup name="Шапка" id="1"><ChildItems/></UsualGroup>')
            owner, file = root / f"Documents/{data['doc']}.xml", root / data["path"] / "Ext/Form.xml"
            before = owner.read_bytes()
            with reader(root) as url, sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1570, "height": 940})
                    page.set_default_timeout(20000)
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    self.form(page, url, data, file)
                    self.double_click(page)
                    self.object_data(page, data)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()
            self.assertEqual(owner.read_bytes(), before)

    def form(self, page, url, data, file):
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
        page.wait_for_function("active?.mode === 'form' && active.ready")
        fields = page.locator("#formData")
        fields.locator(".dataRow").filter(has_text=data["main"]).first.locator("[data-expand]").click()
        for key in ("Number", "Date"):
            fields.locator(f'[data-form-path="{data["main"]}.{key}"]').drag_to(
                page.locator('#outline [data-ref][title^="Шапка"]'))
            page.wait_for_function("path => !active.previewing && active.doc.nodes.some(n => n.orderGroup && "
                                   "n.props.some(p => p.key === 'DataPath' && p.value === path))",
                                   arg=f"{data['main']}.{key}")
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        items = xml(file.read_bytes()).findall("ChildItems/UsualGroup/ChildItems/InputField")
        self.assertEqual([(e.get("name"), e.findtext("DataPath")) for e in items],
                         [("Номер", data["main"] + ".Number"), ("Дата", data["main"] + ".Date")])

    def double_click(self, page):
        panel = page.locator("#palette")
        for element, name in ((page.locator('#outline [data-ref][title^="Номер"]'), "Номер"),
                              (page.frame_locator("#preview iframe").locator('[data-control][data-name="Дата"]'), "Дата")):
            if panel.is_visible():
                page.dispatch_event("#panelToggle", "click")
            expect(panel).to_be_hidden()
            for _ in range(2):
                element.dblclick()
                expect(panel).to_be_visible()
                expect(page.locator("#subject")).to_contain_text(name)

    def object_data(self, page, data):
        page.evaluate("path => window.openReference(path)", f"Documents/{data['doc']}.xml")
        page.wait_for_function("active?.mode === 'object' && active.ready")
        page.evaluate("active.objectPage = 'Данные'; paintDocument(active, true)")
        tree = page.locator("#standardTree")
        for name in ("Номер", "Дата", "Проведен", "Ссылка", "ПометкаУдаления"):
            expect(tree.get_by_text(name, exact=True)).to_be_visible()
        tree.get_by_text("Номер", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.dispatch_event("#panelToggle", "click")
        expect(page.locator('#palette [data-key="Default"]')).to_contain_text("StandardAttributes")
        expect(page.locator("#palette [data-property]").locator("input, textarea, select")).to_have_count(0)
        expect(page.locator("#save")).to_be_disabled()


if __name__ == "__main__":
    unittest.main()
