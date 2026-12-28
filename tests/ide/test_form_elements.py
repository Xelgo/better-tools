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
                        page.evaluate("theme => ideTheme.set(theme)", "dark" if command else "light")
                        page.click("#addFormElement")
                        page.select_option("#formElementKinds", "Button")
                        selected = page.locator("#formElementKinds option:checked")
                        for focus in ("#formElementKinds", "#formButtonCommand"):
                            page.focus(focus)
                            expect(selected).to_have_css("-webkit-text-fill-color", "rgb(255, 255, 255)")
                            expect(selected).to_have_css("background-image", re.compile(r"rgb\(23, 104, 183\)"))
                        expect(page.locator("#formButtonCommand")).to_have_value("Команда1" if command else "Команда2")
                        page.fill("#formButtonCommand", command)
                        page.click("#wsApply")
                        expect(page.locator("#wsDialog")).to_be_hidden()
                        shown = page.frame_locator("#preview iframe").locator(f"[data-control='{page.evaluate('active.ref')}']")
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
                    preview = page.frame_locator("#preview iframe")
                    expect(preview.get_by_role("button", name="Записать", exact=True)).to_be_visible()
                    expect(preview.get_by_text("Создать на основании")).to_have_count(0)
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
        self.owner = root / f'Documents/{data["doc"]}.xml'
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

    def test_attribute_arrows_reuse_visible_rows(self):
        page = self.open_form()
        number, date, mark = (self.row(page, key) for key in ("Number", "Date", "DeletionMark"))
        page.wait_for_function("() => !!$('preview').firstElementChild?.drawn && !active.loadingAttributeSources")
        number.locator("[data-field]").click()
        page.evaluate("""() => {
            window.beforeSelection = [$("outline").firstChild, $("formData").firstChild,
                $("preview").firstElementChild.root.firstChild, document.activeElement];
        }""")
        page.keyboard.press("ArrowDown")
        expect(date.locator("[data-field]")).to_be_focused()
        expect(page.locator("#subject")).to_contain_text("Дата")
        page.keyboard.press("Shift+ArrowDown")
        expect(mark.locator("[data-field]")).to_be_focused()
        expect(page.locator("#formData .picked")).to_have_count(2)
        page.keyboard.press("ArrowUp")
        expect(page.locator("#formData .picked")).to_have_count(1)
        expect(date.locator("[data-field]")).to_be_focused()
        self.assertTrue(page.evaluate("beforeSelection.every(el => el.isConnected) && !active.dirty"))
        self.root.click()
        expect(page.locator("#formData .picked")).to_have_count(0)
        expect(self.picked).to_have_count(1)
        number.locator("[data-field]").click()
        expect(self.picked).to_have_count(0)
        expect(page.locator("#formData .picked")).to_have_count(1)

    def test_drag_after_quick_selection(self):
        page = self.open_form()
        page.wait_for_function("!active.loadingAttributeSources")
        number = self.row(page, "Number")
        date = self.row(page, "Date")
        number.locator("[data-field]").click()
        page.evaluate("""() => {
            window.rowsBeforeDrag = [...$("formData").querySelectorAll(".dataRow")];
            for (const key of ["ArrowDown", "ArrowUp"]) {
                document.activeElement.dispatchEvent(new KeyboardEvent("keydown",
                    {key, code: key, shiftKey: key === "ArrowUp", bubbles: true, cancelable: true}));
            }
        }""")
        expect(page.locator("#formData .picked")).to_have_count(2)
        self.assertTrue(page.evaluate("rowsBeforeDrag.every(row => row.isConnected)"))
        date.drag_to(self.root)
        expect(self.picked).to_have_text(["Номер", "Дата1"])
        expect(page.frame_locator("#preview iframe").locator(".controlSelected")).to_have_count(2)

    def test_reused_item_id_gets_new_control(self):
        page = self.open_form()
        self.row(page, "Date").drag_to(self.root)
        expect(self.picked).to_have_text("Дата1")
        ref = self.picked.get_attribute("data-ref")
        preview = page.frame_locator("#preview iframe")
        picked = preview.locator(f'.controlSelected[data-control="{ref}"]')
        expect(picked).to_have_attribute("data-name", "Дата1")
        item_id = picked.get_attribute("data-id")
        self.assertTrue(item_id)
        page.click("#removeFormElement")
        expect(preview.locator(f'[data-control="{ref}"]')).to_have_count(0)
        self.row(page, "Number").drag_to(self.root)
        expect(self.picked).to_have_text("Номер")
        self.assertEqual(self.picked.get_attribute("data-ref"), ref)
        expect(picked).to_have_attribute("data-name", "Номер")
        expect(picked).to_have_attribute("data-id", item_id)
        # Совпадения номера и рамки недостаточно. Движок разрешает выбор сначала по имени.
        self.assertEqual(page.evaluate("""() => {
            const {map} = $("preview").firstElementChild;
            return [map.names.get("Номер"), map.names.has("Дата1"),
                map.ids.get(active.ref), map.controls.get(active.ref)?.every(el => el.isConnected)];
        }"""), [ref, False, item_id, True])
        self.root.click()
        expect(picked).to_have_count(0)
        preview.locator(f'[data-control="{ref}"]').first.click()
        expect(self.picked).to_have_text("Номер")
        expect(page.locator("#subject")).to_contain_text("Номер")
        expect(picked).to_have_attribute("data-name", "Номер")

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
        # Both are marked in the preview as well, also when it is painted again.
        expect(page.frame_locator("#preview iframe").locator(".controlSelected")).to_have_count(2)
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

    def test_additional_column(self):
        page = self.open_form()
        owner = self.owner.read_bytes()
        table = self.row(page, self.table)
        table.drag_to(self.root)
        expect(self.picked).to_have_text(self.table)
        table.click(button="right")
        add = page.locator("#context button").filter(has_text="Добавить колонку реквизита")
        expect(add).to_be_enabled()
        add.click()
        page.fill("#metadataName", self.columns[0].lower())
        page.click("#metadataDone")
        expect(page.locator("#metadataDialog")).to_contain_text("уже занято")
        page.fill("#metadataName", "Уточнение")
        page.click("#metadataDone")
        column = self.row(page, self.table + ".Уточнение")
        column.click()
        page.click("#addFormElement")
        path = self.main + "." + self.table
        expect(page.locator("#newDataPath")).to_have_value(path + ".Уточнение")
        page.click("#wsApply")
        expect(self.picked).to_have_text("Уточнение")
        header = page.frame_locator("#preview iframe").locator("th").last
        expect(header).to_have_text("Уточнение")
        column.click()
        page.click('#palette [data-key="Name"] button')
        page.fill("#formAttributeName", "Подсказка")
        page.click("#wsApply")
        renamed = self.row(page, self.table + ".Подсказка")
        expect(renamed).to_be_visible()
        expect(page.locator("#subject")).to_have_text("Колонка · Подсказка")
        page.wait_for_function("formCoreBridge.reusable(active)")
        expect(header).to_have_text("Уточнение")
        header.scroll_into_view_if_needed()
        expect(header).to_be_in_viewport()
        page.evaluate("saveActive()")
        form = xml(self.file)
        group = form.find("Attributes/Attribute/Columns/AdditionalColumns")
        self.assertEqual(group.get("table"), path)
        self.assertEqual(group.find("Column").attrib, {"name": "Подсказка", "id": "1"})
        self.assertEqual(group.findtext("Column/Type/Type"), "xs:string")
        self.assertIn(path + ".Подсказка", [f.text for f in form.iter("DataPath")])
        renamed.click(button="right")
        expect(page.locator("#context button").filter(has_text="Удалить")).to_be_disabled()
        page.keyboard.press("Escape")
        control = page.locator("#outline .part").get_by_text("Уточнение", exact=True)
        control.click()
        page.click("#removeFormElement")
        expect(control).to_have_count(0)
        renamed.click(button="right")
        page.locator("#context").get_by_text("Удалить", exact=True).click()
        expect(renamed).to_have_count(0)
        page.evaluate("saveActive()")
        self.assertIsNone(xml(self.file).find("Attributes/Attribute/Columns"))
        self.assertEqual(self.owner.read_bytes(), owner)

    def test_large_drag_renders_once(self):
        page = self.open_form(300)
        page.fill("#dataFilter", "Поле")
        first = self.row(page, "Поле0")
        first.click()
        page.keyboard.press("ControlOrMeta+a")
        page.evaluate("""() => {
            const render = window.formCoreBridge.show;
            window.renders = 0;
            window.formCoreBridge.show = (...args) => { window.renders++; return render(...args); };
        }""")
        first.drag_to(self.root)
        expect(self.picked).to_have_count(300)
        self.assertEqual(page.evaluate("[renders, active.structure.formSteps.length, active.history.length]"), [1, 1, 1])
