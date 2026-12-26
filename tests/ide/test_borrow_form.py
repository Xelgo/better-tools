"""Projected list forms and the metadata needed by a partial extension import."""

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
        self.attach("extension", self.ext, owner="main")

    def add(self, **args):
        result = self.ask("borrow_metadata", **args)
        self.assertTrue(result.get("created"), result)
        return xml(self.ext / BODY)

    def test_module_without_list(self):
        form = self.add(modulePath=MODULE)
        for part in (form, form.find("BaseForm")):
            self.assertIsNone(part.find("CommandSet"))
            self.assertIsNone(part.find("Attributes/Attribute"))
            self.assertIsNone(part.find("ChildItems/Table/DataPath"))
        self.assertFalse((self.ext / "FunctionalOptions").exists())
        self.add(fqn=FQN)
        self.assertEqual((self.ext / BODY).read_bytes(), borrowed_form_xml(self.src / BODY, "Form"))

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
        form = self.add(modulePath=MODULE)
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
