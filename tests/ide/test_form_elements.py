"""Insertions in the form editor preserve the surrounding XML."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from check_forms import descriptor, expect, project, reader, sync_playwright, write
from form_elements import attribute_step, place
from metadata import Dump, xml


class FormElements(unittest.TestCase):
    def test_insertions(self):
        for newline, encoding in (("\r\n", "utf-8-sig"), ("\n", "utf-8")):
            def form(body):
                return ("<Form>\n\t<!-- keep -->\n\t" + body + "\n</Form>").replace("\n", newline).encode(encoding)

            with self.subTest(newline=newline):
                raw = form("<Attributes/>")
                raw, _ = attribute_step(raw, dict(name="Флаг", type="boolean"), None, False, None, 0)
                attributes = ('<Attributes>\n\t\t<Attribute name="Флаг" id="1">\n'
                              '\t\t\t<Type xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:xs="http://www.w3.org/2001/XMLSchema">\n'
                              '\t\t\t\t<v8:Type>xs:boolean</v8:Type>\n\t\t\t</Type>\n\t\t</Attribute>\n\t</Attributes>')
                self.assertEqual(raw, form(attributes))
                controls = ""
                for name, uid in (("А", 1), ("Б", 4)):
                    raw, _ = place(raw, dict(kind="InputField", name=name), {})
                    controls += (f'\t\t<InputField name="{name}" id="{uid}">\n'
                                 f'\t\t\t<ContextMenu name="{name}КонтекстноеМеню" id="{uid + 1}"/>\n'
                                 f'\t\t\t<ExtendedTooltip name="{name}РасширеннаяПодсказка" id="{uid + 2}"/>\n'
                                 '\t\t</InputField>\n')
                    self.assertEqual(raw, form("<ChildItems>\n" + controls + "\t</ChildItems>\n\t" + attributes))

    def test_basis_follows_configuration_and_list_source(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "Проект"
            data = project(root, extra="<Catalog>Цель</Catalog>")
            dump = Dump(root)
            path = data["path"] + "/Ext/Form.xml"
            raw = (root / path).read_bytes().replace(b"</Attributes>", (
                '<Attribute name="Список"><Type><Type>cfg:DynamicList</Type></Type>'
                '<Settings><MainTable>Document.Другой</MainTable></Settings></Attribute></Attributes>').encode())
            for source in (data["doc"], "Другой"):
                write(root, "Catalogs/Цель.xml", descriptor("Catalog", "Цель", properties=
                      f"<BasedOn><xr:Item>Document.{source}</xr:Item></BasedOn>"))
                layout = dump.form(path, raw)
                self.assertEqual(layout["canCreateBasedOn"], source == data["doc"])
                self.assertEqual(layout["listSources"]["Список"]["canCreateBasedOn"], source == "Другой")

    def test_first_drop_keeps_data_tree_open(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "Проект"
            data = project(root, " ")
            file = root / data["path"] / "Ext/Form.xml"
            file.write_bytes(file.read_bytes().replace(b"<ChildItems> </ChildItems>", b""))
            with reader(root) as url, sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1570, "height": 940})
                    page.goto(url)
                    page.wait_for_selector("#tree .row")
                    page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                    expect(page.locator("#preview .primary").first).to_be_visible()
                    expect(page.locator("#preview").get_by_text("Создать на основании ▾")).to_have_count(0)
                    expand = page.locator("#formData .mainAttribute [data-expand]")
                    expand.click()
                    field = page.locator(f'#formData [data-form-path="{data["main"]}.Date"]')
                    field.drag_to(page.locator('#outline [data-ref="0"]'))
                    page.wait_for_function("!active.previewing && active.dirty")
                    expect(expand).to_have_attribute("aria-expanded", "true")
                    expect(field).to_be_visible()
                finally:
                    browser.close()


class AttributeSelection(unittest.TestCase):
    def open_form(self, count=0):
        root = Path(self.enterContext(TemporaryDirectory())).resolve() / "Проект"
        data = project(root, '<InputField name="Дата" id="1"/>')
        if count:
            owner = root / f'Documents/{data["doc"]}.xml'
            extra = "".join(f"<Attribute><Properties><Name>Поле{i}</Name></Properties></Attribute>" for i in range(count))
            owner.write_bytes(owner.read_bytes().replace(b"<Form>", extra.encode() + b"<Form>"))
        self.file = root / data["path"] / "Ext/Form.xml"
        self.main = data["main"]
        self.table = data["table"]
        self.columns = data["columns"]
        url = self.enterContext(reader(root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1600, "height": 1050})
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
        page.locator("#formData .mainAttribute [data-expand]").click()
        expect(self.row(page, self.table)).to_be_visible()
        self.root = page.locator('#outline [data-ref="0"]')
        self.picked = page.locator("#outline .part.picked")
        return page

    def row(self, page, field):
        return page.locator(f'#formData [data-form-path="{self.main}.{field}"]')

    def test_visible_selection_and_focus(self):
        page = self.open_form()
        picked = page.locator("#formData .picked")
        number, date, mark = (self.row(page, key) for key in ("Number", "Date", "DeletionMark"))
        date.click()
        number.click(modifiers=["ControlOrMeta"])
        expect(picked).to_have_count(2)
        expect(page.locator("#subject")).to_contain_text("Номер")
        date.click(modifiers=["ControlOrMeta"])
        expect(picked).to_have_count(1)
        expect(page.locator("#subject")).to_contain_text("Дата")
        number.click()
        mark.click(modifiers=["Shift"])
        expect(picked).to_have_count(3)
        page.keyboard.press("Shift+ArrowUp")
        expect(picked).to_have_count(2)
        expect(date.locator("[data-field]")).to_be_focused()
        page.keyboard.press("Shift+ArrowDown")
        expect(picked).to_have_count(3)
        page.keyboard.press("ControlOrMeta+a")
        expect(picked).to_have_count(page.locator("#formData [data-field]").count())
        date.click()
        page.locator("#dataFilter").press("ControlOrMeta+a")
        expect(picked).to_have_count(1)
        page.locator("#formData .mainAttribute [data-field]").click(modifiers=["ControlOrMeta"])
        page.locator("#formData .mainAttribute").drag_to(self.root)
        expect(self.picked).to_have_text(["Дата1"])
        expect(page.locator("#status")).to_contain_text(self.main)

    def test_drag_order_marker_and_undo(self):
        page = self.open_form()
        date, number = (self.row(page, key) for key in ("Date", "Number"))
        date.click()
        number.click(modifiers=["ControlOrMeta"])
        date.drag_to(page.locator('#outline [title^="Дата"]'), target_position={"x": 8, "y": 3})
        expect(self.picked).to_have_text(["Номер", "Дата1"])
        self.assertEqual(page.evaluate("active.doc.layout.children.map(n => n.name)"), ["Номер", "Дата1", "Дата"])
        page.evaluate("historyStep(false)")
        self.assertEqual(page.evaluate("active.doc.layout.children.map(n => n.name)"), ["Дата"])
        expect(page.locator("#formData .picked")).to_have_count(2)
        self.row(page, "Posted").drag_to(self.root)
        expect(self.picked).to_have_text(["Проведен"])
        self.assertEqual(page.evaluate("active.doc.layout.children.length"), 2)

    def test_table_columns_and_partial_drop(self):
        page = self.open_form()
        table = self.row(page, self.table)
        table.locator("[data-expand]").click()
        column = self.table + "." + self.columns[0]
        cell = self.row(page, column)
        cell.click()
        self.row(page, "Date").click(modifiers=["ControlOrMeta"])
        cell.drag_to(self.root)
        expect(self.picked).to_have_text(["Дата1"])
        expect(page.locator("#status")).to_contain_text(column)
        table.locator("[data-field]").click()
        cell.click(modifiers=["ControlOrMeta"])
        self.row(page, "Number").click(modifiers=["ControlOrMeta"])
        page.click("#addFormElement")
        expect(self.picked).to_have_text(["Номер", self.table])
        page.evaluate("saveActive()")
        items = xml(self.file.read_bytes()).find("ChildItems")
        self.assertEqual([n.get("name") for n in items], ["Дата", "Дата1", "Номер", self.table])
        self.assertEqual([n.get("name") for n in items.find("Table/ChildItems")], self.columns)
        cell.click()
        self.row(page, self.table + "." + self.columns[1]).click(modifiers=["ControlOrMeta"])
        page.click("#addFormElement")
        expect(self.picked).to_have_text([name + "1" for name in self.columns[:2]])

    def test_large_drag_renders_once(self):
        page = self.open_form(300)
        page.fill("#dataFilter", "Поле")
        first = self.row(page, "Поле0")
        first.click()
        page.keyboard.press("ControlOrMeta+a")
        page.evaluate("""() => {
            const render = window.renderForm;
            window.renders = 0;
            window.renderForm = (...args) => { window.renders++; return render(...args); };
        }""")
        first.drag_to(self.root)
        expect(self.picked).to_have_count(300)
        self.assertEqual(page.evaluate("[renders, active.structure.formSteps.length, active.history.length]"), [1, 1, 1])
