"""Structured edits of dynamic lists via the same form reader in both clients."""

import os
from unittest import mock

from test_mcp_modules import McpArea
from test_mcp_form_rename import files
from check_forms import expect, name, project, reader, sync_playwright
from metadata import Dump, Support, xml
from form_elements import project as project_form
from managed_forms import list_settings

TOOL = "form_dynamic_list"
SNAPSHOT = "get_form_layout_snapshot"
PROPERTIES = "form_element_properties"


class ListEditor(McpArea):
    def setUp(self):
        super().setUp()
        self.root = self.folder / name()
        self.data = data = project(self.root)
        self.form = f"Document.{data['doc']}.Form.{data['form']}"
        self.rel = data["path"] + "/Ext/Form.xml"
        self.file = self.root / self.rel
        self.table = "Document." + data["doc"]
        self.list_name = name()

    def request(self, tool, **params):
        result = self.ask(tool, self.root.name, formPath=self.form, **params)
        self.assertNotIn("error", result)
        self.assertNotIn("refused", result)
        return result

    def fixture(self, content):
        body = list_settings(self.table, content)
        attr = f'<Attribute xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" name="{self.list_name}" id="2"><Type><Type>cfg:DynamicList</Type></Type>{body}</Attribute>'
        raw = self.file.read_bytes().replace(b"</Attributes>", attr.encode() + b"</Attributes>")
        self.file.write_bytes(raw)
        return raw

    def edit(self, raw, **options):
        step = dict(dynamicList=dict(name=self.list_name, **options))
        return project_form(Dump(self.root), self.rel, raw, dict(formSteps=[step]), None, Support(), 2)[0]

    def test_unknown_xml_and_independent_sections(self):
        keep = '<filter custom="1"><!-- x --><item a="&amp;"/></filter>\n<extra x="y" />'
        marker = '<userSettingID>42</userSettingID>'
        raw = self.fixture(f'<ListSettings>{keep}<order>{marker}</order></ListSettings>')
        for line in (b"\n", b"\r\n"):
            original = raw.replace(b"\r\n", b"\n").replace(b"\n", line)
            patch = dict(order=[dict(field="Date", direction="Desc")])
            saved = self.edit(original, sections=patch)
            self.assertIn(keep.encode().replace(b"\n", line), saved)
            self.assertIn(marker.encode(), saved)
            order = xml(saved).find(".//ListSettings/order")
            self.assertEqual(order.findtext("item/field"), "Date")
            self.assertEqual(order.findtext("item/orderType"), "Desc")
            self.assertEqual(saved, self.edit(saved, sections=patch))
            with self.assertRaises(ValueError):
                self.edit(saved, sections=dict(filter=[]))
            with self.assertRaises(ValueError):
                self.edit(saved, sections=dict(order=[dict(field="Date", direction="wrong")]))
            self.assertEqual(self.edit(saved, sections=dict(order=[])).count(marker.encode()), 1)

    def test_list_tool_and_table_palette(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        args = dict(name=self.list_name, revision=state["revision"])
        nested = self.list_name + ".Ref.Number"
        result = self.request(TOOL, **args, create=True, settings=dict(table=self.table, autoSave=False),
                              sections=dict(order=[dict(field="Date", direction="Desc")], always=[nested]))
        before = files(self.root)
        self.assertIn("error", self.ask(TOOL, self.root.name, formPath=self.form, **args, settings=dict(read=False)))
        self.assertEqual(before, files(self.root))
        state = self.request(SNAPSHOT)
        self.assertEqual(state["revision"], result["revision"])
        self.assertNotIn(nested, state["dataPaths"])
        state = self.request(SNAPSHOT, listReference=self.list_name + ".Ref")
        self.assertEqual(state["dataPaths"][nested]["table"], self.list_name)
        self.assertEqual(state["dataPaths"][self.list_name + ".DefaultPicture"]["kind"], "PictureField")
        self.assertIn(self.list_name + ".Ref.DataVersion", state["dataPaths"])
        info = self.request(TOOL, name=self.list_name)
        self.assertEqual(info["settings"]["keyType"], "Auto")
        self.assertFalse(info["settings"]["autoSave"])
        self.assertEqual(info["sections"]["always"], [nested])
        self.assertEqual(info["sections"]["order"][0]["direction"], "Desc")
        table = name()
        self.request("add_form_element", revision=state["revision"], dataPath=self.list_name, name=table)
        state = self.request(SNAPSHOT)
        item = next(i for i in state["children"] if i["name"] == table)
        self.assertNotIn(nested, [i.get("data") for i in item["children"]])
        args = dict(refs=[item["ref"]], revision=state["revision"])
        palette = self.request(PROPERTIES, **args)
        props = {p["key"]: p for p in palette["properties"]}
        for command in ("ListSettings", "SetDateInterval", "Post", "UndoPosting"):
            self.assertIn(command, props["CommandSet"]["choices"])
        self.assertFalse(props["AutoRefresh"]["readOnly"])
        self.assertEqual(props["RowsPicture"]["kind"], "picture")
        self.assertFalse(props["RowPictureDataPath"]["readOnly"])
        self.assertFalse(props["UserSettingsGroup"]["readOnly"])
        self.assertNotIn("ViewMode", props)
        result = self.request(PROPERTIES, **args, changes=[dict(name="RowsPicture", value="StdPicture.Print")])
        state = self.request(SNAPSHOT)
        item = next(i for i in state["children"] if i["name"] == table)
        result = self.request(PROPERTIES, refs=[item["ref"]], revision=result["revision"],
                              changes=[dict(name="CommandSet", value=["Refresh"])])
        self.request("add_form_element", revision=result["revision"], parent=table, dataPath=nested)
        state = self.request(SNAPSHOT)
        item = next(i for i in state["children"] if i["name"] == table)
        column = next(i for i in item["children"] if i.get("data") == nested)
        self.assertNotIn(nested, state["dataPaths"])
        props = self.request(PROPERTIES, revision=state["revision"], refs=[column["ref"]])
        kinds = next(p for p in props["properties"] if p["key"] == "ElementKind")
        self.assertIn("InputField", kinds["choices"])
        self.assertFalse(kinds["readOnly"])
        changed = self.request(PROPERTIES, revision=state["revision"], refs=[column["ref"]],
                               changes=[dict(name="ElementKind", value="InputField")])
        self.assertEqual(xml(self.file).findtext(f".//Table[@name='{table}']//InputField/DataPath"), nested)
        changed = self.request(PROPERTIES, revision=changed["revision"], refs=[column["ref"]],
                               changes=[dict(name="ElementKind", value="LabelField")])
        self.request(PROPERTIES, revision=changed["revision"], refs=[column["ref"]],
                     changes=[dict(name="HeaderPicture", value="StdPicture.Print"), dict(name="CellHyperlink", value=True)])
        element = xml(self.file).find(f".//Table[@name='{table}']")
        self.assertEqual(element.findtext("RowsPicture/Ref"), "StdPicture.Print")
        self.assertEqual(element.findtext(".//HeaderPicture/Ref"), "StdPicture.Print")
        self.assertEqual(element.findtext(".//CellHyperlink"), "true")
        self.assertEqual(element.findtext("CommandSet/ExcludedCommand"), "Refresh")
        self.assertIn(nested, [p.text for p in element.iter("DataPath")])
        self.assertEqual(element.findtext("RowPictureDataPath"), self.list_name + ".DefaultPicture")
        self.assertEqual(element.findtext("Period/variant"), "Custom")
        self.assertEqual(element.findtext("AutoRefreshPeriod"), "60")
        self.assertFalse((self.root / ".metadata").exists())

    def test_table_commands_follow_source(self):
        from form_elements import command_options

        def choices(table, posting=False):
            return command_options("Table", "rows", {"rows": dict(dynamicList=True, mainTable=table, posting=posting)})

        self.assertIn("SetDateInterval", choices(self.table))
        self.assertNotIn("Post", choices(self.table))
        self.assertNotIn("UndoPosting", choices(self.table))
        self.assertNotIn("SetDateInterval", choices("Catalog.Товары"))
        self.assertNotIn("Create", choices(""))

    def test_new_list_settings_and_partial_changes(self):
        self.attach("configuration", self.root)
        args = dict(name=self.list_name, revision=self.request(SNAPSHOT)["revision"])
        self.request(TOOL, **args, create=True, settings=dict(table=self.table, autoSave=False))
        state = self.request(TOOL, name=self.list_name)
        flags = dict(filter=True, order=True, appearance=True, groups=True)
        self.assertEqual(state["userSettings"], flags)
        before = self.file.read_bytes()
        self.assertEqual(before.count(b"</dcsset:userSettingID>"), 3)
        self.assertIn(b"<dcsset:itemsViewMode>Normal</dcsset:itemsViewMode>", before)
        args["revision"] = state["revision"]
        self.request(TOOL, **args, userSettings=dict(order=False, groups=False),
                     sections=dict(order=[dict(field="Date", direction="Desc")]))
        state = self.request(TOOL, name=self.list_name)
        self.assertEqual(state["userSettings"], dict(flags, order=False, groups=False))
        self.assertEqual(state["sections"]["order"][0]["direction"], "Desc")
        self.request(TOOL, name=self.list_name, revision=state["revision"], userSettings=flags)
        self.assertEqual(self.request(TOOL, name=self.list_name)["userSettings"], flags)
        self.assertEqual(self.file.read_bytes().count(b"</dcsset:userSettingID>"), 3)

    def test_existing_user_settings_and_dialog(self):
        marker = '<userSettingID>7a0b813e-759e-47ba-9d77-fa495726bdff</userSettingID>'
        raw = self.fixture(f'<ListSettings><order>{marker}</order><!--keep--></ListSettings>')
        self.assertEqual(self.edit(raw, userSettings=dict(order=True, filter=False)), raw)
        changed = self.edit(raw, sections=dict(order=[dict(field="Date", direction="Asc")]))
        self.assertIn(marker.encode(), changed)
        self.assertNotIn(b"itemsUserSettingID", changed)
        page = self.dialog()
        page.click('[data-list-tab="order"]')
        toggle = page.get_by_label("Включать в пользовательские настройки", exact=True)
        expect(toggle).to_be_checked()
        page.click('[data-list-tab="groups"]')
        expect(toggle).not_to_be_checked()
        toggle.check()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.evaluate("saveActive()")
        self.assertEqual(xml(self.file).findtext(".//ListSettings/itemsUserSettingID"), "911b6018-f537-43e8-a417-da56b22f9aec")
        self.assertIn(f'<order>{marker}</order><!--keep-->'.encode(), self.file.read_bytes())

    def test_query_sections_and_groups(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        condition = dict(field="Ключ", comparison="Greater", type="xs:decimal", value="0")
        rule = dict(group="OrGroup", use=False, items=[dict(condition, use=False), dict(condition, comparison="Filled", type="", value="")])
        params = dict(name="Порог", type="xs:decimal", value="1")
        settings = dict(manual=True, query="ВЫБРАТЬ &Порог КАК Ключ", keyType="FieldValue", keys=["Ключ"],
                        autoFill=True, getInvisible=False)
        sections = dict(fields=[dict(path="Ключ", field="Ключ")],
                        calculated=[dict(name="Итог", expression="Ключ + 1")],
                        parameters=[params], dataParameters=[dict(params, value="2")],
                        filter=[rule], order=[dict(field="Ключ", direction="Desc", use=False)],
                        appearance=[dict(field="", parameter="ЦветТекста", value="#FFCC00", filter=[rule], use=False)],
                        groups=[dict(field="Ключ")], always=[self.list_name + ".Ключ"])
        state = self.request(TOOL, name=self.list_name, create=True, revision=state["revision"],
                             settings=settings, sections=sections)
        info = self.request(TOOL, name=self.list_name)
        self.assertEqual(info["sections"], dict(sections, functionalOptions=[]))
        self.assertFalse(info["settings"]["read"])
        self.assertEqual(info["settings"]["keys"], ["Ключ"])
        raw = self.file.read_bytes()
        settings_node = xml(raw).find(f".//Attribute[@name='{self.list_name}']/Settings/ListSettings")
        self.assertEqual([child.tag for child in settings_node],
                         ["filter", "dataParameters", "order", "conditionalAppearance", "item", "itemsViewMode", "itemsUserSettingID"])
        failed = self.ask(TOOL, self.root.name, formPath=self.form, name=self.list_name,
                          revision=state["revision"], settings=dict(autoFill=False))
        self.assertIn("error", failed)
        self.assertEqual(raw, self.file.read_bytes())
        failed = self.ask(TOOL, self.root.name, formPath=self.form, name=self.list_name,
                          revision=state["revision"], settings=dict(keyType="RowNumber"))
        self.assertIn("error", failed)
        self.assertEqual(raw, self.file.read_bytes())
        for patch in (dict(parameters=[dict(params, value="строка")]), dict(filter=[dict(rule, items=[])]),
                      dict(dataParameters=[dict(params, type="xs:dateTime", value="2026-02-29T00:00:00")]),
                      dict(always=["Чужая.Ключ"]), dict(fields=[*sections["fields"], *sections["fields"]])):
            failed = self.ask(TOOL, self.root.name, formPath=self.form, name=self.list_name,
                              revision=state["revision"], sections=patch)
            self.assertTrue("error" in failed or "refused" in failed)
            self.assertEqual(raw, self.file.read_bytes())

    def test_explicit_query_fields_are_not_column_paths(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        settings = dict(manual=True, query="ВЫБРАТЬ 1 КАК Код", keyType="RowNumber", autoFill=False)
        fields = [dict(path="Код", field="Код")]
        state = self.request(TOOL, name=self.list_name, create=True, revision=state["revision"],
                             settings=settings, sections=dict(fields=fields))
        info = self.request(TOOL, name=self.list_name)
        self.assertEqual(info["sections"]["fields"], fields)
        failed = self.ask(TOOL, self.root.name, formPath=self.form, name=self.list_name,
                          revision=state["revision"], sections=dict(groups=[dict(field="Код")]))
        self.assertIn("error", failed)
        self.assertNotIn(self.list_name + ".Код", self.request(SNAPSHOT)["dataPaths"])
        state = self.request(TOOL, name=self.list_name, revision=state["revision"], settings=dict(autoFill=True))
        self.assertIn(self.list_name + ".Код", self.request(SNAPSHOT)["dataPaths"])
        state = self.request("add_form_element", revision=state["revision"], name=name(), dataPath=self.list_name)
        original = self.file.read_bytes()
        invalid = self.ask(TOOL, self.root.name, formPath=self.form, name=self.list_name,
                           revision=state["revision"], settings=dict(autoFill=False))
        self.assertIn("error", invalid)
        self.assertEqual(original, self.file.read_bytes())

    def test_list_settings_tables(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        prefix = self.list_name
        state = self.request(TOOL, name=prefix, create=True, revision=state["revision"],
                             settings=dict(manual=True, query="ВЫБРАТЬ &Цена КАК Стоимость", keyType="RowNumber"),
                             sections=dict(parameters=[dict(name="Цена", type="xs:decimal", value="5")]))
        snapshot = self.request(SNAPSHOT)
        column = prefix + ".DataParameters.Цена"
        self.assertEqual(snapshot["dataPaths"][column]["dataType"], "Число")
        state = self.request("add_form_element", revision=state["revision"], name=name(), dataPath=prefix, columns=[column])
        for part in ("Filter", "Group", "Order", "Parameters", "ConditionalAppearance"):
            path = prefix + "." + part
            self.assertEqual(snapshot["dataPaths"][path]["kind"], "Table")
            table = name()
            state = self.request("add_form_element", revision=state["revision"], name=table, dataPath=path)
            saved = xml(self.file).find(f".//Table[@name='{table}']")
            self.assertEqual(saved.findtext("DataPath"), path)
            self.assertEqual(saved.findtext("Autofill"), "true")
            self.assertEqual(saved.findtext("Representation"), "Tree" if part in ("Parameters", "Filter") else "List")
            self.assertIsNone(saved.find("RowPictureDataPath"))
            field = name()
            state = self.request("add_form_element", revision=state["revision"], name=field, dataPath=path, kind="InputField")
            saved = xml(self.file).find(f".//InputField[@name='{field}']")
            self.assertEqual(saved.findtext("DataPath"), path)
            self.assertEqual(saved.findtext("ExtendedEditMultipleValues"), "true")
        self.assertIn(column, [e.text for e in xml(self.file).iter("DataPath")])

    def test_add_columns_together(self):
        self.fixture("<ListSettings/>")
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        group, table = name(), name()
        state = self.request("add_form_element", revision=state["revision"], dataPath=self.list_name, name=table, columns=[])
        state = self.request("add_form_element", revision=state["revision"], kind="ColumnGroup", parent=table, name=group)
        args = dict(parent=group, revision=state["revision"])
        columns = [self.list_name + suffix for suffix in (".Ref.Number", ".Date")]
        before = self.file.read_bytes()
        for invalid in ([], [*columns, "Чужой.Номер"], columns * 2):
            failed = self.ask("add_form_element", self.root.name, formPath=self.form, **args, columns=invalid)
            self.assertTrue("error" in failed or "refused" in failed)
            self.assertEqual(before, self.file.read_bytes())
        added = self.request("add_form_element", **args, columns=columns)
        self.assertEqual(len(added["names"]), len(columns))
        saved = xml(self.file).find(f".//ColumnGroup[@name='{group}']")
        self.assertEqual([p.text for p in saved.iter("DataPath")], columns)

    def test_independent_group_choices(self):
        from form_field_values import list_groups

        first, second, group = name(), name(), name()
        attrs = "".join(f'<Attribute name="{key}"><Type><Type>cfg:DynamicList</Type></Type></Attribute>'
                        for key in (first, second))
        root = xml(f'<Form><Attributes>{attrs}</Attributes><ChildItems><UsualGroup name="{group}"/></ChildItems></Form>'.encode())
        choices = list_groups(root)
        choices[first].pop(group)
        self.assertEqual(choices[second][group], group)

    def test_user_settings_group(self):
        self.fixture("<ListSettings/>")
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        group, table = name(), name()
        for options in (dict(name=group, kind="UsualGroup"), dict(name=table, dataPath=self.list_name, columns=[])):
            state = self.request("add_form_element", revision=state["revision"], **options)
        state = self.request(SNAPSHOT)
        item = next(i for i in state["children"] if i["name"] == table)
        args = dict(refs=[item["ref"]], revision=state["revision"])
        palette = self.request(PROPERTIES, **args)
        prop = next(p for p in palette["properties"] if p["key"] == "UserSettingsGroup")
        self.assertIn(group, prop["choices"])
        before = self.file.read_bytes()
        invalid = self.ask(PROPERTIES, self.root.name, formPath=self.form, **args,
                           changes=[dict(name="UserSettingsGroup", value=table)])
        self.assertTrue("error" in invalid or "refused" in invalid)
        self.assertEqual(before, self.file.read_bytes())
        self.request(PROPERTIES, **args, changes=[dict(name="UserSettingsGroup", value=group)])
        saved = xml(self.file).find(f".//Table[@name='{table}']")
        self.assertEqual(saved.findtext("UserSettingsGroup"), group)
        tags = [child.tag for child in saved]
        self.assertLess(tags.index("UserSettingsGroup"), tags.index("AllowGettingCurrentRowURL"))

    def test_add_from_attribute_menu(self):
        self.list_name = "Список"
        original = self.fixture("<ListSettings/>")
        page = self.open_editor()
        errors = []
        self.addCleanup(self.assertEqual, errors, [])
        page.on("pageerror", lambda error: errors.append(str(error)))
        row = page.locator('#formData [data-form-path="Список"] [data-field]').first

        def create():
            row.click(button="right")
            expect(page.locator("#context")).to_contain_text("Добавить реквизит")
            page.get_by_role("button", name="Добавить динамический список…", exact=True).click()
            expect(page.locator("#listName")).to_have_value("Список1")

        row.wait_for()
        page.evaluate("window.wasSupported = active.support; active.support = 0; paintDocument(active)")
        page.locator('#formData [data-unavailable="Список"] [data-field]').click(button="right", timeout=3500)
        expect(page.get_by_role("button", name="Добавить динамический список…", exact=True)).to_be_disabled()
        page.click("#dataFilter", timeout=3500)
        page.evaluate("active.support = window.wasSupported; paintDocument(active)")
        create()
        page.click('[data-list-tab="order"]')
        page.click("#wsApply")
        expect(page.locator("#listTable")).to_be_visible()
        self.assertFalse(page.evaluate("active.dirty"))
        page.select_option("#listTable", self.table)
        page.click("#wsCancel")
        self.assertFalse(page.evaluate("active.dirty"))
        create()
        page.fill("#listName", "список")
        page.select_option("#listTable", self.table)
        page.click("#wsApply")
        expect(page.locator("#wsError")).not_to_be_empty()
        self.assertFalse(page.evaluate("active.dirty"))
        page.fill("#listName", "Заказы")
        page.click('[data-list-tab="order"]')
        page.click("#listAddRow")
        page.fill("#listRows input:not(.listUse)", "Date")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        added = page.locator('#formData [data-form-path="Заказы"]')
        expect(added).to_be_visible()
        self.assertEqual(self.file.read_bytes(), original)
        page.click("#undoDraft")
        expect(added).to_have_count(0)
        self.assertFalse(page.evaluate("active.dirty"))
        page.click("#redoDraft")
        expect(added).to_be_visible()
        page.evaluate("saveActive()")
        page.wait_for_function("!active.saving && !active.dirty")
        attr = xml(self.file).find("./Attributes/Attribute[@name='Заказы']")
        self.assertEqual(attr.findtext("Type/Type"), "cfg:DynamicList")
        self.assertEqual(attr.findtext("Settings/MainTable"), self.table)
        self.assertEqual(attr.findtext("Settings/ListSettings/order/item/field"), "Date")
        self.assertIsNotNone(xml(self.file).find("./Attributes/Attribute[@name='Список']"))

    def test_add_query_from_attribute_menu(self):
        page = self.open_editor()
        page.locator("#formData [data-field]").first.click(button="right")
        page.get_by_role("button", name="Добавить динамический список…", exact=True).click()
        page.fill("#listName", self.list_name)
        page.check("#listManual")
        page.fill("#listQuery", "ВЫБРАТЬ 1 КАК Номер")
        page.select_option("#listKeyType", "FieldValue")
        page.fill("#listKeys", "Номер")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.evaluate("saveActive()")
        page.wait_for_function("!active.saving && !active.dirty")
        attr = xml(self.file).find(f"./Attributes/Attribute[@name='{self.list_name}']")
        self.assertEqual(attr.findtext("Settings/ManualQuery"), "true")
        self.assertEqual(attr.findtext("Settings/DynamicDataRead"), "false")
        self.assertEqual(attr.findtext("Settings/QueryText"), "ВЫБРАТЬ 1 КАК Номер")
        self.assertEqual(attr.findtext("Settings/KeyField"), "Номер")

    def test_create_query_from_ui_in_english(self):
        self.fixture("<ListSettings/>")
        self.list_name = name()
        with mock.patch.dict(os.environ, ONEC_SYSTEM_LANGUAGE="en"):
            url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(locale="en", color_scheme="dark", viewport={"width": 1380, "height": 850})
        errors = []
        self.addCleanup(self.assertEqual, errors, [])
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("ideTheme.set('dark')")
        page.evaluate("path => window.openReference(path)", self.data["path"] + ".xml")
        page.wait_for_function("active?.ready && active.mode === 'form'")
        page.click("#addFormAttribute")
        page.fill("#metadataName", self.list_name)
        page.check('#metadataTypes input[value="DynamicList"]')
        page.click("#metadataDone")
        row = page.locator(f'#formData [data-form-path="{self.list_name}"] [data-field]')
        expect(page.locator("#metadataDialog")).to_be_hidden()
        page.wait_for_function("name => !active.previewing && active.doc.layout.listSources[name]", arg=self.list_name)
        row.click()
        page.locator('#palette [data-key="Settings"] button').click()
        expect(page.locator("#listTabs")).to_contain_text("Filter")
        page.check("#listManual")
        expect(page.locator("#listRead")).to_be_disabled()
        page.select_option("#listKeyType", "FieldValue")
        page.fill("#listKeys", "Item")
        page.fill("#listQuery", "SELECT &LimitValue AS Item")
        page.click('[data-list-tab="parameters"]')
        page.click("#listAddRow")
        page.locator("#listRows input").first.fill("LimitValue")
        page.locator("#listRows input").last.fill("a & b")
        page.click('[data-list-tab="appearance"]')
        page.click("#listAddRow")
        page.locator("#listRows input:not(.listUse)").first.fill("Item")
        page.locator("#listRows input").last.fill("#FFCC00")
        page.locator("#listRows button").first.click()
        page.locator("#listRows .nested input:not(.listUse)").first.fill("Item")
        page.locator("#listRows .nested input").last.fill("x")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        flag = page.locator(f'[data-always="{self.list_name}.Item"]')
        if not flag.count():
            page.locator(f'[data-expand="{self.list_name}"]').click()
        page.locator(f'[data-expand="{self.list_name}.DataParameters"]').click()
        expect(page.locator(f'[data-form-path="{self.list_name}.DataParameters.LimitValue"]')).to_be_visible()
        expect(page.locator(f'[data-form-path="{self.list_name}.Filter"]')).to_contain_text("Filter")
        flag.click()
        page.wait_for_function("path => !active.previewing && active.doc.layout.always.includes(path)",
                               arg=self.list_name + ".Item")
        page.evaluate("saveActive()")
        page.wait_for_function("!active.saving && !active.dirty")
        attr = xml(self.file).find(f"./Attributes/Attribute[@name='{self.list_name}']")
        self.assertEqual(attr.findtext("UseAlways/Field"), self.list_name + ".Item")
        self.assertEqual(len(attr.findall("Settings/ListSettings/*/userSettingID")), 3)
        self.assertEqual(attr.findtext("Settings/ListSettings/itemsViewMode"), "Normal")
        self.assertEqual(attr.findtext("Settings/KeyType"), "FieldValue")
        self.assertEqual(attr.findtext("Settings/Parameter/value"), "a & b")
        self.assertEqual(attr.findtext("Settings/ListSettings/conditionalAppearance/item/filter/item/right"), "x")
        self.assertEqual(attr.findtext("Settings/ListSettings/conditionalAppearance/item/appearance/item/value"), "#FFCC00")

    def test_dialog_and_nested_path(self):
        original = self.fixture("<ListSettings/>")
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1510, "height": 960})
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.data["path"] + ".xml")
        row = page.locator(f'#formData [data-form-path="{self.list_name}"] [data-field]')
        row.dblclick()
        page.locator("#listAutoSave").uncheck(timeout=3500)
        page.click('[data-list-tab="order"]')
        page.click("#listAddRow")
        page.fill("#listRows input:not(.listUse)", "Date")
        page.uncheck("#listRows .listUse")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).not_to_be_visible()
        row.dblclick()
        page.click('[data-list-tab="order"]')
        expect(page.locator("#listRows .listUse")).not_to_be_checked()
        page.click("#wsCancel")
        nested = self.list_name + ".Ref.Number"
        self.assertFalse(page.evaluate("path => Object.hasOwn(active.doc.formPaths, path)", nested))
        page.locator(f'[data-expand="{self.list_name}.Ref"]').click()
        expect(page.locator(f'[data-form-path="{self.list_name}.Ref.Number"]')).to_be_visible()
        self.assertEqual(original, self.file.read_bytes())
        page.click("#undoDraft")
        row.dblclick()
        expect(page.locator("#listAutoSave")).to_be_checked()
        page.click("#wsCancel")
        row.click()
        page.click("#addFormElement")
        panel = page.locator("#newListColumns")
        expect(panel).to_be_visible()
        panel.locator(":scope > summary").click()
        panel.locator("button").last.click()
        panel.locator(f'[data-list-reference="{self.list_name}.Ref"] summary').click()
        panel.locator(f'input[value="{nested}"]').check()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.wait_for_function("""path => active.doc.nodes.some(n => n.props.some(
            p => p.key === 'DataPath' && p.value === path))""", arg=nested)
        self.assertEqual(original, self.file.read_bytes())

    def source_fixture(self, settings, always=""):
        raw = self.fixture("<ListSettings/>")
        body = f'<Settings xsi:type="DynamicList">{settings}<ListSettings/></Settings>'
        if always:
            body = f"<UseAlways><Field>{always}</Field></UseAlways>" + body
        raw = raw.replace(list_settings(self.table, "<ListSettings/>").encode(), body.encode())
        self.file.write_bytes(raw)
        return raw

    def open_editor(self):
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1510, "height": 960})
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.data["path"] + ".xml")
        return page

    def dialog(self):
        page = self.open_editor()
        page.locator(f'#formData [data-form-path="{self.list_name}"] [data-field]').dblclick()
        return page

    def titled_field(self):
        field = ('<Field xmlns:dcssch="http://v8.1c.ru/8.1/data-composition-system/schema" xsi:type="dcssch:DataSetFieldField">'
                 '<dcssch:dataPath>Date</dcssch:dataPath><dcssch:field>Date</dcssch:field>'
                 '<dcssch:title xsi:type="v8:LocalStringType"><v8:item><v8:lang>ru</v8:lang>'
                 '<v8:content>Дата регистрации</v8:content></v8:item></dcssch:title></Field>')
        return self.fixture(field + "<ListSettings/>"), field.encode()

    def test_mcp_protects_fields_with_titles(self):
        original, field = self.titled_field()
        self.attach("configuration", self.root)
        state = self.request(TOOL, name=self.list_name)
        self.assertIsNone(state["sections"]["fields"])
        self.assertEqual(state["sections"]["order"], [])
        for fields in ([], [dict(path="Date", field="Date")]):
            result = self.ask(TOOL, self.root.name, formPath=self.form, name=self.list_name,
                              revision=state["revision"], sections=dict(fields=fields))
            self.assertIn("error", result)
            self.assertEqual(self.file.read_bytes(), original)
        self.request(TOOL, name=self.list_name, revision=state["revision"],
                     sections=dict(order=[dict(field="Date", direction="Desc")]))
        sections = self.request(TOOL, name=self.list_name)["sections"]
        self.assertIsNone(sections["fields"])
        self.assertEqual(sections["order"][0]["direction"], "Desc")
        self.assertIn(field, self.file.read_bytes())

    def test_dialog_protects_fields_with_titles(self):
        _, field = self.titled_field()
        page = self.dialog()
        page.click('[data-list-tab="fields"]')
        expect(page.locator("#listRows")).to_contain_text("Раздел содержит сложные настройки")
        expect(page.locator("#listAddRow")).to_be_hidden()
        expect(page.get_by_text("Добавить текущие поля", exact=True)).to_be_hidden()
        page.click('[data-list-tab="order"]')
        page.click("#listAddRow")
        page.fill("#listRows input:not(.listUse)", "Date")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(page.evaluate("Object.keys(active.structure.formSteps.at(-1).dynamicList.sections)"), ["order"])
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertIn(field, self.file.read_bytes())
        self.assertEqual(xml(self.file).findtext(".//ListSettings/order/item/field"), "Date")

    def test_reference_snapshot_and_revision(self):
        from check_forms import descriptor, write
        from xml.etree import ElementTree

        target = name()
        path = f"Catalogs/{target}.xml"
        write(self.root, path, descriptor("Catalog", target))
        attrs = "".join(f"<Attribute><Properties><Name>{k}</Name><Type><Type>cfg:CatalogRef.{target}</Type></Type>"
                        "</Properties></Attribute>" for k in ("Первый", "Второй"))
        file = self.root / f"Documents/{self.data['doc']}.xml"
        file.write_bytes(file.read_bytes().replace(b"<ChildObjects>", b"<ChildObjects>" + attrs.encode(), 1))
        original = self.fixture("<ListSettings/>")
        self.attach("configuration", self.root)
        first, second = (self.list_name + "." + k for k in ("Первый", "Второй"))
        with mock.patch.object(ElementTree, "parse", wraps=ElementTree.parse) as parse:
            def reads():
                return sum(str(c.args[0]) == str(self.root / path) for c in parse.call_args_list)

            direct = self.request(SNAPSHOT)["dataPaths"]
            self.assertIn(first, direct)
            self.assertNotIn(first + ".Description", direct)
            self.assertEqual(reads(), 0)
            children = self.request(SNAPSHOT, listReference=first)["dataPaths"]
            self.assertIn(first + ".Description", children)
            self.assertNotIn(second + ".Description", children)
            self.assertIn(second + ".Code", self.request(SNAPSHOT, listReference=second)["dataPaths"])
            self.assertEqual(reads(), 1)
            extra = "<Attribute><Properties><Name>Цвет</Name></Properties></Attribute>"
            write(self.root, path, descriptor("Catalog", target, extra))
            self.assertIn(first + ".Цвет", self.request(SNAPSHOT, listReference=first)["dataPaths"])
            self.assertEqual(reads(), 2)
        self.assertEqual(original, self.file.read_bytes())

    def test_always_checks_only_added_paths(self):
        unknown = self.list_name + ".ОбщееПоле"
        raw = self.source_fixture(f"<MainTable>{self.table}</MainTable>", unknown)
        new = self.list_name + ".Date"
        saved = self.edit(raw, sections=dict(always=[unknown, new]))
        self.assertEqual([e.text for e in xml(saved).iterfind(".//UseAlways/Field")], [unknown, new])
        with self.assertRaisesRegex(ValueError, "Колонка"):
            self.edit(saved, sections=dict(always=[unknown, self.list_name + ".Чужое"]))
        self.assertEqual(self.file.read_bytes(), raw)

    def manual_source(self, *, off=False, keyed=False):
        return (("<AutoFillAvailableFields>false</AutoFillAvailableFields>" if off else "") +
                "<ManualQuery>true</ManualQuery><QueryText>ВЫБРАТЬ Т.Дата КАК Дата "
                "{ВЫБРАТЬ Дата} ИЗ Документ." + self.data["doc"] + " КАК Т</QueryText>" +
                ("<KeyType>FieldValue</KeyType><KeyField>Дата</KeyField>" if keyed else ""))

    def test_off_is_unchecked(self):
        raw = self.source_fixture(self.manual_source(off=True), self.list_name + ".Дата")
        state = self.edit(raw, sections=dict(order=[]))
        self.assertEqual(state, raw)
        self.attach("configuration", self.root)
        item = self.request(SNAPSHOT)["dataPaths"][self.list_name]
        self.assertTrue(item["unchecked"])
        self.assertEqual(item["lostAlways"], [])

    def test_only_auto_save_changes_with_existing_key(self):
        raw = self.source_fixture(self.manual_source(off=True, keyed=True) +
                                  "<AutoSaveUserSettings>false</AutoSaveUserSettings>")
        self.attach("configuration", self.root)
        args = dict(name=self.list_name, revision=self.request(SNAPSHOT)["revision"])
        state = self.request(TOOL, **args, settings=dict(autoSave=True))
        expected = raw.replace(b"<AutoSaveUserSettings>false</AutoSaveUserSettings>", b"")
        self.assertEqual(self.file.read_bytes(), expected)
        invalid = self.ask(TOOL, self.root.name, formPath=self.form, name=self.list_name,
                           revision=state["revision"], settings=dict(keys=["Другая"]))
        self.assertIn("error", invalid)
        self.assertEqual(self.file.read_bytes(), expected)

    def test_switch_to_table_restores_auto_fill(self):
        raw = self.source_fixture(self.manual_source(off=True) + f"<MainTable>{self.table}</MainTable>")
        explicit = self.edit(raw, settings=dict(manual=False, autoFill=False))
        self.assertEqual(xml(explicit).findtext(".//Settings/AutoFillAvailableFields"), "false")
        page = self.dialog()
        page.uncheck("#listManual")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertEqual(self.file.read_bytes(), explicit.replace(b"<AutoFillAvailableFields>false</AutoFillAvailableFields>", b""))
        self.assertIsNone(xml(self.file).find(".//Settings/QueryText"))

    def test_mcp_switch_to_table_restores_auto_fill(self):
        self.source_fixture(self.manual_source(off=True))
        self.attach("configuration", self.root)
        state = self.request(TOOL, name=self.list_name)
        self.assertFalse(state["settings"]["autoFill"])
        self.request(TOOL, name=self.list_name, revision=state["revision"], settings=dict(manual=False, table=self.table))
        self.assertTrue(self.request(TOOL, name=self.list_name)["settings"]["autoFill"])
        self.assertIn(self.list_name + ".Date", self.request(SNAPSHOT)["dataPaths"])

    def test_apply_preserves_hidden_settings(self):
        original = self.source_fixture(f"<AutoFillAvailableFields>false</AutoFillAvailableFields><MainTable>{self.table}</MainTable>")
        page = self.dialog()
        expect(page.locator("#listAutoFill")).to_be_hidden()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertFalse(page.evaluate("active.dirty"))
        self.assertEqual(original, self.file.read_bytes())

    def test_apply_and_edit_without_main_table(self):
        original = self.source_fixture(self.manual_source() + "<AutoSaveUserSettings>false</AutoSaveUserSettings>")
        page = self.dialog()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertFalse(page.evaluate("active.dirty"))
        self.assertEqual(original, self.file.read_bytes())
        page.locator(f'#formData [data-form-path="{self.list_name}"] [data-field]').dblclick()
        page.check("#listAutoSave")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        self.assertEqual(page.evaluate("active.structure.formSteps.at(-1).dynamicList.settings"), dict(autoSave=True))
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertEqual(self.file.read_bytes(), original.replace(b"<AutoSaveUserSettings>false</AutoSaveUserSettings>", b""))

    def test_timestamp_width(self):
        raw = self.fixture("<ListSettings/>")
        for date in ("2026-1-1T1:1:1", "2026-02-29T13:30:00", "2026-01-01T01:01:01Z"):
            with self.subTest(date=date), self.assertRaisesRegex(ValueError, "дату"):
                self.edit(raw, sections=dict(parameters=[dict(name="Дата", type="xs:dateTime", value=date)]))
        valid = dict(name="Дата", type="xs:dateTime", value="2024-02-29T23:59:59")
        self.assertIn(valid["value"].encode(), self.edit(raw, sections=dict(parameters=[valid])))

    def test_auto_clears_key_in_mcp(self):
        raw = self.source_fixture(self.manual_source(keyed=True))
        self.attach("configuration", self.root)
        self.request(TOOL, name=self.list_name, revision=self.request(SNAPSHOT)["revision"], settings=dict(keyType="Auto"))
        self.assertEqual(self.file.read_bytes(), raw.replace("<KeyType>FieldValue</KeyType><KeyField>Дата</KeyField>".encode(), b""))

    def test_auto_clears_key_in_dialog(self):
        raw = self.source_fixture(self.manual_source(keyed=True))
        page = self.dialog()
        page.select_option("#listKeyType", "")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertEqual(self.file.read_bytes(), raw.replace("<KeyType>FieldValue</KeyType><KeyField>Дата</KeyField>".encode(), b""))

    def test_xml_characters(self):
        raw = self.fixture("<ListSettings/>")
        for char in ("\uffff", "\ufffe", "\ud800", "\x01"):
            with self.subTest(char=char), self.assertRaisesRegex(ValueError, "настроек списка"):
                self.edit(raw, sections=dict(calculated=[dict(name="Поле", expression=char)]))
        valid = "Я\t\n\U00010000\ufffd"
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                original = raw.replace(b"\r\n", b"\n").replace(b"\n", newline)
                changed = self.edit(original, sections=dict(calculated=[dict(name="Поле", expression=valid)]))
                self.assertIn(valid.encode().replace(b"\n", newline), changed)
                self.assertEqual(xml(changed).findtext(".//CalculatedField/expression"), valid)
        self.assertEqual(raw, self.file.read_bytes())

    def test_prefixed_sections_and_neighbours(self):
        marker = ("<dcsset:viewMode>Normal</dcsset:viewMode>"
                  "<dcsset:userSettingID>63939c34-3cab-415d-8911-556efae72486</dcsset:userSettingID>")
        body = ('<ListSettings xmlns:dcsset="http://v8.1c.ru/8.1/data-composition-system/settings">'
                f'<dcsset:filter>{marker}</dcsset:filter><!-- keep -->\n<dcsset:order/></ListSettings>')
        raw = self.fixture(body)
        for newline in (b"\n", b"\r\n"):
            original = raw.replace(b"\r\n", b"\n").replace(b"\n", newline)
            order = self.edit(original, sections=dict(order=[dict(field="Date", direction="Asc")]))
            left, right = original.split(b"<dcsset:order/>")
            self.assertEqual(left, order.split(b"<dcsset:order>")[0])
            self.assertEqual(right, order.split(b"</dcsset:order>")[1])
            rule = dict(field="Date", comparison="Filled", type="", value="")
            filtered = self.edit(order, sections=dict(filter=[rule]))
            left, right = order.split(b"<dcsset:filter>")
            self.assertEqual(left, filtered.split(b"<dcsset:filter>")[0])
            self.assertEqual(right, marker.encode() + filtered.split(marker.encode())[1])
            self.assertEqual(xml(filtered).findtext(".//filter/item/left"), "Date")
            changed = self.edit(filtered, settings=dict(read=False), sections=dict(order=[dict(field="Date", direction="Desc")]))
            self.assertEqual(changed, filtered.replace(b">Asc<", b">Desc<").replace(
                b"<DynamicDataRead>true", b"<DynamicDataRead>false"))

    def test_kept_table_blocks_removing_its_list(self):
        from app import revision, save

        raw = self.source_fixture(f"<MainTable>{self.table}</MainTable>", self.list_name + ".ОбщееПоле")
        table = f'<Table name="{name()}" id="100"><DataPath>{self.list_name}</DataPath></Table>'
        raw = raw.replace(b"<ChildItems>", b"<ChildItems>" + table.encode(), 1)
        self.file.write_bytes(raw)
        steps = [dict(dynamicList=dict(name=self.list_name, sections=dict(
            always=[self.list_name + ".ОбщееПоле", self.list_name + ".Date"]))), dict(removeAttribute=dict(name=self.list_name))]
        body = dict(path=self.rel, revision=revision(raw), changes={}, structure=dict(formSteps=steps))
        for preview in (True, False):
            with self.subTest(preview=preview), self.assertRaisesRegex(ValueError, "DataPath"):
                save(Dump(self.root), body, preview=preview)
            self.assertEqual(raw, self.file.read_bytes())

    def table_fixture(self, source, stored=""):
        table = name()
        raw = self.fixture("<ListSettings/>")
        control = f'<Table name="{table}" id="90"><DataPath>{source}</DataPath>{stored}</Table>'
        offset = raw.index(b"<ChildItems>", raw.index(b"</AutoCommandBar>")) + len(b"<ChildItems>")
        self.file.write_bytes(raw[:offset] + control.encode() + raw[offset:])
        return table

    def table_palette(self, table):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        item = next(i for i in state["children"] if i["name"] == table)
        args = dict(refs=[item["ref"]], revision=state["revision"])
        rows = self.request(PROPERTIES, **args)["properties"]
        keys = [p["key"] for p in rows]
        self.assertEqual(len(keys), len(set(keys)))
        return set(keys), args

    def test_nil_values_are_read_only(self):
        from properties import inspect_xml, patch_xml
        ns = 'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
        table = self.table_fixture(self.list_name,
            f'<TopLevelParent {ns} xsi:nil="true"/><RowFilter {ns} xsi:nil="1"/>'
            f'<Period {ns}><start>1</start><end xsi:nil="true"/></Period>')
        raw = self.file.read_bytes()
        node = next(n for n in inspect_xml(raw)["nodes"] if n["name"] == table)
        props = {p["key"]: p for p in node["props"]}
        _, args = self.table_palette(table)
        rows = {p["key"]: p for p in self.request(PROPERTIES, **args)["properties"]}
        for key in ("TopLevelParent", "RowFilter", "Period"):
            with self.subTest(key=key):
                self.assertEqual(props[key]["kind"], "readonly")
                self.assertTrue(rows[key]["readOnly"])
                for value in ("abc", ""):
                    with self.assertRaises(ValueError):
                        patch_xml(raw, {props[key]["id"]: value})
                    result = self.ask(PROPERTIES, self.root.name, formPath=self.form, **args,
                                      changes=[dict(name=key, value=value)])
                    self.assertIn("error", result)
                self.assertEqual(self.file.read_bytes(), raw)

    def test_typed_values_checked_before_write(self):
        import json
        from properties import inspect_xml, patch_xml
        ns = 'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
        table = self.table_fixture(self.list_name,
            f'<TopLevelParent {ns} xsi:type="xs:decimal">1.25</TopLevelParent>'
            f'<Period {ns}><start xsi:type="xs:dateTime">2024-02-29T00:00:00</start>'
            '<enabled xsi:type="xs:boolean">true</enabled></Period>')
        raw = self.file.read_bytes()
        node = next(n for n in inspect_xml(raw)["nodes"] if n["name"] == table)
        props = {p["key"]: p for p in node["props"]}
        _, args = self.table_palette(table)
        parts = json.loads(props["Period"]["value"])
        for key, value in [("TopLevelParent", "abc"), ("TopLevelParent", "1e3"),
                           ("Period", json.dumps(parts | {"0.start": "abc"})),
                           ("Period", json.dumps(parts | {"0.start": "2025-02-29T00:00:00"})),
                           ("Period", json.dumps(parts | {"1.enabled": "abc"}))]:
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    patch_xml(raw, {props[key]["id"]: value})
                result = self.ask(PROPERTIES, self.root.name, formPath=self.form, **args,
                                  changes=[dict(name=key, value=value)])
                self.assertIn("error", result)
                self.assertEqual(self.file.read_bytes(), raw)
        parts.update({"0.start": "2028-02-29T12:30:00", "1.enabled": "false"})
        self.request(PROPERTIES, **args, changes=[dict(name="Period", value=json.dumps(parts)),
                                                  dict(name="TopLevelParent", value="-2.5")])
        expected = raw.replace(b">1.25<", b">-2.5<").replace(b"2024-02-29T00:00:00", b"2028-02-29T12:30:00")
        self.assertEqual(self.file.read_bytes(), expected.replace(b">true</enabled>", b">false</enabled>"))

    def test_dynamic_table_uses_kind_limits_and_keeps_xml(self):
        stored = "<SettingsNamedItemDetailedRepresentation>true</SettingsNamedItemDetailedRepresentation>"
        table = self.table_fixture(self.list_name, stored)
        keys, args = self.table_palette(table)
        self.assertLessEqual({"AutoRefresh", "AutoRefreshPeriod", "UserSettingsGroup", "AutoMaxWidth",
                              "SettingsNamedItemDetailedRepresentation"}, keys)
        self.assertFalse({"MaxWidth", "ViewMode", "RowFilter", "FixedLeft", "FixedRight", "MinWidth"} & keys)
        self.request(PROPERTIES, **args, changes=[dict(name="MaxWidth", value="45"),
                                                  dict(name="AutoMaxWidth", value=False)])
        self.assertEqual(xml(self.file).findtext(f".//Table[@name='{table}']/MaxWidth"), "45")

    def test_value_table_keeps_only_explicit_list_settings(self):
        rows = name()
        table = self.table_fixture(rows, "<AutoRefresh>false</AutoRefresh>")
        attr = f'<Attribute name="{rows}" id="3"><Type><Type>v8:ValueTable</Type></Type></Attribute>'
        self.file.write_bytes(self.file.read_bytes().replace(b"</Attributes>", attr.encode() + b"</Attributes>"))
        keys, _ = self.table_palette(table)
        self.assertIn("AutoRefresh", keys)
        self.assertFalse({"AutoRefreshPeriod", "UserSettingsGroup", "Period", "MaxWidth", "RowFilter"} & keys)

    def test_list_part_table_palettes(self):
        self.fixture("<ListSettings/>")
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        for part in ("Filter", "Group", "Order", "Parameters", "ConditionalAppearance"):
            with self.subTest(part=part):
                path = self.list_name + "." + part
                self.assertEqual(set(state["dataPaths"][path]["kinds"]), {"InputField", "Table"})
                table = name()
                self.request("add_form_element", name=table, dataPath=path, revision=state["revision"])
                state = self.request(SNAPSHOT)
                item = next(i for i in state["children"] if i["name"] == table)
                rows = self.request(PROPERTIES, refs=[item["ref"]], revision=state["revision"])["properties"]
                keys = {p["key"] for p in rows}
                self.assertLessEqual({"ViewMode", "SettingsNamedItemDetailedRepresentation"}, keys)
                self.assertFalse({"AutoRefresh", "UserSettingsGroup", "MaxWidth", "MinWidth", "FixedLeft", "FixedRight"} & keys)

    def test_expand_and_select_without_rebuilding_form(self):
        table = self.table_fixture(self.list_name)
        page = self.open_editor()
        grid = page.locator("#outline .part").get_by_text(table, exact=True)
        grid.click()
        if not page.locator("#palette").is_visible():
            page.keyboard.press("F4")
        preview = page.frame_locator("#preview iframe")
        expect(preview.locator(f'[data-name="{table}"]').first).to_be_visible()
        prefix = self.list_name
        toggle = page.locator(f'#formData [data-expand="{prefix}"]')
        if toggle.get_attribute("aria-expanded") == "false":
            toggle.click()
        page.evaluate("""() => {
            window.listTree = $("outline").firstElementChild;
            window.scene = $("preview").firstElementChild.root.querySelector(".fp-body");
        }""")
        child = prefix + ".Ref.Number"

        def path(key):
            return page.locator(f'#formData [data-form-path="{key}"] [data-field]')

        expect(path(child)).to_have_count(0)
        page.locator(f'#formData [data-expand="{prefix}.Ref"]').click()
        expect(path(child)).to_be_visible()
        page.evaluate('window.dataHead = $("formData").firstChild')
        for key in (child, prefix + ".Filter"):
            path(key).click()
            self.assertEqual(page.evaluate("active.formMember.path"), key)
            self.assertEqual(page.locator("#formData .picked").get_attribute("data-form-path"), key)
        grid.click()
        expect(page.locator("#outline .picked")).to_have_text(table)
        expect(page.locator("#formData .picked")).to_have_count(0)
        self.assertTrue(page.evaluate("listTree.isConnected"))
        self.assertTrue(page.evaluate("dataHead.isConnected"))
        self.assertTrue(page.evaluate("scene.isConnected"))
        self.assertTrue(page.evaluate('scene.querySelector(".controlSelected")?.dataset.control === active.ref'))

    def detached_palette(self, element):
        page = self.open_editor()
        page.locator("#outline .part").get_by_text(element, exact=True).click()
        if not page.locator("#palette").is_visible():
            page.keyboard.press("F4")
        with page.expect_popup() as popup:
            page.click("#inspector .panelDetach")
        return page, popup.value

    def test_save_dynamic_table_from_detached_palette(self):
        table = self.table_fixture(self.list_name)
        page, panel = self.detached_palette(table)
        limit = panel.locator('#palette [data-key="MaxWidth"] input')
        expect(limit).to_have_count(0)
        panel.locator('#palette [data-key="AutoMaxWidth"] input').uncheck()
        limit.fill("42")
        title = panel.locator('#palette [data-key="Title"] :is(input,textarea)').first
        title.fill("Выбор строки")
        title.evaluate('el => el.setSelectionRange(2, 5, "backward")')
        with page.expect_response("**/api/save") as saved:
            title.press("ControlOrMeta+s")
        self.assertTrue(saved.value.ok)
        expect(title).to_be_focused()
        self.assertEqual(title.evaluate("el => [el.selectionStart, el.selectionEnd, el.selectionDirection]"),
                         [2, 5, "backward"])
        expect(limit).to_have_value("42")
        expect(panel.locator('#palette [data-key="AutoRefresh"]')).to_have_count(1)
        saved_table = xml(self.file).find(f".//Table[@name='{table}']")
        self.assertEqual(saved_table.findtext("Title/item/content"), "Выбор строки")
        self.assertEqual(saved_table.findtext("AutoMaxWidth"), "false")
        self.assertEqual(saved_table.findtext("MaxWidth"), "42")

    def test_save_before_column_kinds_load(self):
        column = name()
        path = self.list_name + ".Ref.Number"
        self.table_fixture(self.list_name, f'<ChildItems><LabelField name="{column}" id="91">'
                           f'<DataPath>{path}</DataPath></LabelField></ChildItems>')
        page, panel = self.detached_palette(column)
        kinds = panel.locator('#palette [data-key="ElementKind"] select')
        expect(kinds).to_be_enabled()
        page.evaluate("""() => {
            const fetch = window.apiFetch;
            window.apiFetch = (op, options) => {
                if (op !== "preview" || !JSON.parse(options.body).listReference) return fetch(op, options);
                window.apiFetch = fetch;
                return new Promise(resolve => window.releaseList = () => resolve(fetch(op, options)));
            };
        }""")
        title = panel.locator('#palette [data-key="Title"] :is(input,textarea)').first
        title.fill("Номер документа")
        title.evaluate('el => el.setSelectionRange(2, 5, "backward")')
        with page.expect_response("**/api/save") as saved:
            title.press("ControlOrMeta+s")
        self.assertTrue(saved.value.ok)
        page.wait_for_function("!active.saving && !!window.releaseList", polling=50)
        expect(title).to_be_focused()

        def check_selection():
            expect(kinds).to_be_enabled()
            selection = panel.evaluate("""() => {
                const field = document.querySelector('#palette [data-key="Title"] :is(input,textarea)');
                return [field === document.activeElement, field.selectionStart, field.selectionEnd, field.selectionDirection];
            }""")
            self.assertEqual(selection, [True, 2, 5, "backward"])

        page.evaluate("window.releaseList()")
        check_selection()
        page.evaluate("() => refreshBorrowedMetadata(projects.forPath(active.path), [active.path])")
        check_selection()
        self.assertEqual(xml(self.file).findtext(f".//LabelField[@name='{column}']/Title/item/content"),
                         "Номер документа")
