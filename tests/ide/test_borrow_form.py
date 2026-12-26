"""Projected list forms and the metadata needed by a partial extension import."""

import os
from unittest.mock import patch

from test_mcp_modules import McpArea, PURPOSE
from check_extension_borrow import describe, descriptor, files
from check_forms import write
from extension_forms import borrowed_form_xml, refresh
from metadata import xml


FORM = "Catalogs/Краски/Forms/Палитра"
BODY = FORM + "/Ext/Form.xml"
MODULE = FORM + "/Ext/Form/Module.bsl"
FQN = "Catalog.Краски.Form.Палитра"
BOOLEAN = "<Type><v8:Type>xs:boolean</v8:Type></Type>"
OPTIONS = {"Показать": "Constant.Флаг", "Сияние": "Catalog.Краски.Attribute.Блеск",
           "Видимость": "InformationRegister.Цены.Resource.Виден"}


def listing(commands):
    excluded = "".join(f"<ExcludedCommand>{name}</ExcludedCommand>" for name in commands)
    options = "".join(f"<Item>FunctionalOption.{name}</Item>" for name in OPTIONS)
    return f"""<Form xmlns:v8="v8" xmlns:xr="xr" version="2.21">
    <CommandSet>{excluded}</CommandSet><AutoCommandBar name="Панель" id="-1"/>
    <ChildItems><Table name="Таблица" id="1"><DataPath>Список</DataPath>
    <ChildItems><LabelField name="Цвет" id="2"><DataPath>Список.Description</DataPath>
    <UserVisible><xr:Common>false</xr:Common><xr:Value name="Role.Колорист">true</xr:Value></UserVisible>
    </LabelField></ChildItems></Table>
    <Button name="Проба" id="3"><UserVisible><xr:Common>true</xr:Common>
    <xr:Value name="Role.Колорист">false</xr:Value></UserVisible></Button></ChildItems>
    <Attributes><Attribute name="Список" id="1"><Type><v8:Type>cfg:DynamicList</v8:Type></Type>
    <MainAttribute>true</MainAttribute><FunctionalOptions>{options}</FunctionalOptions>
    <Settings><MainTable>Catalog.Краски</MainTable></Settings></Attribute></Attributes>
    <Commands><Command name="Проба" id="1"><FunctionalOptions>
    <Item>FunctionalOption.ТолькоКоманда</Item></FunctionalOptions></Command></Commands></Form>"""


