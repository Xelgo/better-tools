"""The MCP palette, structure steps and form snapshot use the same reader."""

import json

from test_mcp_modules import McpArea, PURPOSE
from test_mcp_extension import configuration
from test_mcp_form_rename import ReaderClient, files
from check_forms import expect, name, project, sync_playwright
from check_metadata_scenarios import reader
from clean_dump import launch
from metadata import xml


PROPS = "form_element_properties"
SNAPSHOT = "get_form_layout_snapshot"
ADD = "add_form_element"


class McpFormKinds(McpArea):
    def setUp(self):
        super().setUp()
        self.fixture()

    def fixture(self, controls="", extra="", column_count=3):
        self.root = self.folder / name()
        self.data = data = project(self.root, controls, extra, column_count=column_count)
        self.form = f"Document.{data['doc']}.Form.{data['form']}"
        self.path = f"{data['main']}.{data['attr']}"

    def request(self, tool, **args):
        result = self.ask(tool, self.root.name, formPath=self.form, **args)
        self.assertNotIn("error", result)
        self.assertNotIn("refused", result)
        return result

    def test_brief_snapshot_keeps_the_entire_tree(self):
        self.fixture(column_count=17)
        self.attach("configuration", self.root)
        full = self.request(SNAPSHOT)
        brief = self.request(SNAPSHOT, brief=True)

        def tree(item):
            return (item["ref"], item["name"], item["kind"], item["data"], item.get("barRef"),
                    list(map(tree, item["children"])), list(map(tree, item["bar"])))

        self.assertEqual(tree(brief), tree(full))
        self.assertEqual(brief["attributes"], [full["mainAttribute"]])
        for key in ("revision", "moduleRevision", "mainAttribute", "commands", "buttons"):
            self.assertEqual(brief[key], full[key])
        for key in ("dataPaths", "eventTypes", "events", "eventTargets", "formFieldKinds"):
            self.assertIn(key, full)
            self.assertNotIn(key, brief)
        self.assertEqual(full, self.request(SNAPSHOT, brief=False))
        small, large = (len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))) for s in (brief, full))
        self.assertLess(small, 5000)
        self.assertLess(small * 4, large)
        error = self.ask(SNAPSHOT, self.root.name, formPath=self.form, brief=True, listReference="Список.Ref")
        self.assertIn("listReference", error["error"])

    def test_brief_title_and_unbound_attribute(self):
        self.fixture('<LabelDecoration name="Caption" id="1"><Title><v8:item><v8:lang>ru</v8:lang>'
                     '<v8:content>Сумма заказа</v8:content></v8:item></Title></LabelDecoration>')
        source = self.root / self.data["path"] / "Ext/Form.xml"
        extra = b'<Attribute name="Hidden" id="2"><Type><v8:Type>xs:string</v8:Type></Type></Attribute>'
        source.write_bytes(source.read_bytes().replace(b"</Attributes>", extra + b"</Attributes>"))
        self.attach("configuration", self.root)
        brief = self.request(SNAPSHOT, brief=True)
        self.assertEqual(brief["children"][0]["title"], "Сумма заказа")
        self.assertNotIn("title", brief)
        self.assertIn(dict(name="Hidden", types=["xs:string"]), brief["attributes"])
        self.assertEqual(brief["commands"], [dict(name=self.data["command"], handler="")])
        for tool in ("bind_form_event", ADD):
            guide, = self.call(("get_tool_guide", dict(toolName=tool)))
            self.assertIn("без brief=true", guide["description"])

    def test_form_kind_and_path(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        path = state["dataPaths"][self.path]
        schema = self.call(("get_tool_guide", dict(toolName=ADD)))[0]["schema"]
        self.assertLessEqual(set(state["formFieldKinds"]), set(schema["properties"]["kind"]["enum"]))
        self.assertEqual(path["kind"], "InputField")
        self.assertIn("RadioButtonField", path["kinds"])
        main = self.data["main"]
        self.assertEqual(list(state["dataPaths"][main + ".Posted"]["kinds"]),
                         ["InputField", "LabelField", "CheckBoxField", "PictureField"])
        self.assertEqual(list(state["dataPaths"][main + ".Date"]["kinds"]),
                         ["InputField", "LabelField", "CalendarField"])
        self.assertEqual(list(state["dataPaths"][main + "." + self.data["table"] + ".LineNumber"]["kinds"]),
                         ["InputField", "LabelField", "CheckBoxField", "PictureField"])
        before = files(self.root)
        key = name()
        self.request(ADD, revision=state["revision"], name=key, kind="RadioButtonField", dataPath=self.path)
        state = self.request(SNAPSHOT)
        ref = next(n["ref"] for n in state["children"] if n["name"] == key)
        args = dict(refs=[ref], revision=state["revision"])
        details = self.request(PROPS, **args)
        element, = details["elements"]
        self.assertEqual((element["ref"], element["name"], element["kind"]), (ref, key, "RadioButtonField"))
        self.assertEqual((element["dataPath"], element["types"]), (self.path, ["xs:string"]))
        self.assertTrue(element["elementType"])
        self.assertIn("OnChange", {e["event"] for e in details["events"]})
        props = {p["key"]: p for p in details["properties"]}
        self.assertNotIn("ShowInFooter", props)
        self.assertNotIn("BackColor", props)
        self.assertNotIn("Width", props)
        forbidden, = self.call((PROPS, dict(projectName=self.root.name, formPath=self.form, **args,
                                             changes=[dict(name="Width", value="25")])))
        self.assertIn("error", forbidden)
        self.assertEqual(list(props)[:4], ["Name", "Title", "ElementKind", "DataPath"])
        self.assertEqual(props["ElementKind"]["choices"], path["kinds"])
        self.assertEqual(props["ElementKind"]["editor"], "elementKind")
        self.assertEqual(props["RadioButtonType"]["group"], props["ElementKind"]["group"])
        self.assertEqual(props["TitleTextColor"]["editor"], "color")
        self.assertFalse(props["ElementKind"]["readOnly"])
        self.assertEqual(props["DataPath"]["kind"], "dataPath")
        self.assertIn(self.path, props["DataPath"]["choices"])
        self.assertNotIn(self.data["main"] + "." + self.data["table"], props["DataPath"]["choices"])
        self.assertTrue(props["Name"]["readOnly"])
        self.assertTrue(any(p.get("implicit") and "default" in p for p in props.values()))
        result = self.request(PROPS, **args, changes=[dict(name="ElementKind", value="InputField")])
        self.assertEqual(result["updated"], 1)
        state = self.request(SNAPSHOT)
        self.assertEqual(state["revision"], result["revision"])
        changed = next(n for n in state["children"] if n["name"] == key)
        self.assertEqual(changed["kind"], "InputField")
        alternate = self.data["main"] + ".Number"
        self.request(PROPS, refs=[changed["ref"]], revision=state["revision"],
                     changes=[dict(name="DataPath", value=alternate)])
        after = files(self.root)
        self.assertEqual([k.as_posix() for k in after if after[k] != before.get(k)],
                         [self.data["path"] + "/Ext/Form.xml"])
        with reader(self.root) as origin:
            fresh = ReaderClient(origin).call(SNAPSHOT, formPath=self.form)
        reopened = next(n for n in fresh["children"] if n["name"] == key)
        self.assertEqual((reopened["kind"], reopened["data"]), ("InputField", alternate))

    def test_automatic_bar_and_table_addition(self):
        self.fixture('<Table name="Grid" id="4"><SearchStringAddition name="Search" id="5"/></Table>')
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        bar = self.request(PROPS, refs=[state["barRef"]], revision=state["revision"])
        self.assertEqual([p["key"] for p in bar["properties"]], ["DisplayImportance", "Autofill", "HorizontalAlign"])
        column = state["children"][0]["SearchStringAddition"]
        brief = self.request(SNAPSHOT, brief=True)
        self.assertEqual(brief["children"][0]["SearchStringAddition"], {"ref": column["ref"]})
        args = dict(refs=[column["ref"]], revision=state["revision"])
        props = {p["key"]: p for p in self.request(PROPS, **args)["properties"]}
        self.assertNotIn("AdditionSource", props)
        self.assertNotIn("ElementKind", props)
        self.assertFalse(props["Enabled"]["readOnly"])
        self.request(PROPS, **args, changes=[dict(name="Enabled", value=False)])
        form = xml(self.root / self.data["path"] / "Ext/Form.xml")
        self.assertEqual(form.findtext("ChildItems/Table/SearchStringAddition/Enabled"), "false")

    def test_composer_table_palette_and_attribute_tree(self):
        self.fixture('<Table name="User" id="1"><DataPath>Composer.UserSettings</DataPath></Table>'
                     '<Table name="Fixed" id="2"><DataPath>Composer.FixedSettings</DataPath></Table>')
        source = self.root / self.data["path"] / "Ext/Form.xml"
        composer = (b'<Attribute name="Composer" id="2"><Type><v8:Type>dcsset:SettingsComposer</v8:Type>'
                    b'</Type></Attribute>')
        source.write_bytes(source.read_bytes().replace(b'version="2.20"', b'version="2.21"')
                           .replace(b"</Attributes>", composer + b"</Attributes>"))
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        for table in state["children"]:
            props = self.request(PROPS, refs=[table["ref"]], revision=state["revision"])["properties"]
            for key in ("ViewMode", "ComplexSettingsViewMode"):
                self.assertEqual(any(p["key"] == key for p in props), table["name"] == "User")
        self.assertEqual(state["dataPaths"]["Composer.UserSettings.Use"]["kind"], "CheckBoxField")
        with reader(self.root) as url, sync_playwright() as playwright:
            browser = launch(playwright, headless=True)
            try:
                page = browser.new_page(viewport={"width": 1520, "height": 950})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", self.data["path"] + ".xml")
                tree = page.locator("#formData")
                tree.locator('[data-expand="Composer"]').click()
                tree.locator('[data-expand="Composer.UserSettings"]').click()
                expect(tree.locator('[data-form-path="Composer.UserSettings.Use"]')).to_be_visible()
                expect(tree.locator('[data-form-path="Composer"]')).to_have_count(0)
            finally:
                browser.close()

    def test_attribute_types_and_default_views(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        self.assertLessEqual(set(state["formColumnKinds"]), set(state["formFieldKinds"]))
        self.assertNotIn("RadioButtonField", state["formColumnKinds"])
        for datatype, view in (("PDFDocument", "PDFDocumentField"), ("TextDocument", "TextDocumentField"),
                               ("FormattedDocument", "FormattedDocumentField"),
                               (["String(51)", "Number(12,3)", "Date", "Boolean"], "InputField")):
            with self.subTest(datatype=datatype):
                key = name()
                saved = self.request(ADD, kind="Attribute", type=datatype, name=key, revision=state["revision"])
                self.request(ADD, dataPath=key, revision=saved["revision"])
                state = self.request(SNAPSHOT)
                path = state["dataPaths"][key]
                self.assertEqual(path["kind"], view)
                self.assertIn(view, path["kinds"])
                self.assertEqual(next(n["kind"] for n in state["children"] if n.get("data") == key), view)
                if isinstance(datatype, list):
                    self.assertEqual(path["types"], ["xs:string", "xs:decimal", "xs:dateTime", "xs:boolean"])
                    self.assertNotIn("CheckBoxField", path["kinds"])
                    body = self.text(self.root, self.data["path"] + "/Ext/Form.xml")
                    for text in ("<v8:Length>51", "<v8:Digits>12", "<v8:FractionDigits>3", "<v8:DateFractions>Date<"):
                        self.assertIn(text, body)

    def test_borrowed_and_own_kinds(self):
        self.attach("configuration", self.root)
        base = files(self.root)
        extension = self.folder / name()
        configuration(extension, extension.name, PURPOSE)
        self.attach("extension", extension, owner="main")
        self.assertTrue(self.ask("borrow_metadata", extension.name, fqn=self.form)["created"])
        form = dict(project=extension.name, formPath=self.form)
        state = self.ask(SNAPSHOT, **form)
        brief = self.ask(SNAPSHOT, **form, brief=True)
        for key in ("stamp", "revision", "moduleRevision", "commands", "buttons"):
            self.assertEqual(brief[key], state[key])
        self.assertEqual(brief["children"][0]["origin"], "borrowed")
        self.assertEqual([a["name"] for a in brief["attributes"]], [self.data["main"]])
        self.assertTrue(brief["attributes"][0].get("types") or brief["attributes"][0].get("dataType"))
        inherited = dict(form, refs=[state["children"][0]["ref"]], revision=state["revision"])
        details = self.ask(PROPS, **inherited)
        self.assertEqual(details["elements"][0]["origin"], "borrowed")
        props = {p["key"]: p for p in details["properties"]}
        self.assertTrue(props["ElementKind"]["readOnly"])
        self.assertTrue(props["DataPath"]["readOnly"])
        before = files(extension)
        reply = self.ask(PROPS, **inherited, changes=[dict(name="ElementKind", value="LabelField")])
        self.assertIn("error", reply)
        self.assertEqual(files(extension), before)

        key = name()
        self.ask(ADD, **form, revision=state["revision"], name=key, kind="LabelDecoration")
        state = self.ask(SNAPSHOT, **form)
        ref = next(n["ref"] for n in state["children"] if n["name"] == key)
        result = self.ask(PROPS, **form, refs=[ref], revision=state["revision"],
                          changes=[dict(name="ElementKind", value="PictureDecoration")])
        fresh = self.ask(SNAPSHOT, **form)
        self.assertEqual(result["revision"], fresh["revision"])
        own = next(n for n in fresh["children"] if n["name"] == key)
        self.assertEqual((own["kind"], own["origin"]), ("PictureDecoration", "own"))
        self.assertEqual(files(self.root), base)

    def test_command_set(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        key = name()
        saved = self.request(ADD, revision=state["revision"], kind="Attribute", type="PDFDocument", name=key)
        self.request(ADD, revision=saved["revision"], dataPath=key)
        state = self.request(SNAPSHOT)
        field = next(n for n in state["children"] if n.get("data") == key)
        args = dict(projectName=self.root.name, formPath=self.form, refs=[field["ref"]], revision=state["revision"])

        def read():
            result, = self.call((PROPS, args))
            prop = next(p for p in result["properties"] if p["key"] == "CommandSet")
            self.assertEqual((prop["editor"], prop["choices"], prop["readOnly"]), ("commandSet", ["Print"], False))
            return prop["value"]

        self.assertEqual(read(), [])
        changes = [dict(name="CommandSet", value=["Print"])]
        edit = dict(args, changes=changes)
        other = state["children"][0]["ref"]
        before = files(self.root)
        invalid = [dict(edit, refs=[other]), dict(edit, refs=[other, field["ref"]]), dict(edit, revision="stale")]
        invalid.extend(dict(args, changes=[dict(name="CommandSet", value=value)])
                       for value in (["Print", "Print"], ["Save"], "Print"))
        invalid.append(dict(edit, changes=[*changes, dict(name="Enabled", value=False)]))
        malformed = dict(args, changes=[dict(name="CommandSet", value=[False])])
        *errors, bad_type = self.call(*[(PROPS, item) for item in [*invalid, malformed]])
        for result in errors:
            self.assertIn("error", result)
        self.assertIn("refused", bad_type)
        self.assertEqual(files(self.root), before)
        for excluded in (["Print"], []):
            result, = self.call((PROPS, dict(args, changes=[dict(name="CommandSet", value=excluded)])))
            self.assertEqual(result["updated"], 1)
            args["revision"] = result["revision"]
            self.assertEqual(read(), excluded)
            form = xml(self.root / self.data["path"] / "Ext/Form.xml")
            commands = form.findall("ChildItems/PDFDocumentField/CommandSet/ExcludedCommand")
            self.assertEqual([c.text for c in commands], excluded)

    def test_choice_list(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        key = name()
        self.request(ADD, revision=state["revision"], kind="RadioButtonField", name=key)
        choices = [dict(type="xs:" + datatype, value=value, title=name()) for datatype, value in (
            ("string", "А & <Б>"), ("decimal", "123456789012345678.25"), ("boolean", "false"),
            ("dateTime", "2026-02-28T23:59:58"))]

        def edit(rows, fail=False):
            snapshot = self.request(SNAPSHOT)
            node = next(n for n in snapshot["children"] if n["name"] == key)
            params = dict(refs=[node["ref"]], revision=snapshot["revision"])
            properties = self.request(PROPS, **params)["properties"]
            prop = next(p for p in properties if p["key"] == "ChoiceList")
            self.assertFalse(prop["readOnly"])
            if rows is None:
                return prop["value"], node["choices"]
            changes = [dict(name="ChoiceList", value=rows)]
            if fail:
                before = files(self.root)
                answer = self.ask(PROPS, self.root.name, formPath=self.form, **params, changes=changes)
                self.assertIn("error", answer)
                self.assertEqual(files(self.root), before)
            else:
                self.request(PROPS, **params, changes=changes)

        edit(choices)
        self.assertEqual(edit(None), (choices, [r["title"] for r in choices]))
        for index, bad in ((1, "12e7"), (2, "no"), (3, "2026-02-29T00:00:00")):
            edit([dict(choices[index], value=bad)], fail=True)
        edit(choices[::-1])
        self.assertEqual(edit(None)[0], choices[::-1])
        edit([])
        self.assertNotIn("ChoiceList", self.text(self.root, self.data["path"] + "/Ext/Form.xml"))

    def test_translated_choices(self):
        def item(en, ru):
            return ('<xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>'
                    '<xr:Value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                    'xsi:type="FormChoiceListDesTimeValue"><Presentation>'
                    f'<v8:item><v8:lang>en</v8:lang><v8:content>{en}</v8:content></v8:item>'
                    f'<v8:item><v8:lang>ru</v8:lang><v8:content>{ru}</v8:content></v8:item>'
                    '</Presentation><Value xsi:type="xs:string">A</Value></xr:Value></xr:Item>')

        self.fixture(f'<RadioButtonField name="{name()}" id="1"><ChoiceList>'
                     + item("A &amp; B", "Первый") + item("Other", "Второй")
                     + '</ChoiceList></RadioButtonField>')
        self.attach("configuration", self.root)

        def params():
            state = self.request(SNAPSHOT)
            return {"refs": [state["children"][0]["ref"]], "revision": state["revision"]}

        def read():
            props = self.request(PROPS, **params())["properties"]
            prop = next(p for p in props if p["key"] == "ChoiceList")
            self.assertFalse(prop["readOnly"])
            return prop["value"]

        first, second = read()
        self.assertEqual([first["title"], second["title"]], ["Первый", "Второй"])
        rows = [dict(second, title="Новый", value="B"), dict(first, title=""), first,
                {"type": "xs:string", "value": "C", "title": "Третий"}]
        self.request(PROPS, **params(), changes=[{"name": "ChoiceList", "value": rows}])
        self.assertEqual([r["title"] for r in read()], ["Новый", "", "Первый", "Третий"])
        form = xml(self.root / self.data["path"] / "Ext/Form.xml")
        titles = form.findall(".//RadioButtonField/ChoiceList/Item/Value/Presentation")
        self.assertEqual([{i[0].text: i[1].text for i in title} for title in titles],
                         [{"en": "Other", "ru": "Новый"}, {"en": "A & B"},
                          {"en": "A & B", "ru": "Первый"}, {"ru": "Третий"}])

    def test_complex_choices_are_read_only(self):
        row = ('<xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>'
               '<xr:Value xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
               'xsi:type="FormChoiceListDesTimeValue"><Presentation/>'
               '<Value xsi:type="xs:boolean">false</Value></xr:Value></xr:Item>')
        duplicate = ('<Presentation><v8:item><v8:lang>en</v8:lang><v8:content>Off</v8:content></v8:item>'
                     '<v8:item><v8:lang>en</v8:lang><v8:content>On</v8:content></v8:item></Presentation>')
        cases = [row + "<!-- keep -->", row.replace(">0<", ">1<"), row.replace("false", "0"),
                 row.replace("<Presentation/>", duplicate),
                 row.replace("xs:boolean", "xr:DesignTimeRef")]
        self.fixture("".join(f'<InputField name="{name()}" id="{i}"><ChoiceList>{item}</ChoiceList>'
                             '</InputField>' for i, item in enumerate(cases, 1)))
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        calls = [(PROPS, dict(projectName=self.root.name, formPath=self.form, refs=[node["ref"]],
                              revision=state["revision"])) for node in state["children"]]
        before = files(self.root)
        for case, result in zip(cases, self.call(*calls), strict=True):
            with self.subTest(case=case):
                prop = next(p for p in result["properties"] if p["key"] == "ChoiceList")
                self.assertTrue(prop["readOnly"])
        changes = [dict(name="ChoiceList", value=[])]
        for result in self.call(*[(tool, dict(args, changes=changes)) for tool, args in calls]):
            self.assertIn("error", result)
        self.assertEqual(files(self.root), before)

    def test_palette_choices(self):
        file = self.root / self.data["path"] / "Ext/Form.xml"
        before = file.read_bytes()
        with reader(self.root) as url, sync_playwright() as playwright:
            browser = launch(playwright, headless=True)
            page = browser.new_page(viewport={"width": 1520, "height": 950})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(9000)
            page.goto(url)
            page.wait_for_selector("#tree .row")
            page.evaluate("path => window.openReference(path)", self.data["path"] + ".xml")
            field = xml(file).find("ChildItems/InputField").get("name")
            page.locator("#outline .part").get_by_text(field, exact=True).click()
            if not page.locator("#palette").is_visible():
                page.dispatch_event("#panelToggle", "click")
            button = page.locator('#palette [data-key="ChoiceList"] .formChoiceOpen')
            button.click()
            page.click("#addChoiceItem")
            page.click("#wsCancel")
            button.click()
            rows = page.locator("#formChoiceRows .formChoiceRow")
            expect(rows).to_have_count(0)
            expect(page.locator("#formChoiceEmpty")).to_be_focused()
            page.keyboard.press("Insert")
            expect(rows.first.locator("input").first).to_be_focused()
            expect(rows.first.locator("select")).to_have_count(0)
            rows.first.locator("input").first.fill("А")
            rows.first.locator("input").last.fill("Выбор А")
            page.keyboard.press("F9")
            expect(rows).to_have_count(2)
            expect(rows.last.locator("input").first).to_have_value("А")
            expect(rows.last.locator("input").last).to_have_value("Выбор А")
            rows.last.locator("input").first.fill("Б")
            rows.last.locator("input").last.fill("Выбор Б")
            page.click("#moveChoiceUp")
            expect(page.locator("#moveChoiceUp")).to_be_disabled()
            page.keyboard.press("Control+ArrowDown")
            expect(page.locator("#moveChoiceDown")).to_be_disabled()
            page.click("#copyChoiceItem")
            expect(rows).to_have_count(3)
            page.click("#deleteChoiceItem")
            expect(rows).to_have_count(2)
            page.keyboard.press("Control+ArrowUp")
            page.keyboard.press("Control+Enter")
            expect(button).to_contain_text("Выбор Б, Выбор А")
            self.assertEqual(file.read_bytes(), before)
            page.evaluate("historyStep(false)")
            expect(button).not_to_contain_text("Выбор Б")
            page.evaluate("historyStep(true)")
            expect(button).to_contain_text("Выбор Б, Выбор А")
            page.click("#save")
            page.wait_for_function("!active.dirty && !active.saving")
            self.assertIn("Выбор Б", file.read_text("utf-8-sig"))
            self.assertFalse(errors)
            browser.close()

    def test_visibility_rules(self):
        role = name()
        self.fixture(extra=f"<Role>{role}</Role>")
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        args = dict(refs=[state["children"][0]["ref"]], revision=state["revision"])
        self.assertIn(role, self.request(PROPS, **args)["visibilityRoles"])
        for value in (dict(common=False, roles={role: True}), dict(common=True, roles={})):
            saved = self.request(PROPS, **args, changes=[dict(name="UserVisible", value=value)])
            args["revision"] = saved["revision"]
            prop = next(p for p in self.request(PROPS, **args)["properties"] if p["key"] == "UserVisible")
            self.assertEqual(prop["value"], value)
        before = files(self.root)
        error = self.ask(PROPS, self.root.name, formPath=self.form, **args,
                         changes=[dict(name="UserVisible", value=dict(common=True, roles={name(): False}))])
        self.assertIn("error", error)
        self.assertEqual(files(self.root), before)

    def test_palette_scope_and_saved_xml(self):
        self.fixture('<CheckBoxField name="Flag" id="1"><ShowInFooter>false</ShowInFooter><!--keep-->'
                     '<Unknown>old</Unknown></CheckBoxField>'
                     '<ProgressBarField name="Progress" id="2"/>'
                     '<Table name="Rows" id="3"><ChildItems><ColumnGroup name="Group" id="4"><ChildItems>'
                     '<CheckBoxField name="Cell" id="5"/></ChildItems></ColumnGroup></ChildItems></Table>')
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        flag, progress, table = state["children"]
        cell = table["children"][0]["children"][0]
        args = dict(revision=state["revision"], refs=[flag["ref"]])

        def props(*nodes):
            res = self.request(PROPS, revision=state["revision"], refs=[node["ref"] for node in nodes])
            return {p["key"]: p for p in res["properties"]}

        fields = props(flag)
        self.assertEqual(list(fields)[:4], ["Name", "Title", "ElementKind", "DataPath"])
        self.assertEqual(fields["CheckBoxType"]["editor"], "choice")
        self.assertEqual(fields["CheckBoxType"]["default"], "Auto")
        self.assertFalse(fields["ShowInFooter"]["readOnly"])
        self.assertEqual(fields["ShowInFooter"]["value"], "false")
        self.assertEqual(fields["Unknown"]["value"], "old")
        self.assertGreater(list(fields).index("ShowInFooter"), list(fields).index("ToolTipRepresentation"))
        self.assertEqual(fields["ShowInFooter"]["group"], "Использование")
        self.assertLess(list(fields).index("ShowInFooter"), list(fields).index("TitleFont"))
        self.assertNotIn("BackColor", fields)
        self.assertNotIn("CheckBoxType", props(cell))
        self.assertIn("ShowInFooter", props(cell))
        self.assertIn("ShowInFooter", props(flag, cell))
        bar = props(progress)
        self.assertEqual(bar["MaxValue"]["default"], "100")
        self.assertEqual(bar["MinValue"]["group"], "Данные")
        self.assertNotIn("MaxWidth", bar)
        self.assertNotIn("FooterText", bar)
        source = self.root / (self.data["path"] + "/Ext/Form.xml")
        before = source.read_bytes()
        for key in ("BackColor", "Orientation"):
            error = self.ask(PROPS, self.root.name, formPath=self.form, **args,
                             changes=[dict(name=key, value="false")])
            self.assertIn("CheckBoxField", error["error"])
            self.assertIn(key, error["error"])
            self.assertEqual(source.read_bytes(), before)
        saved = self.request(PROPS, **args, changes=[dict(name="Visible", value=False)])
        self.assertIn(b"<ShowInFooter>false</ShowInFooter><!--keep--><Unknown>old</Unknown>", source.read_bytes())
        args["revision"] = saved["revision"]
        self.request(PROPS, **args, changes=[dict(name="ShowInFooter", value=True), dict(name="Unknown", value="new")])
        self.assertNotIn(b"ShowInFooter", source.read_bytes())
        self.assertIn(b"<!--keep--><Unknown>new</Unknown>", source.read_bytes())

    def test_properties_in_one_request(self):
        self.fixture('<InputField name="Text" id="1"/><RadioButtonField name="Switch" id="2"/>'
                     '<PictureField name="Image" id="3"/>')
        self.attach("configuration", self.root)
        for index, control, value, dependent, setting in (
                (0, "AutoMaxWidth", False, "MaxWidth", 40),
                (0, "AutoMaxHeight", False, "MaxHeight", 12),
                (1, "RadioButtonType", "Tumbler", "ItemHeight", 7),
                (2, "EnableDrag", True, "FileDragMode", "AsFile")):
            with self.subTest(control=control):
                state = self.request(SNAPSHOT)
                args = dict(refs=[state["children"][index]["ref"]], revision=state["revision"])
                change = dict(name=dependent, value=setting)
                denied = self.ask(PROPS, self.root.name, formPath=self.form, **args, changes=[change])
                self.assertIn(control, denied["error"])
                changes = [dict(name=control, value=value), change]
                if control in ("AutoMaxHeight", "RadioButtonType"):
                    changes.reverse()
                saved = self.request(PROPS, **args, changes=changes)
                args["revision"] = saved["revision"]
                props = {p["key"]: p for p in self.request(PROPS, **args)["properties"]}
                self.assertEqual(props[dependent]["value"], str(setting))

    def test_kind_refusal_names_clearable_properties(self):
        self.fixture('<InputField name="Text" id="1"><DataPath>Code</DataPath>'
                     '<MaxWidth>40</MaxWidth><MinWidth>0</MinWidth><ChoiceListButton>true</ChoiceListButton>'
                     '<AvailableTypes><v8:Type>xs:string</v8:Type></AvailableTypes></InputField>')
        source = self.root / self.data["path"] / "Ext/Form.xml"
        source.write_bytes(source.read_bytes().replace(
            b"</Attributes>", b'<Attribute name="Code" id="2"><Type><Type>xs:string</Type></Type></Attribute></Attributes>'))
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        args = dict(refs=[state["children"][0]["ref"]], revision=state["revision"])
        change = [dict(name="ElementKind", value="RadioButtonField")]
        denied = self.ask(PROPS, self.root.name, formPath=self.form, **args, changes=change)
        props = {p["key"]: p for p in self.request(PROPS, **args)["properties"]}
        reset = []
        for key in ("MaxWidth", "MinWidth", "ChoiceListButton", "AvailableTypes"):
            self.assertIn(key, denied["error"])
            self.assertFalse(props[key]["readOnly"])
            reset.append(dict(name=key, value=props[key]["default"]))
        args["revision"] = self.request(PROPS, **args, changes=reset)["revision"]
        self.request(PROPS, **args, changes=change)
        self.assertEqual(xml(source).findtext("ChildItems/RadioButtonField/DataPath"), "Code")

    def test_tool_describes_inverted_content_change(self):
        guide, = self.call(("get_tool_guide", dict(toolName=PROPS)))
        for part in ("EnableContentChange", "XML", "true", "false"):
            self.assertIn(part, guide["description"])

    def test_saved_nested_values_keep_shape(self):
        self.fixture('<InputField name="Entry" id="1"><AvailableTypes><v8:Type>xs:string</v8:Type>'
                     '<v8:Type>xs:boolean</v8:Type></AvailableTypes><!--keep--></InputField>'
                     '<Button name="Run" id="2"><Parameter type="string">A</Parameter></Button>')
        self.attach("configuration", self.root)
        source = self.root / self.data["path"] / "Ext/Form.xml"
        state = self.request(SNAPSHOT)
        args = dict(refs=[state["children"][0]["ref"]], revision=state["revision"])
        props = {p["key"]: p for p in self.request(PROPS, **args)["properties"]}
        self.assertFalse(props["AvailableTypes"]["readOnly"])
        parts = json.loads(props["AvailableTypes"]["value"])
        self.assertEqual(list(parts.values()), ["xs:string", "xs:boolean"])
        before = source.read_bytes()
        denied = self.ask(PROPS, self.root.name, formPath=self.form, **args,
                          changes=[dict(name="AvailableTypes", value='{"other":"xs:decimal"}')])
        self.assertIn("error", denied)
        self.assertEqual(source.read_bytes(), before)
        parts[next(iter(parts))] = "xs:decimal"
        saved = self.request(PROPS, **args, changes=[dict(name="AvailableTypes", value=json.dumps(parts))])
        self.assertEqual(source.read_bytes(), before.replace(b">xs:string</v8:Type>", b">xs:decimal</v8:Type>"))
        args.update(refs=[state["children"][1]["ref"]], revision=saved["revision"])
        saved = self.request(PROPS, **args, changes=[dict(name="Parameter", value="A & <B>")])
        self.assertIn(b'<Parameter type="string">A &amp; &lt;B&gt;</Parameter>', source.read_bytes())
        args.update(revision=saved["revision"])
        self.request(PROPS, **args, changes=[dict(name="Parameter", value="")])
        self.assertNotIn(b"<Parameter", source.read_bytes())

    def test_reset_saved_default_in_palette(self):
        self.fixture('<InputField name="Entry" id="1"><MaxWidth>40</MaxWidth>'
                     '<MinWidth>0</MinWidth><!--keep--></InputField>')
        source = self.root / self.data["path"] / "Ext/Form.xml"
        with reader(self.root) as url, sync_playwright() as playwright:
            browser = launch(playwright, headless=True)
            try:
                page = browser.new_page(viewport={"width": 1520, "height": 950})
                page.set_default_timeout(8000)
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", self.data["path"] + ".xml")
                page.locator("#outline .part").get_by_text("Entry", exact=True).click()
                if not page.locator("#palette").is_visible():
                    page.dispatch_event("#panelToggle", "click")
                for key in ("MaxWidth", "MinWidth"):
                    reset = page.locator(f'#palette [data-key="{key}"] .resetProperty')
                    reset.click()
                    page.evaluate("historyStep(false)")
                    expect(reset).to_be_visible()
                    page.evaluate("historyStep(true)")
                    expect(reset).to_be_hidden()
                page.click("#save")
                page.wait_for_function("!active.dirty && !active.saving")
                self.assertIn(b'<InputField name="Entry" id="1"><!--keep--></InputField>', source.read_bytes())
            finally:
                browser.close()

    def test_designer_labels_and_empty_value_table(self):
        self.fixture('<Table name="Grid" id="1"><DataPath>Rows</DataPath></Table>'
                     '<TrackBarField name="Slider" id="2"/>'
                     '<PlannerField name="Plan" id="3"/>'
                     '<InputField name="Tags" id="4"><DataPath>Values</DataPath></InputField>')
        source = self.root / self.data["path"] / "Ext/Form.xml"
        attrs = (b'<Attribute name="Rows" id="2"><Type><Type>v8:ValueTable</Type></Type></Attribute>'
                 b'<Attribute name="Values" id="3"><Type><Type>v8:ValueListType</Type></Type></Attribute>')
        source.write_bytes(source.read_bytes().replace(b"</Attributes>", attrs + b"</Attributes>"))
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        labels = {}
        for item in state["children"]:
            args = dict(refs=[item["ref"]], revision=state["revision"])
            props = {p["key"]: p for p in self.request(PROPS, **args)["properties"]}
            labels.update({key: p["label"] for key, p in props.items()})
            if item["name"] == "Grid":
                self.assertTrue(props["Autofill"]["readOnly"])
                self.assertFalse(props["InitialListView"]["readOnly"])
        self.assertEqual(labels["Step"], "Шаг")
        self.assertEqual(labels["DimensionItemHyperlink"], "Гиперссылка элемента измерения")
        self.assertEqual(labels["InitialListView"], "Начальное отображение списка")
        self.assertEqual(labels["InitialTreeView"], "Начальное отображение дерева")
        self.assertEqual(labels["MultipleValuePictureShape"], "Фигура картинки множественного значения")
        self.assertEqual(labels["MultipleValuePictureSize"], "Размер картинки множественного значения")

    def test_numeric_input_and_switch_palette(self):
        self.fixture('<InputField name="Count" id="1"><DataPath>Number</DataPath></InputField>'
                     '<RadioButtonField name="Radio" id="2"><DataPath>Number</DataPath></RadioButtonField>')
        source = self.root / (self.data["path"] + "/Ext/Form.xml")
        source.write_bytes(source.read_bytes().replace(
            b"</Attributes>", b'<Attribute name="Number" id="2"><Type><Type>xs:decimal</Type></Type></Attribute></Attributes>'))
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        number, radio = state["children"]
        fields = self.request(PROPS, refs=[number["ref"]], revision=state["revision"])
        keys = [p["key"] for p in fields["properties"]]
        self.assertIn("MinValue", keys)
        self.assertIn("MarkNegatives", keys)
        self.assertNotIn("PasswordMode", keys)
        self.assertNotIn("Mask", keys)
        args = dict(refs=[radio["ref"]], revision=state["revision"])
        self.assertNotIn("BackColor", {p["key"] for p in self.request(PROPS, **args)["properties"]})
        self.request(PROPS, **args, changes=[dict(name="RadioButtonType", value="Tumbler")])
        state = self.request(SNAPSHOT)
        fresh = self.request(PROPS, revision=state["revision"], refs=[state["children"][1]["ref"]])
        self.assertEqual(next(p["editor"] for p in fresh["properties"] if p["key"] == "BackColor"), "color")

    def test_rejected_edits_do_not_write(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        first, second = [n["ref"] for n in state["children"]]
        args = dict(projectName=self.root.name, formPath=self.form, revision=state["revision"])
        ordinary = dict(name="Visible", value=False)
        change = dict(name="ElementKind", value="LabelField")
        edit = dict(args, refs=[first], changes=[change])
        multiple = dict(edit, refs=[first, second])
        self.assertNotIn("ElementKind", {p["key"] for p in self.request(
            PROPS, refs=multiple["refs"], revision=state["revision"])["properties"]})
        before = files(self.root)
        invalid = [
            (PROPS, multiple),
            (PROPS, dict(edit, revision="obsolete")),
            (PROPS, dict(edit, changes=[ordinary, change])),
            (PROPS, dict(edit, changes=[dict(change, value="PictureDecoration")])),
            (PROPS, dict(edit, changes=[dict(change, value="__proto__")])),
            (PROPS, dict(edit, changes=[dict(name="DataPath", value=name())])),
            (ADD, dict(args, kind="CheckBoxField", dataPath=self.path)),
        ]
        for call, result in zip(invalid, self.call(*invalid), strict=True):
            with self.subTest(call=call):
                self.assertIn("error", result)
        self.assertEqual(files(self.root), before)
