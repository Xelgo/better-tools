"""The MCP palette, structure steps and form snapshot use the same reader."""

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
        self.root = self.folder / name()
        self.data = data = project(self.root)
        self.form = f"Document.{data['doc']}.Form.{data['form']}"
        self.path = f"{data['main']}.{data['attr']}"

    def request(self, tool, **args):
        result = self.ask(tool, self.root.name, formPath=self.form, **args)
        self.assertNotIn("error", result)
        self.assertNotIn("refused", result)
        return result

    def test_form_kind_and_path(self):
        self.attach("configuration", self.root)
        state = self.request(SNAPSHOT)
        path = state["dataPaths"][self.path]
        schema = self.call(("get_tool_guide", dict(toolName=ADD)))[0]["schema"]
        self.assertLessEqual(set(state["formFieldKinds"]), set(schema["properties"]["kind"]["enum"]))
        self.assertEqual(path["kind"], "InputField")
        self.assertIn("RadioButtonField", path["kinds"])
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
            button = page.locator('#palette [data-key="ChoiceList"] button')
            button.click()
            page.click("#addChoiceItem")
            page.click("#wsCancel")
            button.click()
            rows = page.locator("#formChoiceRows .formChoiceRow")
            expect(rows).to_have_count(0)
            for text in ("А", "Б"):
                page.click("#addChoiceItem")
                row = rows.last
                expect(row.locator("select option")).to_have_count(1)
                row.locator("input").first.fill(text)
                row.locator("input").last.fill("Выбор " + text)
            rows.last.locator("button").first.click()
            page.click("#wsApply")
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
        self.data = project(self.root, extra=f"<Role>{role}</Role>")
        self.form = f"Document.{self.data['doc']}.Form.{self.data['form']}"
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