class BorrowForm(McpArea):
    def setUp(self):
        super().setUp()
        self.src, self.ext = self.folder / "Основа", self.folder / "Дополнение"
        options = "".join(f"<FunctionalOption>{name}</FunctionalOption>" for name in OPTIONS)
        describe(self.src, "Configuration.xml", descriptor("Configuration", "Основа", children=options +
                 "<Catalog>Краски</Catalog><InformationRegister>Цены</InformationRegister><Constant>Флаг</Constant>"
                 "<Role>Колорист</Role>"))
        describe(self.ext, "Configuration.xml", descriptor("Configuration", "Дополнение", PURPOSE))
        describe(self.src, "Catalogs/Краски.xml", descriptor("Catalog", "Краски", children=
                 descriptor("Attribute", "Блеск", BOOLEAN) + "<Form>Палитра</Form>"))
        describe(self.src, "InformationRegisters/Цены.xml", descriptor("InformationRegister", "Цены", children=
                 descriptor("Resource", "Виден", BOOLEAN) + descriptor("Resource", "Другой", BOOLEAN)))
        describe(self.src, "Constants/Флаг.xml", descriptor("Constant", "Флаг", BOOLEAN))
        describe(self.src, "Roles/Колорист.xml", descriptor("Role", "Колорист"))
        for name, location in OPTIONS.items():
            describe(self.src, f"FunctionalOptions/{name}.xml",
                     descriptor("FunctionalOption", name, f"<Location>{location}</Location>"))
        describe(self.src, FORM + ".xml", descriptor("Form", "Палитра", "<FormType>Managed</FormType>"))
        write(self.src, BODY, listing(["Create", "Refresh"]))
        write(self.src, MODULE, "")
        self.attach("configuration", self.src)
        self.target = self.attach("extension", self.ext, owner="main")

    def add(self, **args):
        result = self.ask("borrow_metadata", **args)
        self.assertTrue(result.get("created"), result)
        return xml(self.ext / BODY)

    def test_tool_enums(self):
        names = self.call(("get_server_status", {}))[0]["tools"]
        self.assertIn("borrow_metadata", names)
        guides = self.call(*[("get_tool_guide", dict(toolName=name)) for name in names])

        def check(value):
            if isinstance(value, dict):
                self.assertNotIn("", value.get("enum", []), name)
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)

        for name, guide in zip(names, guides, strict=True):
            check(guide["schema"])

    def test_minimal_module(self):
        picture = BODY[:-4] + "/Items/Проба/Picture.png"
        button = '<Button name="Проба" id="3">'
        write(self.src, BODY, listing(["Create", "Close"]).replace(
            button, button + "<Picture><xr:Abs>Picture.png</xr:Abs></Picture>"))
        write(self.src, picture, "Картинка")
        before = files(self.src)
        reply = self.ask("borrow_metadata", modulePath=MODULE)
        self.assertCountEqual(reply["files"], ["Configuration.xml", "Catalogs/Краски.xml", FORM + ".xml", BODY, MODULE])
        self.assertEqual(reply["fileCount"], 5)
        self.assertEqual(reply["objects"], ["Catalog.Краски", FQN])
        form = xml(self.ext / BODY)
        for part in (form, form.find("BaseForm")):
            self.assertIsNone(part.find("CommandSet"))
            self.assertIsNone(part.find("Attributes/Attribute"))
            self.assertIsNone(part.find("ChildItems"))
            self.assertEqual(part.find("AutoCommandBar").get("id"), "-1")
        self.assertFalse((self.ext / "FunctionalOptions").exists())
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertEqual(state["origin"], "borrowed")
        self.assertFalse(state["extensionForm"]["outdated"])
        self.assertEqual(state["children"], [])
        self.add(fqn=FQN)
        self.assertEqual((self.ext / BODY).read_bytes(), borrowed_form_xml(self.src / BODY, "Form"))
        self.assertEqual(self.text(self.ext, picture), "Картинка")
        self.assertEqual(files(self.src), before)

    def test_minimal_editor_interception(self):
        write(self.src, MODULE, "&НаКлиенте\nПроцедура ПриОткрытии(Отказ)\nКонецПроцедуры\n")
        with self.page() as page:
            self.open_module(page, MODULE)
            page.evaluate("jumpLine(2)")
            page.keyboard.press("Alt+Shift+F2")
            page.click("#wsApply")
            page.wait_for_function("path => active?.path === path && active.dirty", arg=f"@{self.target}/{MODULE}")
            self.assertIn('&После("ПриОткрытии")', page.evaluate("editor.getValue()"))
            page.keyboard.press("ControlOrMeta+s")
            page.wait_for_function("!active.dirty && !active.saving")
            page.evaluate("async path => { await show(await resolveFileNode(path), 'form'); }",
                          f"@{self.target}/{FORM}.xml")
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.assertFalse(page.evaluate("active.doc.extensionForm.outdated"))
            self.assertIsNone(xml(self.ext / BODY).find("BaseForm/ChildItems"))
            self.assertIn("Заимствован только модуль", page.inner_text("#extensionFormStatus"))
            module = (self.ext / MODULE).read_bytes()
            page.get_by_role("button", name="Добавить разметку").click()
            page.wait_for_function("active?.doc?.extensionForm && !active.doc.extensionForm.minimal")
            self.assertIn("Основа актуальна", page.inner_text("#extensionFormStatus"))
            self.assertIn("Таблица", page.inner_text("#outline"))
            self.assertEqual(xml(self.ext / BODY).findtext("BaseForm/ChildItems/Table/DataPath"), "Список")
            self.assertEqual((self.ext / MODULE).read_bytes(), module)

    def test_minimal_form_in_english(self):
        from test_language import shot

        with patch.dict(os.environ, BETTER_TOOLS_LANGUAGE="1", ONEC_SYSTEM_LANGUAGE="en"):
            self.add(modulePath=MODULE)
            reply = self.ask("borrow_metadata", modulePath=MODULE)
            self.assertIn("Чтобы исправить ранее заимствованную форму", reply["hint"])
            with self.page() as page:
                page.evaluate("async path => { await show(await resolveFileNode(path), 'form'); }",
                              f"@{self.target}/{FORM}.xml")
                page.wait_for_function("active?.mode === 'form' && active.ready")
                self.assertIn("Only the module was adopted", page.inner_text("#extensionFormStatus"))
                button = page.get_by_role("button", name="Add layout")
                self.assertEqual(button.get_attribute("title"), "Add the form items and the fields they use to the extension")
                shot(page, "add-layout")
                button.click()
                page.wait_for_function("active?.doc?.extensionForm && !active.doc.extensionForm.minimal")
                self.assertIn("Base form up to date", page.inner_text("#extensionFormStatus"))
                self.assertIn("Таблица", page.inner_text("#outline"))

    def test_minimal_interception_with_english_annotations(self):
        write(self.src, MODULE, "&AtClient\nProcedure ReadData()\nEndProcedure\n")

        def intercept(call):
            self.open_module(page, MODULE)
            page.evaluate("jumpLine(2)")
            page.keyboard.press("Alt+Shift+F2")
            page.check(f'input[name="callType"][value="{call}"]')
            page.click("#wsApply")
            page.wait_for_selector("#wsDialog", state="hidden")
            self.assertEqual(page.evaluate("active.path"), f"@{self.target}/{MODULE}")
            return page.evaluate("editor.getValue()")

        with self.page() as page:
            for call, word, alias in (("instead", "Вместо", "Around"),
                                      ("controlled", "ИзменениеИКонтроль", "ChangeAndValidate")):
                with self.subTest(alias=alias):
                    text = intercept(call)
                    self.assertIn(f'&{word}("ReadData")', text)
                    self.assertIsNone(xml(self.ext / BODY).find("BaseForm/ChildItems"))
                    translated = text.replace("&" + word, "&" + alias)
                    page.evaluate("text => editor.setValue(text)", translated)
                    self.assertEqual(intercept(call), translated)

    def test_minimal_local_title(self):
        def titled(raw, title):
            value = f"<Title><v8:item><v8:lang>ru</v8:lang><v8:content>{title}</v8:content></v8:item></Title>"
            return raw.replace("<AutoCommandBar", value + "<AutoCommandBar", 1)

        write(self.src, BODY, titled(listing(["Create"]), "Основа"))
        self.add(modulePath=MODULE, mainAttribute="")
        write(self.ext, BODY, titled(self.text(self.ext, BODY), "Свой"))
        form = self.add(fqn=FQN)
        self.assertEqual(form.findtext("Title/item/content"), "Свой")
        self.assertEqual(form.findtext("BaseForm/Title/item/content"), "Основа")

    def test_refresh_old_form(self):
        self.add(fqn=FQN, mainAttribute="")
        old = self.text(self.ext, BODY).replace("<AutoCommandBar",
              "<CommandSet><ExcludedCommand>Create</ExcludedCommand></CommandSet><AutoCommandBar")
        write(self.ext, BODY, old)
        for args in (dict(modulePath=MODULE), dict(fqn=FQN, mainAttribute="")):
            reply = self.ask("borrow_metadata", **args)
            self.assertIn("refresh_form", reply.get("hint", ""))
            self.assertEqual(self.text(self.ext, BODY), old)
        state = self.ask("get_form_layout_snapshot", formPath=FQN)
        self.assertTrue(state["extensionForm"]["outdated"])
        result = self.ask("refresh_form", formPath=FQN, revision=state["revision"], stamp=state["stamp"])
        self.assertTrue(result.get("updated"), result)
        self.assertNotIn("ExcludedCommand", self.text(self.ext, BODY))

    def test_minimal_upgrade_keeps_edits(self):
        self.add(modulePath=MODULE)
        write(self.ext, MODULE, "// Правка")
        local = '<ChildItems><LabelDecoration name="Своё" id="1"/></ChildItems>'
        write(self.ext, BODY, self.text(self.ext, BODY).replace("<Attributes/>", local + "<Attributes/>", 1))

        def unchanged():
            before = files(self.ext)
            again = self.ask("borrow_metadata", modulePath=MODULE)
            self.assertFalse(again["created"])
            self.assertEqual(files(self.ext), before)
            self.assertEqual((again.get("fileCount"), again.get("objects")), (0, []))

        unchanged()
        form = self.add(modulePath=MODULE, mainAttribute="Form")
        self.assertIsNotNone(form.find("ChildItems/LabelDecoration"))
        self.assertIsNone(form.find("BaseForm/ChildItems/LabelDecoration"))
        self.assertEqual(form.findtext("ChildItems/Table/DataPath"), "Список")
        self.assertEqual(self.text(self.ext, MODULE), "// Правка")
        unchanged()

    def test_minimal_owner_and_explicit_modes(self):
        owner = "Catalogs/Краски.xml"
        describe(self.src, owner, descriptor("Catalog", "Краски",
                 "<Owners><xr:Item>Catalog.Основа</xr:Item></Owners>", descriptor("Attribute", "Запас", BOOLEAN) +
                 descriptor("Attribute", "Блеск", BOOLEAN) + "<Form>Палитра</Form>"))
        config = "Configuration.xml"
        write(self.src, config, self.text(self.src, config).replace("<ChildObjects>",
              "<ChildObjects><Catalog>Основа</Catalog>", 1))
        describe(self.src, "Catalogs/Основа.xml", descriptor("Catalog", "Основа"))
        self.add(modulePath=MODULE)
        self.assertFalse((self.ext / "Catalogs/Основа.xml").exists())
        reply = self.ask("borrow_metadata", modulePath=MODULE, mainAttribute="Form")
        self.assertIn("Catalog.Основа", reply["objects"])
        self.assertIn("Catalog.Краски.Attribute.Блеск", reply["objects"])
        self.assertNotIn("Catalog.Краски.Attribute.Запас", reply["objects"])
        reply = self.ask("borrow_metadata", fqn=FQN, mainAttribute="All")
        self.assertEqual(reply["objects"], ["Catalog.Краски.Attribute.Запас"])
        self.assertEqual(reply["files"], [owner])

    def test_minimal_ignores_missing_links_until_requested(self):
        source = listing(["Create"]).replace("<UserVisible>",
                 "<BackColor>style:Краска</BackColor><Picture><xr:Ref>CommonPicture.Образец</xr:Ref></Picture><UserVisible>")
        write(self.src, BODY, source.replace("</Button>", "<Picture><xr:Abs>Picture.png</xr:Abs></Picture></Button>"))
        result = self.ask("borrow_metadata", modulePath=MODULE)
        self.assertTrue(result.get("created"), result)
        before = files(self.ext)
        result = self.ask("borrow_metadata", modulePath=MODULE, mainAttribute="All")
        for name in ("StyleItem.Краска", "CommonPicture.Образец", "Проба/Picture.png"):
            self.assertIn(name, result.get("error", ""))
        self.assertEqual(files(self.ext), before)

    def test_report_paths_follow_attributes(self):
        source = self.src / BODY
        write(self.src, BODY, """<Form version="2.21" xmlns:v8="v8">
        <CommandSet><ExcludedCommand>Generate</ExcludedCommand></CommandSet>
        <ReportResult>Итог</ReportResult><DetailsData>Расшифровка</DetailsData>
        <ReportFormType>Main</ReportFormType><AutoCommandBar name="Панель" id="-1"/>
        <Attributes><Attribute name="Объект" id="1"><Type><v8:Type>cfg:ReportObject.Оттенки</v8:Type></Type>
        <MainAttribute>true</MainAttribute></Attribute>
        <Attribute name="Итог" id="2"/><Attribute name="Расшифровка" id="3"/></Attributes></Form>""")
        shell = borrowed_form_xml(source)
        for part in (xml(shell), xml(shell).find("BaseForm")):
            self.assertIsNone(part.find("ReportResult"))
            self.assertIsNone(part.find("DetailsData"))
            self.assertEqual(part.findtext("CommandSet/ExcludedCommand"), "Generate")
        first = borrowed_form_xml(source, existing=shell, form_attribute="Итог")
        self.assertEqual(xml(first).findtext("ReportResult"), "Итог")
        self.assertIsNone(xml(first).find("DetailsData"))
        full = borrowed_form_xml(source, "Form", shell)
        self.assertEqual(full, borrowed_form_xml(source, "Form"))
        self.assertEqual(xml(full).findtext("BaseForm/DetailsData"), "Расшифровка")

    def test_local_command_set_is_kept(self):
        source = self.src / BODY
        write(self.src, BODY, listing(["Close", "Create"]))
        shell = borrowed_form_xml(source)
        edited = shell.replace(b">Close<", b">Help<", 1)
        merged = xml(borrowed_form_xml(source, "Form", edited))
        self.assertEqual([c.text for c in merged.find("CommandSet")], ["Help"])
        self.assertEqual([c.text for c in merged.find("BaseForm/CommandSet")], ["Close", "Create"])

    def test_role_overrides(self):
        form = self.add(fqn=FQN)
        for part in (form, form.find("BaseForm")):
            self.assertIsNone(part.find("ChildItems/Button/UserVisible"))
            visibility = part.find("ChildItems/Table/ChildItems/LabelField/UserVisible")
            self.assertEqual(visibility.findtext("Common"), "false")
            self.assertIsNone(visibility.find("Value"))
        self.assertFalse((self.ext / "Roles").exists())

    def test_attribute_and_column_roles(self):
        def setting(key, common, override):
            return (f'<{key}><xr:Common>{common}</xr:Common>'
                    f'<xr:Value name="Role.Колорист">{override}</xr:Value></{key}>')

        rights = setting("View", "false", "true") + setting("Edit", "true", "false")
        table = ('<Attribute name="Пробники" id="2"><Type><v8:Type>v8:ValueTable</v8:Type></Type>'
                 + setting("View", "true", "false") + setting("Edit", "false", "true")
                 + '<Columns><Column name="Тон" id="1">' + BOOLEAN + rights + '</Column></Columns></Attribute>')
        source = listing([]).replace("<MainAttribute>", rights + "<MainAttribute>")
        source = source.replace("</Attributes>", table + "</Attributes>").replace(
            "</Button>", '</Button><Table name="Пробы" id="4"><DataPath>Пробники</DataPath></Table>')
        write(self.src, BODY, source.replace("</Command>", setting("Use", "false", "true") + "</Command>"))
        form = self.add(fqn=FQN)
        self.assertNotIn("Role.", self.text(self.ext, BODY))
        for part in (form, form.find("BaseForm")):
            self.assertIsNone(part.find("Commands"))
            main, rows = part.findall("Attributes/Attribute")
            for node in (main, rows.find("Columns/Column")):
                self.assertEqual(node.findtext("View/Common"), "false")
                self.assertIsNone(node.find("Edit"))
            self.assertEqual(rows.findtext("Edit/Common"), "false")
            self.assertIsNone(rows.find("View"))

    def test_options_and_storage(self):
        before = files(self.src)
        form = self.add(fqn=FQN)
        for name, location in OPTIONS.items():
            path = self.ext / f"FunctionalOptions/{name}.xml"
            self.assertTrue(path.is_file(), name)
            option = xml(path)[0]
            self.assertEqual(option.findtext("Properties/Location"), location)
        self.assertEqual(xml(self.ext / "Constants/Флаг.xml")[0].findtext("Properties/Type/Type"), "xs:boolean")
        for path, tag, name in (("Catalogs/Краски.xml", "Attribute", "Блеск"),
                                ("InformationRegisters/Цены.xml", "Resource", "Виден")):
            fields = xml(self.ext / path)[0].findall("ChildObjects/" + tag)
            self.assertEqual([f.findtext("Properties/Name") for f in fields], [name])
        for part in (form, form.find("BaseForm")):
            self.assertEqual([e.text for e in part.findall("Attributes/Attribute/FunctionalOptions/Item")],
                             ["FunctionalOption." + name for name in OPTIONS])
        self.assertEqual(self.ask("borrow_metadata", fqn=FQN)["files"], [])
        self.assertEqual(files(self.src), before)

    def test_add_list_later(self):
        commands = ["Close", "Create", "CustomizeForm", "Help", "Refresh"]
        write(self.src, BODY, listing(commands))
        self.assertIn("refused", self.ask("borrow_metadata", fqn=FQN, mainAttribute="Unknown"))
        self.assertIn("error", self.ask("borrow_metadata", modulePath=MODULE, mainAttribute="Layout"))
        form = self.add(fqn=FQN, mainAttribute="Layout")
        for part in (form, form.find("BaseForm")):
            self.assertEqual([c.text for c in part.find("CommandSet")], ["Close", "CustomizeForm", "Help"])
        write(self.ext, MODULE, "// Правка")
        self.add(fqn=FQN)
        source = self.src / BODY
        merged = (self.ext / BODY).read_bytes()
        self.assertEqual(merged, borrowed_form_xml(source, "Form"))
        self.assertEqual(refresh(source, merged), merged)
        self.assertEqual(self.text(self.ext, MODULE), "// Правка")

    def test_missing_storage_does_not_publish(self):
        describe(self.src, "InformationRegisters/Цены.xml", descriptor("InformationRegister", "Цены"))
        before = files(self.ext)
        result = self.ask("borrow_metadata", fqn=FQN)
        self.assertIn(OPTIONS["Видимость"], result.get("error", ""))
        self.assertEqual(files(self.ext), before)
