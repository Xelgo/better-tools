"""Insertions in the form editor preserve the surrounding XML."""

import re
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from check_forms import descriptor, expect, project, reader, sync_playwright, write
from form_elements import attribute_step, place
from metadata import Dump, xml
from properties import inspect_xml, patch_xml

TABLE = """<Table name="Строки" id="50"><DataPath>{path}</DataPath><AutoCommandBar name="СтрокиПанель" id="51"/>
<SearchStringAddition name="СтрокиСтрокаПоиска" id="52"><AdditionSource><Item>Строки</Item><Type>SearchStringRepresentation</Type></AdditionSource></SearchStringAddition>
<ChildItems><ColumnGroup name="Колонки" id="53"><ChildItems><InputField name="Колонка" id="54"/></ChildItems></ColumnGroup></ChildItems></Table>"""
OUTSIDE = """<InputField name="Поле" id="55"/>
<Button name="Добавить" id="56"><Type>UsualButton</Type><CommandName>Form.Item.Строки.StandardCommand.Add</CommandName></Button>
<Button name="Закрыть" id="57"><Type>UsualButton</Type><CommandName>Form.StandardCommand.Close</CommandName></Button>
<CommandBar name="Панель" id="58"><CommandSource>Item.Строки</CommandSource></CommandBar>
<SearchStringAddition name="Поиск" id="59"><AdditionSource><Item>Строки</Item><Type>SearchStringRepresentation</Type></AdditionSource></SearchStringAddition>"""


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

    def test_table_leaves_with_its_columns_and_references(self):
        fields = ("<InputField name=\"Ячейка\"><DataPath>Items.Строки.CurrentData.Товар</DataPath><ChoiceParameterLinks>"
                  "<Link><Name>Отбор</Name><DataPath>Элементы.Строки.ТекущиеДанные.Товар</DataPath></Link>"
                  "<Link><Name>Отбор2</Name><DataPath>Объект.Дата</DataPath></Link></ChoiceParameterLinks></InputField>")
        raw = ("<Form><ChildItems>" + TABLE.format(path="Объект.Строки") + OUTSIDE + fields + "</ChildItems><Commands>"
               "<Command name=\"К\"><AssociatedTableElementId>Строки</AssociatedTableElementId></Command></Commands></Form>").encode()
        refs = {n["name"]: n["id"] for n in inspect_xml(raw)["nodes"]}
        for names in (["Строки"], ["Колонка", "Строки", "Колонки"]):
            with self.subTest(names=names):
                result = patch_xml(raw, {}, {}, [refs[n] for n in names])
                self.assertNotIn("Строки", result.decode())
                self.assertNotIn("Колонка", result.decode())
                form = xml(result)
                self.assertEqual([n.get("name") for n in form.find("ChildItems")],
                                 ["Поле", "Добавить", "Закрыть", "Панель", "Поиск", "Ячейка"])
                self.assertEqual([n.text for n in form.iter("DataPath")], ["Объект.Дата"])
                self.assertEqual(len(form.findall(".//Link")), 1)
                self.assertEqual([n.text for n in form.iter("CommandName")], ["0", "Form.StandardCommand.Close"])
        with self.assertRaisesRegex(ValueError, "только размещённые"):
            patch_xml(raw, {}, {}, [refs["СтрокиСтрокаПоиска"]])

    def test_button_with_command(self):
        raw = b"<Form><Attributes/><Parameters/></Form>"
        for command, stored in (("Заполнить", "Заполнить"), ("заполнить", "Заполнить"), ("Печать", "Печать")):
            raw, name = place(raw, dict(kind="Button", command=command), {})
            self.assertEqual(xml(raw).findtext(f"ChildItems/Button[@name='{name}']/CommandName"), "Form.Command." + stored)
        form = xml(raw)
        self.assertEqual([n.tag for n in form], ["ChildItems", "Attributes", "Commands", "Parameters"])
        self.assertEqual([(c.get("name"), c.get("id")) for c in form.find("Commands")], [("Заполнить", "1"), ("Печать", "2")])
        with self.assertRaisesRegex(ValueError, "только для кнопки"):
            place(raw, dict(kind="InputField", command="Печать"), {})

    def test_editor_removes_table_and_adds_button(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "Проект"
            data = project(root, TABLE.format(path="Нет") + OUTSIDE)
            file = root / data["path"] / "Ext/Form.xml"
            with reader(root) as url, sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1570, "height": 940})
                    page.goto(url)
                    page.wait_for_selector("#tree .row")
                    page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
                    remove = page.locator("#removeFormElement")

                    def part(name):
                        return page.locator("#outline .part").get_by_text(name, exact=True)

                    part("СтрокиСтрокаПоиска").click()
                    expect(remove).to_be_disabled()
                    expect(remove).to_have_attribute("title", re.compile('часть элемента "Строки".*Положение строки поиска'))
                    part("Строки").click()
                    expect(remove).to_be_enabled()
                    part("Колонка").click(modifiers=["ControlOrMeta"])
                    part("Поле").click(modifiers=["ControlOrMeta"])
                    remove.click()
                    for name in ("Строки", "Колонка", "Поле"):
                        expect(part(name)).to_have_count(0)
                    page.click("#undoDraft")
                    for name in ("Строки", "Колонка", "Поле", "СтрокиСтрокаПоиска"):
                        expect(part(name)).to_be_visible()
                    self.assertFalse(page.evaluate("active.dirty"))
                    page.click("#redoDraft")
                    expect(part("Строки")).to_have_count(0)

                    page.locator('#outline [data-ref="0"]').click()
                    for command in ("Команда1", ""):
                        page.click("#addFormElement")
                        page.select_option("#formElementKinds", "Button")
                        expect(page.locator("#formButtonCommand")).to_have_value("Команда1" if command else "Команда2")
                        page.fill("#formButtonCommand", command)
                        page.click("#wsApply")
                        expect(page.locator("#wsDialog")).to_be_hidden()
                        shown = page.locator(f"#preview [data-control='{page.evaluate('active.ref')}']")
                        (expect(shown).not_to_have_class if command else expect(shown).to_have_class)(re.compile("noCommand"))
                    page.evaluate("saveActive()")
                    page.wait_for_function("!active.dirty && !active.saving")
                    form = xml(file.read_bytes())
                    self.assertNotIn("Строки", [n.get("name") for n in form.iter()])
                    self.assertEqual([n.text for n in form.findall("ChildItems/Button/CommandName")][-2:],
                                     ["Form.Command.Команда1", "0"])
                    self.assertIsNotNone(form.find("Commands/Command[@name='Команда1']"))
                finally:
                    browser.close()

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
