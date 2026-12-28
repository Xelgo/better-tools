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
        body = list_settings(self.table).replace("<ListSettings/>", content)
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
        self.request(PROPERTIES, revision=state["revision"], refs=[column["ref"]],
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
                         ["filter", "dataParameters", "order", "conditionalAppearance", "item"])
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
        panel.locator("summary").click()
        panel.locator("button").last.click()
        nested = self.list_name + ".Ref.Number"
        panel.locator(f'input[value="{nested}"]').check()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.wait_for_function("""path => active.doc.nodes.some(n => n.props.some(
            p => p.key === 'DataPath' && p.value === path))""", arg=nested)
        self.assertEqual(original, self.file.read_bytes())
