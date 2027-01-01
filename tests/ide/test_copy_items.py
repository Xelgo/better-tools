"""Copy placed controls, links and local pictures through the editor draft."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"))
import clipboard_data
from app import Conflict, document, revision, save
from check_forms import descriptor, expect, project, reader, sync_playwright, write
from incremental import VersionIndex
from managed_forms import list_settings
from metadata import Dump, xml
from storage import runtime, workspace_scope
from test_copy_attributes import edit, install_menu
from test_form_elements import OUTSIDE, TABLE
from test_key_layout import FIRE
from test_mcp_extension import support


BRIDGE = Path(__file__).resolve().parents[2] / "starter/native/src/bin/desktop/bridge.js"


def install_shell(page):
    """The real bridge of the Rust window on Linux, with the shell of the test instead of Rust.

    The shell of the test keeps the copy it is asked to write and answers a read with it, as the
    GTK selection of the window does.
    """
    page.add_script_tag(path=str(BRIDGE))
    page.evaluate("""origin => {
        const denied = async () => { throw new DOMException("Access denied", "NotAllowedError"); };
        Object.defineProperty(navigator, "clipboard", {value: {read: denied, write: denied}});
        window.messages = [];
        window.ipc = {postMessage: text => {
            const message = JSON.parse(text);
            messages.push(message);
            if (message.action !== "clipboard") return;
            const copy = window.written;
            btDesktop.reply(message.id, copy && copy.mime === message.data.mime ? copy.data : null);
        }};
        installBridge(origin, "key", false, null, false, "test", false, true, false, () => {});
    }""", page.url)


GROUP = """<UsualGroup name="Состав" id="10"><ChildItems>
<InputField name="Текущее" id="11"><DataPath>Items.Строки.CurrentData.Цена</DataPath>
<ChoiceParameterLinks><xr:Link><xr:Name>Отбор</xr:Name><xr:DataPath>Элементы.Строки.ТекущиеДанные.Цена</xr:DataPath></xr:Link></ChoiceParameterLinks>
<TypeLink><xr:DataPath>Образец</xr:DataPath><xr:LinkItem>0</xr:LinkItem></TypeLink>
<Events><Event name="OnChange">Обновить</Event></Events>
<ContextMenu name="ТекущееКонтекстноеМеню" id="12"/></InputField>
<Button name="Печать" id="13"><CommandName>Form.Command.Вывести</CommandName></Button>
</ChildItems></UsualGroup>"""
ITEMS = GROUP + TABLE.format(path="Данные").replace("<AutoCommandBar", "<RowPictureDataPath>Данные.Цена</RowPictureDataPath><AutoCommandBar") + OUTSIDE
ATTRS = """<Attribute name="Образец" id="2"><Type><v8:Type>xs:string</v8:Type></Type></Attribute>
<Attribute name="Данные" id="3"><Type><v8:Type>v8:ValueTable</v8:Type></Type>
<Columns><Column name="Цена" id="1"><Type><v8:Type>xs:decimal</v8:Type></Type></Column></Columns></Attribute>
<ConditionalAppearance><item><selection><item><field>Текущее</field></item></selection></item></ConditionalAppearance>"""
PICTURE = """<PictureDecoration name="Знак" id="80"><Picture><xr:Abs>Picture.png</xr:Abs></Picture>
<ExtendedTooltip name="ЗнакРасширеннаяПодсказка" id="81"/></PictureDecoration>
<InputField name="Код" id="82"><HeaderPicture><xr:Abs>HeaderPicture.png</xr:Abs></HeaderPicture></InputField>"""


def body(dump, path, **values):
    return dict(path=path, revision=revision(dump.path(path).read_bytes()), changes={}) | values


def paste(dump, path, data, **place):
    step = dict(element=dict(paste=data["paste"], **place))
    return body(dump, path, structure=dict(formSteps=[step]))


class CopyItems(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = folder / "Проект"
        self.form = project(self.root, ITEMS)["path"]
        self.rel = self.form + "/Ext/Form.xml"
        self.file = self.root / self.rel
        self.module = self.file.with_suffix("") / "Module.bsl"
        self.module.write_bytes("&НаКлиенте\r\nПроцедура Обновить(Элемент)\r\nКонецПроцедуры\r\n".encode("utf-8-sig"))
        raw = self.file.read_bytes().replace(b"</Attributes>", ATTRS.encode() + b"</Attributes>")
        self.file.write_bytes(raw.replace(b"</Commands>", '<Command name="Вывести" id="2"/></Commands>'.encode()))
        self.dump = Dump(self.root)

    def copy(self, *names, **values):
        return save(self.dump, body(self.dump, self.rel, copyItems=list(names), **values), True)

    def target(self, controls, extra=""):
        root = self.root.parent / "ДругойПроект"
        path = project(root, controls, extra)["path"] + "/Ext/Form.xml"
        return Dump(root), path

    def test_batch(self):
        data = self.copy("Текущее", "Состав", "Строки", "Добавить", "Панель", "Поиск")
        self.assertEqual(data["text"].splitlines()[:3], ["Состав", "\tТекущее", "\tПечать"])
        original = self.module.read_bytes()
        request = paste(self.dump, self.rel, data, before="Поле")
        result = save(self.dump, request)
        self.assertEqual(result["addedElement"], dict(names=["Состав1", "Строки1", "Добавить1", "Панель1", "Поиск1"], cleared=[]))
        root = xml(self.file)
        items = [n for n in root.find("ChildItems").iter() if n.get("id")]
        for key in ("name", "id"):
            self.assertEqual(len(items), len({n.get(key) for n in items}))
        by_name = {n.get("name"): n for n in items}
        self.assertIn("Текущее1КонтекстноеМеню", by_name)
        self.assertEqual(by_name["Строки1СтрокаПоиска"].findtext("AdditionSource/Item"), "Строки1")
        self.assertEqual(by_name["Поиск1"].findtext("AdditionSource/Item"), "Строки1")
        self.assertEqual(by_name["Панель1"].findtext("CommandSource"), "Item.Строки1")
        self.assertEqual(by_name["Добавить1"].findtext("CommandName"), "Form.Item.Строки1.StandardCommand.Add")
        self.assertEqual(by_name["Печать1"].findtext("CommandName"), "Form.Command.Вывести")
        field = by_name["Текущее1"]
        self.assertEqual(field.findtext("DataPath"), "Items.Строки1.CurrentData.Цена")
        self.assertEqual(field.findtext("ChoiceParameterLinks/Link/DataPath"), "Элементы.Строки1.ТекущиеДанные.Цена")
        self.assertEqual(field.findtext("Events/Event"), "Обновить")
        self.assertEqual(field.findtext("TypeLink/DataPath"), "Образец")
        self.assertEqual([f.text for f in root.iter("field")], ["Текущее"])
        self.assertEqual(self.module.read_bytes(), original)
        external = self.copy("Состав")
        save(self.dump, paste(self.dump, self.rel, external))
        self.assertEqual(xml(self.file).findtext('.//InputField[@name="Текущее2"]/DataPath'), "Items.Строки.CurrentData.Цена")

    def test_other_project(self):
        dump, path = self.target('<Pages name="Разделы" id="1"><ChildItems><Page name="Лист" id="2"/></ChildItems></Pages>')
        module = dump.path(path).with_suffix("") / "Module.bsl"
        before = module.read_bytes()
        menu = ('<ContextMenu name="Меню" id="90"><ChildItems><Button name="НоваяСтрока" id="91">'
                '<CommandName>Form.Item.Строки.StandardCommand.Add</CommandName></Button></ChildItems></ContextMenu>')
        bar = '<AutoCommandBar name="СтрокиПанель"'
        self.file.write_bytes(self.file.read_bytes().replace(bar.encode(), (menu + bar).encode()))
        data = self.copy("Состав", "Строки", "Добавить", "Панель")
        request = paste(dump, path, data, parent="Лист")
        preview = save(dump, request, True)
        message = " ".join(preview["addedElement"]["cleared"])
        for value in ("Items.Строки.CurrentData.Цена", "Образец", "Обновить", "Form.Command.Вывести", "Данные.Цена"):
            self.assertIn(value, message)
        for name in ("Добавить", "НоваяСтрока"):
            self.assertIn(name + " — Form.Item.Строки.StandardCommand.Add", preview["addedElement"]["cleared"])
        request["structure"]["formSteps"][0]["previewRevision"] = preview["previewRevision"]
        save(dump, request)
        form = xml(dump.path(path))
        page = form.find(".//Page")
        for tag in ("DataPath", "RowPictureDataPath", "TypeLink", "Link", "Event"):
            self.assertIsNone(page.find(".//" + tag))
        self.assertEqual([c.text for c in page.iter("CommandName")], ["0", "0", "0"])
        self.assertEqual(page.findtext(".//CommandSource"), "Item.Строки")
        self.assertEqual(module.read_bytes(), before)
        self.assertEqual(len(form.findall("Commands/Command")), 1)
        data = self.copy("Добавить", "Панель", "Поиск")
        # No table on this receiving form.
        other = '<Form><ChildItems/></Form>'
        dump.path(path).write_bytes(other.encode())
        save(dump, paste(dump, path, data))
        form = xml(dump.path(path))
        self.assertEqual(form.findtext(".//Button/CommandName"), "0")
        self.assertIsNone(form.find(".//AdditionSource"))
        self.assertIsNone(form.find(".//CommandSource"))

    def test_commands_require_the_right_target(self):
        commands = {"Запись": "Form.StandardCommand.WriteAndClose", "Создание": "Form.StandardCommand.Create",
                    "Склады": "Catalog.Склады.StandardCommand.OpenList"}
        buttons = "".join(f'<Button name="{name}" id="{i}"><CommandName>{value}</CommandName></Button>'
                          for i, (name, value) in enumerate(commands.items(), 70))
        self.file.write_bytes(self.file.read_bytes().replace(b"</ChildItems>", buttons.encode() + b"</ChildItems>", 1))
        data = self.copy(*commands, "Добавить", "Панель", "Закрыть")
        dump, path = self.target('<UsualGroup name="Строки" id="1"/>')
        file = dump.path(path)
        before = file.read_bytes()
        file.write_bytes('<Form><ChildItems><UsualGroup name="Строки" id="1"/></ChildItems></Form>'.encode())
        result = save(dump, paste(dump, path, data))
        expected = commands | {"Добавить": "Form.Item.Строки.StandardCommand.Add", "Панель": "Item.Строки"}
        self.assertCountEqual(result["addedElement"]["cleared"], [f"{n} — {v}" for n, v in expected.items()])
        form = xml(file)
        self.assertIsNone(form.find(".//CommandSource"))
        self.assertEqual(form.findtext('.//Button[@name="Закрыть"]/CommandName'), "Form.StandardCommand.Close")
        for name in (*commands, "Добавить"):
            self.assertEqual(form.findtext(f'.//Button[@name="{name}"]/CommandName'), "0")
        file.write_bytes(before)
        save(dump, paste(dump, path, data))
        self.assertEqual(xml(file).findtext('.//Button[@name="Запись"]/CommandName'), commands["Запись"])
        self.assertEqual(xml(file).findtext('.//Button[@name="Создание"]/CommandName'), "0")

    def test_document_commands_without_path(self):
        dump, path = self.target('<UsualGroup name="Группа" id="1"/>')
        file = dump.path(path)
        original = file.read_bytes()
        for kind in ("SpreadSheet", "Text", "Formatted", "HTML", "PDF"):
            with self.subTest(kind=kind):
                self.file.write_bytes(f"""<Form><ChildItems><{kind}DocumentField name="Рез" id="1"/>
                    <Button name="Печ" id="2"><CommandName>Form.Item.Рез.StandardCommand.Print</CommandName></Button>
                    <CommandBar name="Пан" id="3"><CommandSource>Item.Рез</CommandSource></CommandBar>
                    </ChildItems></Form>""".encode())
                data = self.copy("Рез", "Печ", "Пан")
                file.write_bytes(original)
                for target, rel, suffix in ((self.dump, self.rel, "1"), (dump, path, "")):
                    result = save(target, paste(target, rel, data))
                    self.assertEqual(result["addedElement"]["cleared"], [])
                    items = xml(target.path(rel)).find("ChildItems")
                    self.assertEqual(items[-2].findtext("CommandName"), f"Form.Item.Рез{suffix}.StandardCommand.Print")
                    self.assertEqual(items[-1].findtext("CommandSource"), "Item.Рез" + suffix)
                result = save(dump, paste(dump, path, self.copy("Печ", "Пан")))
                self.assertEqual(result["addedElement"]["cleared"], [])

    def test_main_attribute_commands(self):
        dump, path = self.target('<UsualGroup name="Группа" id="1"/>')
        for kind, commands in (("ConstantsSet", ["Write", "WriteAndClose"]), ("CatalogObject.Склады", ["Copy"])):
            buttons = "".join(f'<Button name="{c}" id="{i}"><CommandName>Form.StandardCommand.{c}</CommandName></Button>'
                              for i, c in enumerate(commands, 1))
            raw = f"""<Form><ChildItems>{buttons}</ChildItems><Attributes><Attribute name="Данные" id="1">
                <Type><Type>cfg:{kind}</Type></Type><MainAttribute>true</MainAttribute></Attribute></Attributes></Form>"""
            self.file.write_bytes(raw.encode())
            data = self.copy(*commands)
            result = save(self.dump, paste(self.dump, self.rel, data))
            self.assertEqual(result["addedElement"]["cleared"], [])
            if kind == "ConstantsSet":
                dump.path(path).write_bytes(raw.encode())
                self.assertEqual(save(dump, paste(dump, path, data))["addedElement"]["cleared"], [])

    def test_configuration_links(self):
        external = clipboard_data.link_checker(SimpleNamespace(external=True))
        self.assertTrue(external("StyleItem.Цвет1"))
        self.assertTrue(external("Catalog.Склады.Form.Выбор"))
        value = '<Value xsi:type="xr:DesignTimeRef">Enum.Виды.EnumValue.А</Value>'
        choice = f'<app:value xsi:type="FormChoiceListDesTimeValue"><Presentation/>{value}</app:value>'
        props = f"""<TextColor>style:Цвет1</TextColor><Font ref="style:Шрифт1" kind="StyleItem"/>
        <BackColor>style:FormBackColor</BackColor><ChoiceForm>Catalog.Склады.Form.Выбор</ChoiceForm>
        <ChoiceParameters><app:item name="Отбор.Вид">{choice}</app:item></ChoiceParameters>
        <ChoiceList><xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>
        <xr:Value xsi:type="FormChoiceListDesTimeValue"><Presentation/>{value}</xr:Value></xr:Item></ChoiceList>
        <UserVisible><xr:Common>true</xr:Common><xr:Value name="Role.Роль1">false</xr:Value></UserVisible>
        <AvailableTypes><v8:Type>cfg:CatalogRef.Склады</v8:Type></AvailableTypes>"""
        self.file.write_bytes(f"""<Form xmlns:xr="xr" xmlns:app="app" xmlns:v8="v8"
            xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><ChildItems>
            <InputField name="П" id="1">{props}</InputField>
            <Button name="Список" id="2"><CommandName>Catalog.Склады.StandardCommand.OpenList</CommandName></Button>
            </ChildItems></Form>""".encode())
        data = self.copy("П", "Список")
        self.assertEqual(save(self.dump, paste(self.dump, self.rel, self.copy("П")))["addedElement"]["cleared"], [])
        dump, path = self.target('<UsualGroup name="Группа" id="1"/>')
        file = dump.path(path)
        original = file.read_bytes()
        result = save(dump, paste(dump, path, data))
        missing = ["style:Цвет1", "style:Шрифт1", "Catalog.Склады.Form.Выбор", "Enum.Виды.EnumValue.А",
                   "Enum.Виды.EnumValue.А", "Role.Роль1", "cfg:CatalogRef.Склады"]
        self.assertCountEqual(result["addedElement"]["cleared"], ["П — " + v for v in missing] +
                              ["Список — Catalog.Склады.StandardCommand.OpenList"])
        field = xml(file).find(".//InputField")
        self.assertEqual([n.tag for n in field], ["BackColor", "UserVisible"])
        self.assertEqual(field.findtext("UserVisible/Common"), "true")
        self.assertIsNone(field.find("UserVisible/Value"))
        cfg = dump.path("Configuration.xml")
        extra = ("<StyleItem>Цвет1</StyleItem><StyleItem>Шрифт1</StyleItem><Catalog>Склады</Catalog>"
                 "<Role>Роль1</Role><Enum>Виды</Enum>")
        cfg.write_bytes(cfg.read_bytes().replace(b"</ChildObjects>", extra.encode() + b"</ChildObjects>"))
        write(dump.root, "Catalogs/Склады.xml", descriptor("Catalog", "Склады", "<Form>Выбор</Form>"))
        write(dump.root, "Enums/Виды.xml", descriptor("Enum", "Виды", "<EnumValue><Properties><Name>А</Name></Properties></EnumValue>"))
        file.write_bytes(original)
        self.assertEqual(save(dump, paste(dump, path, data))["addedElement"]["cleared"], [])
        self.assertEqual(len(xml(file).find(".//InputField")), 8)
        write(dump.root, "Enums/Виды.xml", descriptor("Enum", "Виды"))
        write(dump.root, "Catalogs/Склады.xml", descriptor("Catalog", "Склады"))
        file.write_bytes(original)
        self.assertCountEqual(save(dump, paste(dump, path, data))["addedElement"]["cleared"],
                              ["П — " + v for v in missing[2:5]])

    def test_mixed_choice_list(self):
        guid = "01234567-89ab-cdef-0123-456789abcdef"
        keep = ["Enum.Виды.EmptyRef", "Catalog.Склады.EmptyRef", "Catalog.Склады.Центр", guid, guid + "." + guid]
        drop = ["Enum.Нет.EmptyRef", "Enum.Виды.EnumValue.Нет", "Catalog.Нет.Центр"]
        values = keep[:1] + drop + keep[1:]
        choices = "".join(f"""<xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>
            <xr:Value xsi:type="FormChoiceListDesTimeValue"><Presentation/>
            <Value xsi:type="xr:DesignTimeRef">{v}</Value></xr:Value></xr:Item>""" for v in values)
        self.file.write_bytes(f"""<Form xmlns:xr="xr" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
            <ChildItems><InputField name="П" id="1"><ChoiceList>{choices}</ChoiceList></InputField></ChildItems>
            </Form>""".encode())
        data = self.copy("П")
        dump, path = self.target('<UsualGroup name="Группа" id="1"/>', "<Enum>Виды</Enum><Catalog>Склады</Catalog>")
        write(dump.root, "Enums/Виды.xml", descriptor("Enum", "Виды"))
        write(dump.root, "Catalogs/Склады.xml", descriptor("Catalog", "Склады"))
        for target, rel, expected, missing in ((self.dump, self.rel, values, []), (dump, path, keep, drop)):
            result = save(target, paste(target, rel, data))
            self.assertEqual(result["addedElement"]["cleared"], ["П — " + v for v in missing])
            field = xml(target.path(rel)).find("ChildItems")[-1]
            self.assertEqual([v.text for v in field.findall("ChoiceList/Item/Value/Value")], expected)

    def test_module_edits_after_paste(self):
        data = self.copy("Текущее")
        dump, path = self.target('<UsualGroup name="Группа" id="1"/>')
        module = dump.path(path).with_suffix("") / "Module.bsl"
        for present in (False, True):
            preview = save(dump, paste(dump, path, data), True)
            self.assertEqual(preview["clearedHandlers"], [] if present else ["обновить"])
            module.write_bytes(b"" if present else self.module.read_bytes())
            request = paste(dump, path, data, clearedHandlers=preview["clearedHandlers"])
            request["structure"]["formSteps"][0]["previewRevision"] = preview["previewRevision"]
            save(dump, request)
            field = xml(dump.path(path)).findall(".//InputField")[-1]
            self.assertEqual(field.findtext("Events/Event"), "Обновить" if present else None)

    def test_snapshot_kinds(self):
        data = self.copy("Поле")
        with self.assertRaisesRegex(ValueError, "буфера"):
            clipboard_data.unpack("member", data["paste"])
        with self.assertRaisesRegex(ValueError, "буфера"):
            save(self.dump, paste(self.dump, self.rel, dict(paste=clipboard_data.pack("member", {}))))

    def test_page_and_list(self):
        raw = f"""<Form xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" version="2.20">
        <ChildItems><Pages name="Разделы" id="1"><ChildItems><Page name="Лист" id="2"><ChildItems>
        <Table name="Отбор" id="3"><DataPath>Список</DataPath><RowPictureDataPath>Список.DefaultPicture</RowPictureDataPath>
        <ChildItems><LabelField name="Дата" id="4"><DataPath>Список.Date</DataPath></LabelField>
        <InputField name="Артикул" id="5"><DataPath>Список.Артикул</DataPath></InputField></ChildItems></Table>
        </ChildItems></Page></ChildItems></Pages></ChildItems>
        <Attributes><Attribute name="Список" id="1"><Type><Type>cfg:DynamicList</Type></Type>
        <MainAttribute>true</MainAttribute>{list_settings("Document." + self.form.split("/")[1])}</Attribute></Attributes></Form>"""
        self.file.write_bytes(raw.replace("\n", "\r\n").encode("utf-8-sig"))
        request = paste(self.dump, self.rel, self.copy("Лист"), parent="Разделы")
        result = save(self.dump, request)
        self.assertEqual(result["addedElement"]["cleared"], ["Артикул1 — Список.Артикул"])
        self.assertNotIn(b"\n", self.file.read_bytes().replace(b"\r\n", b""))
        page = xml(self.file).find('.//Page[@name="Лист1"]')
        self.assertEqual(page.findtext(".//RowPictureDataPath"), "Список.DefaultPicture")
        self.assertEqual(page.findtext(".//LabelField/DataPath"), "Список.Date")
        self.assertIsNone(page.find(".//InputField/DataPath"))

    def test_attribute_removed_after_copy(self):
        raw = """<Form><ChildItems><InputField name="Поле" id="1"><DataPath>Р</DataPath></InputField></ChildItems>
            <Attributes><Attribute name="Р" id="1"><Type><Type>xs:boolean</Type></Type></Attribute></Attributes></Form>"""
        self.file.write_bytes(raw.encode())
        data = self.copy("Поле")
        self.file.write_bytes(raw.replace('name="Р"', 'name="Другой"').encode())
        result = save(self.dump, paste(self.dump, self.rel, data))
        self.assertEqual(result["addedElement"]["cleared"], ["Поле1 — Р"])
        self.assertIsNone(xml(self.file).find('.//InputField[@name="Поле1"]/DataPath'))

    def test_commands_of_a_route_map(self):
        raw = """<Form><ChildItems><GraphicalSchemaField name="Карта" id="1"/><Button name="Печать" id="2">
            <CommandName>Form.Item.Карта.StandardCommand.Print</CommandName></Button></ChildItems></Form>"""
        self.file.write_bytes(raw.encode())
        result = save(self.dump, paste(self.dump, self.rel, self.copy("Печать")))
        self.assertEqual(result["addedElement"]["cleared"], [])
        self.assertEqual(xml(self.file).findtext('.//Button[@name="Печать1"]/CommandName'),
                         "Form.Item.Карта.StandardCommand.Print")

    def test_command_source_of_the_same_form(self):
        # A typical configuration has a panel with the commands of a group.
        raw = """<Form><ChildItems><UsualGroup name="Условия" id="1"/>
            <CommandBar name="Команды" id="3"><ChildItems><ButtonGroup name="Панель" id="2">
            <CommandSource>Item.Условия</CommandSource></ButtonGroup></ChildItems></CommandBar></ChildItems></Form>"""
        self.file.write_bytes(raw.encode())
        result = save(self.dump, paste(self.dump, self.rel, self.copy("Панель"), parent="Команды"))
        self.assertEqual(result["addedElement"]["cleared"], [])
        self.assertEqual(xml(self.file).findtext('.//ButtonGroup[@name="Панель1"]/CommandSource'), "Item.Условия")

    def test_table_command_after_attribute_removal(self):
        data = self.copy("Строки", "Добавить")
        self.file.write_bytes(self.file.read_bytes().replace(ATTRS.encode(), b""))
        result = save(self.dump, paste(self.dump, self.rel, data))
        cleared = result["addedElement"]["cleared"]
        self.assertIn("Строки1 — Данные", cleared)
        self.assertIn("Добавить1 — Form.Item.Строки.StandardCommand.Add", cleared)
        self.assertEqual(xml(self.file).findtext('.//Button[@name="Добавить1"]/CommandName'), "0")

    def test_paste_dynamic_list_reference_checks_column_kind(self):
        def form(path, items):
            source = list_settings("Document." + path.split("/")[1])
            return (f'<Form version="2.20" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                    f'<ChildItems>{items}</ChildItems><Attributes><Attribute name="Rows" id="1">'
                    f'<Type><Type>cfg:DynamicList</Type></Type>{source}</Attribute></Attributes></Form>').encode()

        items = ('<Table name="Grid" id="1"><DataPath>Rows</DataPath><ChildItems>'
                 '<LabelField name="Number" id="2"><DataPath>Rows.Ref.Number</DataPath></LabelField>'
                 '<CheckBoxField name="Flag" id="3"><DataPath>Rows.Ref.Date</DataPath></CheckBoxField>'
                 '</ChildItems></Table>')
        self.file.write_bytes(form(self.rel, items))
        data = self.copy("Grid")
        dump, path = self.target("")
        dump.path(path).write_bytes(form(path, ""))
        result = save(dump, paste(dump, path, data))
        table = xml(dump.path(path)).find("ChildItems/Table")
        self.assertEqual(table.findtext("ChildItems/LabelField/DataPath"), "Rows.Ref.Number")
        self.assertIsNone(table.find("ChildItems/CheckBoxField/DataPath"))
        self.assertEqual(result["addedElement"]["cleared"], ["Flag — Rows.Ref.Date"])

    def test_paste_value_list_uses_allowed_kinds(self):
        kinds = ("InputField", "LabelField", "Table", "CheckBoxField")
        items = "".join(f'<{kind} name="Item{i}" id="{i}"><DataPath>Values</DataPath></{kind}>'
                        for i, kind in enumerate(kinds, 1))
        attr = '<Attribute name="Values" id="1"><Type><Type>v8:ValueListType</Type></Type></Attribute>'
        template = '<Form><ChildItems>{}</ChildItems><Attributes>' + attr + '</Attributes></Form>'
        self.file.write_bytes(template.format(items).encode())
        data = self.copy("Item1", "Item2", "Item3", "Item4")
        dump, path = self.target("")
        dump.path(path).write_bytes(template.format("").encode())
        result = save(dump, paste(dump, path, data))
        controls = xml(dump.path(path)).find("ChildItems")
        self.assertEqual([item.findtext("DataPath") for item in controls], ["Values", "Values", "Values", None])
        self.assertEqual(result["addedElement"]["cleared"], ["Item4 — Values"])

    def test_same_form_keeps_paths_and_text(self):
        write(self.root, "AccumulationRegisters/Остатки.xml", descriptor("AccumulationRegister", "Остатки"))
        paths = ["Объект.Банк.Code", "Объект.Товары.Номенклатура.Code", "НаборКонстант.X",
                 "Период.StartDate", "КомпоновщикНастроек.Settings.Filter", "Магазины[0].Представление",
                 "Items.СписокЗначений.CurrentData.Value"]
        fields = "".join(f'<InputField name="Поле{i}" id="{i}"><DataPath>{path}</DataPath></InputField>'
                         for i, path in enumerate(paths, 1))
        raw = f"""<Form xmlns:v8="v8"><ChildItems><UsualGroup name="Группа" id="20">
        <Title><v8:item><v8:lang>ru</v8:lang><v8:content>Раз&#10;Два "три"</v8:content></v8:item></Title>
        <ChildItems>{fields}<Table name="СписокЗначений" id="30"><DataPath>Знач</DataPath>
        <ChildItems><InputField name="Колонка" id="31"><DataPath>Знач.Value</DataPath></InputField></ChildItems></Table>
        <PDFDocumentField name="Документ" id="40"><DataPath>Файл</DataPath></PDFDocumentField>
        <SearchStringAddition name="Поиск" id="41"><AdditionSource><Item>Документ</Item></AdditionSource></SearchStringAddition>
        <Table name="Таблица" id="50"><DataPath>Список</DataPath><ChildItems>
        <LabelField name="Источник" id="51"><DataPath>Список.Регистратор</DataPath></LabelField></ChildItems></Table>
        </ChildItems></UsualGroup></ChildItems>
        <Attributes><Attribute name="Знач" id="1"><Type><v8:Type>v8:ValueListType</v8:Type></Type></Attribute>
        <Attribute name="Файл" id="2"><Type><v8:Type>pdfdoc:PDFDocument</v8:Type></Type></Attribute>
        <Attribute name="Список" id="3"><Type><v8:Type>cfg:DynamicList</v8:Type></Type>
        <Settings><ManualQuery>true</ManualQuery><QueryText>ВЫБРАТЬ Д.Регистратор ИЗ РегистрНакопления.Остатки КАК Д</QueryText>
        <MainTable>AccumulationRegister.Остатки</MainTable></Settings>
        </Attribute>
        <Attribute name="Объект" id="4"><Type><v8:Type>cfg:DocumentObject.{self.form.split("/")[1]}</v8:Type></Type>
        <MainAttribute>true</MainAttribute></Attribute>
        <Attribute name="НаборКонстант" id="5"><Type><v8:Type>cfg:ConstantsSet</v8:Type></Type></Attribute>
        <Attribute name="Магазины" id="8"><Type><v8:Type>v8:ValueTable</v8:Type></Type></Attribute>
        <Attribute name="Период" id="6"><Type><v8:Type>v8:StandardPeriod</v8:Type></Type></Attribute>
        <Attribute name="КомпоновщикНастроек" id="7"><Type><v8:Type>dcsset:DataCompositionSettingsComposer</v8:Type></Type></Attribute>
        </Attributes></Form>"""
        self.file.write_bytes(raw.replace("\n", "\r\n").replace("&#10;", "\n").encode())
        result = save(self.dump, paste(self.dump, self.rel, self.copy("Группа")))
        self.assertIn("Список.Recorder", result["formPaths"])
        self.assertEqual(result["addedElement"]["cleared"], [])
        group = xml(self.file).find('.//UsualGroup[@name="Группа1"]')
        paths[-1] = "Items.СписокЗначений1.CurrentData.Value"
        self.assertEqual([n.text for n in group.iter("DataPath")],
                         paths + ["Знач", "Знач.Value", "Файл", "Список", "Список.Регистратор"])
        self.assertEqual(group.findtext(".//AdditionSource/Item"), "Документ1")
        self.assertEqual(self.file.read_bytes().count('Раз\nДва "три"'.encode()), 2)
        result = save(self.dump, paste(self.dump, self.rel, self.copy("Колонка"), parent="Таблица"))
        self.assertEqual(result["addedElement"]["cleared"], ["Колонка2 — Знач.Value"])

    def test_command_bar(self):
        data = self.copy("Закрыть")
        save(self.dump, paste(self.dump, self.rel, data, parent="Панель"))
        button = xml(self.file).find('.//CommandBar/ChildItems/Button')
        self.assertEqual(button.findtext("Type"), "CommandBarButton")
        self.assertEqual(button.findtext("CommandName"), "Form.StandardCommand.Close")

    def test_invalid_and_locked(self):
        data = self.copy("Состав", "Печать", "Добавить")
        with self.assertRaisesRegex(ValueError, "Состав.*Добавить"):
            save(self.dump, paste(self.dump, self.rel, data, parent="Строки"))
        with self.assertRaisesRegex(ValueError, "буфера"):
            save(self.dump, paste(self.dump, self.rel, dict(paste=data["paste"] + " ")))
        with self.assertRaisesRegex(ValueError, "заново"):
            self.copy("СтрокиСтрокаПоиска")
        support(self.root, self.form + ".xml", 0)
        request = paste(self.dump, self.rel, self.copy("Поле"))
        for preview in (True, False):
            with self.assertRaisesRegex(ValueError, "правилам поддержки"):
                save(self.dump, request, preview)

    def test_extension(self):
        shared = '<UsualGroup name="Основа" id="4"/>'
        base = '<BaseForm><ChildItems>' + shared + '<Button name="Своя1" id="90"/></ChildItems></BaseForm>'
        self.file.write_bytes(('<Form><ChildItems>' + shared + '<InputField name="Своя" id="5"/></ChildItems>' + base + '</Form>').encode())
        with self.assertRaisesRegex(ValueError, "Основа"):
            self.copy("Основа", "Своя")
        result = save(self.dump, paste(self.dump, self.rel, self.copy("Своя"), parent="Основа"))
        self.assertEqual(result["addedElement"]["names"], ["Своя2"])
        self.assertIn(base.encode(), self.file.read_bytes())
        self.assertGreater(int(xml(self.file).find('.//InputField[@name="Своя2"]').get("id")), 90)

    def test_reuse_picture_name_and_rollback(self):
        workspace = self.root.parent / "Область"
        self.enterContext(workspace_scope(SimpleNamespace(runtime=runtime(workspace), state={"projects": []})))
        self.file.write_bytes(f'<Form xmlns:xr="xr"><ChildItems>{PICTURE}</ChildItems></Form>'.encode())
        folder = self.module.parent / "Items"
        picture = folder / "Знак/Picture.png"
        picture.parent.mkdir(parents=True)
        picture.write_bytes(b"snapshot")
        data = self.copy("Знак")
        picture.write_bytes(b"before")
        doc = document(self.dump, self.rel, self.file.read_bytes())
        ref = next(n["id"] for n in doc["nodes"] if n["name"] == "Знак")
        request = paste(self.dump, self.rel, data)
        request["pictureStamps"] = doc["pictureStamps"]
        request["structure"]["formSteps"][0]["removed"] = [ref]
        with patch("app.commit", side_effect=Conflict("Сбой")), self.assertRaisesRegex(Conflict, "Сбой"):
            save(self.dump, request)
        self.assertEqual(picture.read_bytes(), b"before")
        save(self.dump, request)
        self.assertEqual(picture.read_bytes(), b"snapshot")
        leftover = folder / "Знак1/Picture.png"
        leftover.parent.mkdir()
        leftover.write_bytes(b"old")
        save(self.dump, paste(self.dump, self.rel, data))
        self.assertEqual(leftover.read_bytes(), b"snapshot")
        backups = runtime(workspace).glob("projects/**/Removed/**/Picture.png")
        self.assertCountEqual([file.read_bytes() for file in backups], [b"before", b"old"])
        self.assertFalse((self.root / ".metadata").exists())

    def test_rename_pasted_picture_then_edit_attributes(self):
        workspace = self.root.parent / "Область"
        self.enterContext(workspace_scope(SimpleNamespace(runtime=runtime(workspace), state={"projects": []})))
        self.file.write_bytes(f'<Form xmlns:xr="xr"><ChildItems>{PICTURE}</ChildItems></Form>'.encode())
        picture = self.module.parent / "Items/Знак/Picture.png"
        picture.parent.mkdir(parents=True)
        picture.write_bytes(b"snapshot")
        dump, path = self.target('<InputField name="Поле" id="1"/>')
        request = paste(dump, path, self.copy("Знак"))
        steps = request["structure"]["formSteps"]
        rename = dict(name="Знак", newName="Логотип")
        steps.append(dict(renameItem=rename))
        rename.update(moduleRevision=save(dump, request, True)["renameReview"]["revision"], selected=[])
        steps.extend([dict(attribute=dict(name="Флаг", type="boolean")),
                      dict(attributeType=dict(name="Флаг", type="string")),
                      dict(renameAttribute=dict(name="Флаг", newName="Подпись"))])
        draft = save(dump, request, True)
        self.assertIn("Items.Логотип", draft["layout"]["pictures"])
        save(dump, request)
        self.assertEqual(xml(dump.path(path)).findtext('.//Attribute[@name="Подпись"]/Type/Type'), "xs:string")
        folder = dump.path(path).with_suffix("") / "Items"
        self.assertEqual((folder / "Логотип/Picture.png").read_bytes(), picture.read_bytes())
        self.assertFalse((folder / "Знак").exists())

    def test_pictures(self):
        self.file.write_bytes(f'<Form xmlns:xr="xr"><ChildItems>{PICTURE}</ChildItems></Form>'.encode())
        with self.assertRaisesRegex(ValueError, "Знак.*Код"):
            self.copy("Код", "Знак")
        source = self.module.parent / "Items"
        for item in ("Знак/Picture.png", "Код/HeaderPicture.png"):
            file = source / item
            file.parent.mkdir(parents=True)
            file.write_bytes(item.encode())
        data = self.copy("Код", "Знак")
        file.write_bytes(b"changed")
        dump, path = self.target('<InputField name="Код" id="1"/>')
        target = dump.path(path).with_suffix("") / "Items"
        workspace = self.root.parent / "Область"
        self.enterContext(workspace_scope(SimpleNamespace(runtime=runtime(workspace), state={"projects": []})))
        request = paste(dump, path, data)
        preview = save(dump, request, True)
        self.assertTrue(preview["layout"]["pictures"]["Items.Знак"].startswith("data:image/png"))
        again = save(dump, dict(request, copyItems=["Знак"]), True)
        self.assertEqual(again["text"], "Знак")
        self.assertFalse(target.exists())
        with patch("app.commit", side_effect=Conflict("Сбой")), self.assertRaises(Conflict):
            save(dump, request)
        self.assertFalse(list(target.rglob("*.png")))
        descriptor = path.removesuffix("/Ext/Form.xml") + ".xml"
        uid = xml(dump.path(descriptor))[0].get("uuid")
        _, doc, _, form = descriptor[:-4].split("/")
        name = f"Document.{doc}.Form.{form}"
        index = VersionIndex('<ConfigDumpInfo><ConfigVersions>'
                             f'<Metadata name="{name}" id="{uid}" configVersion="1"/>'
                             f'<Metadata name="{name}.Form" id="layout" configVersion="1"/>'
                             '</ConfigVersions></ConfigDumpInfo>')
        previous = {key: revision(dump.path(key).read_bytes()) for key in (descriptor, path)}
        result = save(dump, request)
        self.assertEqual((target / "Код1/HeaderPicture.png").read_bytes(), "Код/HeaderPicture.png".encode())
        self.assertEqual((target / "Знак/Picture.png").read_bytes(), "Знак/Picture.png".encode())
        current = previous | {path: revision(dump.path(path).read_bytes())} | result["pictureStamps"]
        self.assertEqual(index.plan(dump.root, previous, current).dependencies, set(result["pictureStamps"]))
        self.assertFalse((dump.root / ".metadata").exists())

    def test_window_menu_uses_form_clipboard(self):
        page = self.editor()
        install_menu(page)
        install_shell(page)
        part = page.locator("#outline .part")
        part.get_by_text("Поле", exact=True).click()
        edit(page, "Copy")
        page.wait_for_function("messages.some(m => m.action === 'clipboardWrite')")
        copy = page.evaluate("""() => {
            const copy = messages.find(m => m.action === "clipboardWrite");
            window.written = copy.data;
            btDesktop.reply(copy.id, {});
            return written;
        }""")
        self.assertEqual(copy["mime"], "web application/x-bettertools-form-items")
        self.assertEqual(copy["text"], "Поле")
        page.frame_locator("#preview iframe").locator('[data-name="Поле"][data-control]').first.click()
        edit(page, "Paste")
        expect(part.get_by_text("Поле1", exact=True)).to_be_visible()
        self.assertEqual(page.evaluate("messages.filter(m => m.action === 'clipboard').map(m => m.data.mime)"),
                         [copy["mime"]])

    def test_menu_form_history(self):
        original = self.file.read_bytes()
        page = self.editor()
        install_menu(page)
        part = page.locator("#outline .part")
        part.get_by_text("Поле", exact=True).click()
        edit(page, "Copy")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        edit(page, "Paste")
        copy = part.get_by_text("Поле1", exact=True)
        expect(copy).to_be_visible()
        copy.click()
        edit(page, "Undo")
        expect(copy).to_have_count(0)
        edit(page, "Redo")
        expect(copy).to_be_visible()
        page.frame_locator("#preview iframe").locator('[data-name="Поле1"][data-control] input.fp-input').click()
        edit(page, "Undo")
        expect(copy).to_have_count(0)
        self.assertFalse(page.evaluate("active.dirty"))
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertEqual(self.file.read_bytes(), original)

    def test_menu_text_history(self):
        page = self.editor()
        install_menu(page)
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        field = page.locator("#filterOutline")
        field.click()
        page.keyboard.insert_text("Поле")
        expect(field).to_have_value("Поле")
        edit(page, "Undo")
        expect(field).to_have_value("")
        edit(page, "Redo")
        expect(field).to_have_value("Поле")

    def test_preview_click_closes_menu_and_selects_item(self):
        page = self.editor()
        install_menu(page)
        page.locator("#outline .part").get_by_text("Состав", exact=True).click()
        page.click("#btMenuEdit")
        expect(page.locator("#btMenuEditItems")).to_be_visible()
        page.frame_locator("#preview iframe").locator('[data-name="Поле"][data-control] input.fp-input').click()
        expect(page.locator("#btMenuEditItems")).to_be_hidden()
        expect(page.locator("#outline .picked")).to_have_text("Поле")

    def test_preview_right_click_closes_menu(self):
        page = self.editor()
        install_menu(page)
        page.click("#btMenuEdit")
        expect(page.locator("#btMenuEditItems")).to_be_visible()
        box = page.frame_locator("#preview iframe").locator('[data-name="Поле"][data-control] input.fp-input')
        box.click(button="right")
        expect(page.locator("#btMenuEditItems")).to_be_hidden()

    def test_preview_escape_closes_menu(self):
        page = self.editor()
        install_menu(page)
        box = page.frame_locator("#preview iframe").locator('[data-name="Поле"][data-control] input.fp-input')
        box.click()
        page.click("#btMenuEdit")
        expect(page.locator("#btMenuEditItems")).to_be_visible()
        expect(box).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.locator("#btMenuEditItems")).to_be_hidden()

    def test_menu_on_preview_fields(self):
        field = '<InputField name="Поле" id="55"/>'
        multiline = ('<InputField name="Заметка" id="95"><DataPath>Образец</DataPath>'
                     '<MultiLine>true</MultiLine><Height>3</Height></InputField>')
        self.file.write_bytes(self.file.read_bytes().replace(field.encode(), (field + multiline).encode()))
        page = self.editor()
        install_menu(page)
        frame = page.frame_locator("#preview iframe")
        for name, tag in (("Поле", "input.fp-input"), ("Заметка", "textarea")):
            with self.subTest(name=name):
                box = frame.locator(f'[data-name="{name}"][data-control] {tag}')
                box.click()
                expect(box).to_be_focused()
                expect(page.locator("#outline .picked")).to_have_text(name)
                box.evaluate('el => { el.value = "Текст"; el.setSelectionRange(1, 4); }')
                edit(page, "Copy")
                self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "екс")
                box.click()
                expect(box).to_be_focused()
                edit(page, "Copy")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                self.assertEqual(page.evaluate("navigator.clipboard.readText()"), name)
                box.click()
                expect(box).to_be_focused()
                edit(page, "Paste")
                expect(page.locator("#outline .part").get_by_text(name + "1", exact=True)).to_be_visible()
                expect(frame.locator(f'[data-name="{name}1"][data-control] {tag}')).to_be_visible()

    def test_window_menu_preserves_clipboard_and_edits_text(self):
        page = self.editor()
        install_menu(page)
        page.locator('#outline [data-ref="0"]').click()
        page.evaluate("""async () => {
            await navigator.clipboard.writeText("Марка");
            window.copies = 0;
            document.addEventListener("copy", () => copies++);
            document.addEventListener("cut", () => copies++);
        }""")
        edit(page, "Copy")
        edit(page, "Cut")
        # Chromium keeps the text even on an empty copy, WebKitGTK does not.
        self.assertEqual(page.evaluate("copies"), 0)
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Марка")
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        field = page.locator("#filterOutline")
        field.fill("Поле")
        edit(page, "Copy")
        edit(page, "Cut")
        self.assertEqual(page.evaluate("copies"), 0)
        field.select_text()
        edit(page, "Copy")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Поле")
        field.fill("")
        edit(page, "Paste")
        expect(field).to_have_value("Поле")
        field.fill("   ")
        field.select_text()
        edit(page, "Copy")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "   ")
        edit(page, "Cut")
        expect(field).to_have_value("")
        self.assertFalse(page.evaluate("active.dirty"))
        page.click("#formModule")
        page.wait_for_function("active?.ready && active.mode === 'bsl'")
        page.evaluate("() => { editor.focus(); editor.setSelection(new monaco.Range(1, 1, 1, 11)); }")
        edit(page, "Copy")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "&НаКлиенте")
        page.evaluate("editor.setPosition({lineNumber:1, column:1})")
        edit(page, "Paste")
        page.wait_for_function("editor.getModel().getLineContent(1) === '&НаКлиенте&НаКлиенте'")
        edit(page, "Undo")
        self.assertEqual(page.evaluate("editor.getModel().getLineContent(1)"), "&НаКлиенте")
        edit(page, "Redo")
        self.assertEqual(page.evaluate("editor.getModel().getLineContent(1)"), "&НаКлиенте&НаКлиенте")

    def test_menu_preserves_clipboard_on_property_checkbox(self):
        page = self.editor()
        install_menu(page)
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.keyboard.press("F4")
        toggle = page.locator('#palette input[type="checkbox"]:enabled:visible').first
        toggle.focus()
        expect(toggle).to_be_focused()
        page.evaluate("""async () => {
            await navigator.clipboard.writeText("Марка");
            window.commands = [];
            document.execCommand = op => commands.push(op);
        }""")
        page.keyboard.press("ControlOrMeta+c")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Марка")
        edit(page, "Copy")
        edit(page, "Cut")
        self.assertEqual(page.evaluate("commands"), [])
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Марка")

    def test_menu_number_field_uses_native_commands(self):
        page = self.editor()
        install_menu(page)
        page.evaluate("""() => {
            const input = document.createElement("input");
            input.type = "number";
            input.value = "42";
            document.body.append(input);
            input.focus();
            window.commands = [];
            document.execCommand = op => commands.push([op, document.activeElement === input]);
        }""")
        edit(page, "Copy")
        edit(page, "Cut")
        self.assertEqual(page.evaluate("commands"), [["copy", True], ["cut", True]])

    def test_menu_keeps_russian_layout(self):
        page = self.editor()
        install_menu(page)
        page.locator('#outline [data-ref="0"]').click()
        page.evaluate("() => { window.btDesktop = {}; keyLayout.install(window); }")
        page.evaluate(FIRE, ["KeyQ", "й", 0, {"ctrlKey": False}])
        edit(page, "Copy")
        self.assertEqual(page.evaluate(FIRE, ["Slash", ".", 190, {}])[:2], [191, 191])

    def test_preview_text_wins_over_selected_item(self):
        page = self.editor()
        install_menu(page)
        page.locator("#outline .part").get_by_text("Состав", exact=True).click()
        frame = page.frame_locator("#preview iframe")
        title = frame.locator(".fp-form-title")
        title.dblclick(position={"x": 14, "y": 10})
        selected = title.evaluate("el => el.ownerDocument.getSelection().toString()")
        self.assertTrue(selected.strip())
        expect(page.locator("#outline .picked")).to_have_text("Состав")
        shortcut = """(el, modifier) => el.dispatchEvent(new KeyboardEvent("keydown",
            {key:"с", code:"KeyC", [modifier]:true, bubbles:true, cancelable:true}))"""
        for modifier in ("ctrlKey", "metaKey"):
            page.evaluate("navigator.clipboard.writeText('Марка')")
            self.assertFalse(title.evaluate(shortcut, modifier))
            self.assertEqual(page.evaluate("navigator.clipboard.readText()"), selected)
        page.evaluate("navigator.clipboard.writeText('Марка')")
        page.keyboard.press("ControlOrMeta+c")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), selected)
        page.evaluate("navigator.clipboard.writeText('Марка')")
        edit(page, "Copy")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), selected)
        title.evaluate("el => { el.ownerDocument.execCommand = () => false; }")
        self.assertTrue(title.evaluate(shortcut, "ctrlKey"))

    def test_preview_spaces_allow_item_copy(self):
        page = self.editor()
        install_menu(page)
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        title = page.frame_locator("#preview iframe").locator(".fp-form-title")
        self.assertEqual(title.evaluate("""el => {
            window.cuts = 0;
            document.addEventListener("cut", () => cuts++);
            el.style.whiteSpace = "pre";
            el.textContent = "A   B";
            el.ownerDocument.defaultView.focus();
            const selection = el.ownerDocument.getSelection();
            selection.setBaseAndExtent(el.firstChild, 1, el.firstChild, 4);
            return selection.toString();
        }"""), "   ")
        edit(page, "Cut")
        self.assertEqual(title.evaluate("() => cuts"), 0)
        self.assertEqual(title.evaluate("() => getSelection().toString()"), "   ")
        edit(page, "Copy")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Поле")

    def test_preview_item_click_clears_old_text(self):
        page = self.editor()
        page.locator("#outline .part").get_by_text("Состав", exact=True).click()
        frame = page.frame_locator("#preview iframe")
        title = frame.locator(".fp-form-title")
        title.dblclick(position={"x": 14, "y": 10})
        self.assertTrue(title.evaluate("el => el.ownerDocument.getSelection().toString()").strip())
        # A draggable control can keep the old selection until the click.
        item = frame.locator('[data-name="Поле"][data-control]').first
        item.evaluate('el => el.addEventListener("mousedown", e => e.preventDefault(), {once:true})')
        item.click()
        expect(page.locator("#outline .picked")).to_have_text("Поле")
        self.assertEqual(title.evaluate("el => el.ownerDocument.getSelection().toString()"), "")
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Поле")

    def test_clipboard_denied(self):
        page = self.editor()
        page.evaluate("""() => {
            const denied = async () => { throw new DOMException("Access denied", "NotAllowedError"); };
            Object.defineProperty(navigator, "clipboard", {value: {read: denied, write: denied}});
        }""")
        page.locator("#outline .part").get_by_text("Состав", exact=True).click()
        for key in ("v", "c"):
            page.evaluate("status('')")
            page.keyboard.press("ControlOrMeta+" + key)
            expect(page.locator("#status")).to_contain_text("разрешите сайту доступ к буферу обмена")
            expect(page.locator("#outline .picked")).to_have_text("Состав")
            self.assertFalse(page.evaluate("active.dirty"))
        page.evaluate('() => { navigator.clipboard.read = async () => { throw Error("Ошибка чтения"); }; }')
        page.keyboard.press("ControlOrMeta+v")
        expect(page.locator("#status")).to_contain_text("Ошибка чтения")

    def test_paste_from_the_shell(self):
        page = self.editor()

        def part(name):
            return page.locator("#outline .part").get_by_text(name, exact=True)

        def paste_into_group():
            # An undo redraws the rows and the focus leaves them: the paste needs its place again.
            part("Состав").click()
            page.keyboard.press("ControlOrMeta+v")

        # WebKitGTK shows the page only text/plain: the shell hands the target of the copy to it.
        part("Поле").click()
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        text = page.evaluate("""async () => {
            const mime = "web application/x-bettertools-form-items";
            const item = (await navigator.clipboard.read()).find(item => item.types.includes(mime));
            return item ? item.getType(mime).then(blob => blob.text()) : null;
        }""")
        self.assertIn("paste", text)
        # The page of WebKitGTK sees no such target at all: only the shell can supply it now.
        page.evaluate("() => navigator.clipboard.writeText('Марка')")
        page.evaluate("""text => {
            window.reads = [];
            window.oneCReadClipboard = async mime => { reads.push(mime); return text; };
        }""", text)
        paste_into_group()
        expect(part("Поле1")).to_be_visible()
        self.assertEqual(page.evaluate("reads.at(-1)"), "web application/x-bettertools-form-items")
        page.click("#undoDraft")
        expect(part("Поле1")).to_have_count(0)
        # The owner has no such target: the same as an empty clipboard.
        page.evaluate("() => { window.oneCReadClipboard = async () => null; }")
        paste_into_group()
        expect(page.locator("#status")).to_contain_text("Скопируйте элементы формы в IDE.")
        self.assertFalse(page.evaluate("active.dirty"))
        # A text of another copy and a text over the limit are refused.
        page.evaluate("() => { window.oneCReadClipboard = async () => '{}'; }")
        page.evaluate("status('')")
        paste_into_group()
        expect(page.locator("#status")).to_contain_text("Скопируйте элементы формы заново.")
        page.evaluate("size => { window.oneCReadClipboard = async () => ' '.repeat(size); }",
                      32 * 1024 * 1024 + 1)
        page.evaluate("status('')")
        paste_into_group()
        expect(page.locator("#status")).to_contain_text("В буфере больше 32 МБ.")
        # The shell names the reason, the page says it in its own language.
        for reason, message in [("too-large", "В буфере больше 32 МБ."),
                                ("not-text", "Не удалось прочитать буфер обмена.")]:
            page.evaluate("reason => { window.oneCReadClipboard = async () => { throw Error(reason); }; }",
                          reason)
            page.evaluate("status('')")
            paste_into_group()
            expect(page.locator("#status")).to_contain_text(message)
        self.assertFalse(page.evaluate("active.dirty"))

    def test_copy_of_a_form_attribute_keeps_the_copied_items(self):
        page = self.editor()

        def part(name):
            return page.locator("#outline .part").get_by_text(name, exact=True)

        part("Поле").click()
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        # WebKitGTK claims the clipboard for a copy without a selection and the copied items are
        # lost: Chromium writes nothing, so the test checks that the copy of the page never starts.
        page.evaluate("""() => {
            window.copies = 0;
            window.keydowns = [];
            document.addEventListener("copy", () => copies++);
            document.addEventListener("keydown", e => keydowns.push([e.code, e.defaultPrevented]));
        }""")
        page.locator("#formData .mainAttribute [data-field]").click()
        page.keyboard.press("ControlOrMeta+c")
        self.assertEqual(page.evaluate("keydowns.at(-1)"), ["KeyC", True])
        self.assertEqual(page.evaluate("copies"), 0)
        part("Состав").click()
        page.keyboard.press("ControlOrMeta+v")
        expect(part("Поле1")).to_be_visible()

    def test_copy_through_the_shell(self):
        page = self.editor()

        def part(name):
            return page.locator("#outline .part").get_by_text(name, exact=True)

        def copy():
            part("Поле").click()
            page.keyboard.press("ControlOrMeta+c")

        # The shell of the Rust window writes the copy: the page of WebKit has no clipboard and
        # forgets the gesture of the user after the answer of the server.
        part("Поле").click()
        page.evaluate("""() => {
            const denied = async () => { throw new DOMException("Access denied", "NotAllowedError"); };
            Object.defineProperty(navigator, "clipboard", {value: {read: denied, write: denied}});
            window.writes = [];
            window.oneCWriteClipboard = async (mime, text, data) => { writes.push([mime, text, data]); };
            // A slow answer of the server: the shell writes after it, without a gesture of the user.
            const post = metadataTools.post;
            metadataTools.post = (...args) => new Promise(done => {
                window.release = () => { metadataTools.post = post; done(post(...args)); };
            });
        }""")
        page.keyboard.press("ControlOrMeta+c")
        self.assertEqual(page.evaluate("writes.length"), 0)
        page.evaluate("release()")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        mime, text, data = page.evaluate("writes.at(-1)")
        self.assertEqual(mime, "web application/x-bettertools-form-items")
        self.assertIn("Поле", text)
        self.assertEqual(json.loads(data)["kinds"], ["InputField"])
        # A refusal of the shell is shown in the language of the page.
        page.evaluate("() => { window.oneCWriteClipboard = async () => { throw Error('not-written'); }; }")
        page.evaluate("status('')")
        copy()
        expect(page.locator("#status")).to_contain_text("Не удалось записать буфер обмена.")
        page.evaluate("() => { window.oneCWriteClipboard = async () => { throw Error('too-large'); }; }")
        page.evaluate("status('')")
        copy()
        expect(page.locator("#status")).to_contain_text("Выделенные элементы занимают больше 32 МБ.")
        # A copy over the limit never reaches the shell at all.
        part("Поле").click()
        page.evaluate("""() => {
            window.writes = 0;
            window.oneCWriteClipboard = async () => { writes++; };
            metadataTools.post = async () => ({text:"Поле", kinds:["InputField"],
                paste:"<InputField name=\\"Поле\\"/>" + " ".repeat(32 * 1024 * 1024)});
        }""")
        page.evaluate("status('')")
        page.keyboard.press("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Выделенные элементы занимают больше 32 МБ.")
        self.assertEqual(page.evaluate("writes"), 0)
        self.assertFalse(page.evaluate("active.dirty"))

    def test_copy_and_paste_through_the_shell_on_linux(self):
        page = self.editor()

        def part(name):
            return page.locator("#outline .part").get_by_text(name, exact=True)

        # The page of WebKitGTK has no clipboard of its own: the bridge of the window hands the
        # copy of the page to the shell, which writes it after the answer of the server.
        install_shell(page)
        part("Поле").click()
        page.keyboard.press("ControlOrMeta+c")
        page.wait_for_function("messages.some(m => m.action === 'clipboardWrite')", timeout=10000)
        write = page.evaluate("messages.filter(m => m.action === 'clipboardWrite').at(-1)")
        self.assertEqual(write["data"]["mime"], "web application/x-bettertools-form-items")
        self.assertIn("Поле", write["data"]["text"])
        self.assertEqual(json.loads(write["data"]["data"])["kinds"], ["InputField"])
        # The shell has not written the copy yet: the page hears of it only after the write.
        self.assertFalse(page.evaluate("messages.some(m => m.action === 'clipboard')"))
        self.assertNotIn("Скопировано", page.locator("#status").text_content())
        # A paste that comes before the write waits for the copy in progress: the previous
        # clipboard is not pasted, and no read reaches the shell before the write.
        part("Состав").click()
        page.keyboard.press("ControlOrMeta+v")
        self.assertFalse(page.evaluate("messages.some(m => m.action === 'clipboard')"))
        self.assertFalse(page.evaluate("active.dirty"))
        # The shell writes the copy and answers: the waiting paste reads the new copy and pastes it.
        page.evaluate("""() => {
            const copy = messages.filter(m => m.action === "clipboardWrite").at(-1);
            window.written = copy.data;
            btDesktop.reply(copy.id, {});
        }""")
        expect(part("Поле1")).to_be_visible()
        self.assertEqual(page.evaluate(
            "messages.filter(m => m.action === 'clipboard').at(-1).data.mime"),
            "web application/x-bettertools-form-items")
        self.assertTrue(page.evaluate("active.dirty"))
        # A copy pressed while the form is being saved is not lost: it waits for the end of the save.
        count = "messages.filter(m => m.action === 'clipboardWrite').length"
        written = page.evaluate(count)
        part("Текущее").click()
        page.evaluate("""() => {
            window.save = Promise.withResolvers();
            active.saving = save.promise;
        }""")
        page.keyboard.press("ControlOrMeta+c")
        self.assertEqual(page.evaluate(count), written)
        page.evaluate("() => { active.saving = false; save.resolve(); }")
        page.wait_for_function(f"{count} > {written}")
        self.assertIn("Текущее", page.evaluate("messages.filter(m => m.action === 'clipboardWrite').at(-1).data.text"))

    def editor(self):
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 950}, permissions=["clipboard-read", "clipboard-write"])
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.form + ".xml")

        return page

    def test_editor(self):
        page = self.editor()

        def part(name):
            return page.locator("#outline .part").get_by_text(name, exact=True)

        key = page.keyboard.press
        part("Поле").click()
        part("Закрыть").click(modifiers=["ControlOrMeta"])
        key("ControlOrMeta+c")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 2")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()").splitlines(), ["Поле", "Закрыть"])
        key("ControlOrMeta+v")
        expect(page.locator("#outline .picked")).to_have_text(["Поле1", "Закрыть1"])
        page.click("#undoDraft")
        expect(part("Поле1")).to_have_count(0)
        self.assertFalse(page.evaluate("active.dirty"))
        page.click("#redoDraft")
        part("Поле1").click()
        preview = page.frame_locator("#preview iframe").locator(f"[data-control='{page.evaluate('active.ref')}']").first
        preview.click(button="right")
        menu = page.locator("#context")
        mod = "⌘" if sys.platform == "darwin" else "Ctrl+"
        expect(menu.locator("small")).to_have_text([mod + "C", mod + "V"])
        menu.get_by_text("Копировать", exact=True).click()
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        part("Состав").click(button="right")
        menu.get_by_text("Вставить", exact=True).click()
        expect(part("Поле11")).to_be_visible()
        page.locator("#preview").focus()
        key("ControlOrMeta+v")
        expect(part("Поле12")).to_be_visible()
        page.click("#undoDraft")
        expect(part("Поле12")).to_have_count(0)
        page.click("#filterOutline")
        key("ControlOrMeta+v")
        expect(page.locator("#filterOutline")).to_have_value("Поле1")
        page.fill("#filterOutline", "")
        part("Состав").click()
        key("ControlOrMeta+c")
        key("ControlOrMeta+v")
        expect(part("Состав1")).to_be_visible()
        page.locator("#outline").focus()
        key("ControlOrMeta+v")
        expect(part("Состав2")).to_be_visible()
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertIsNotNone(xml(self.file).find('.//UsualGroup/ChildItems/InputField[@name="Поле11"]'))
        self.assertEqual([g.get("name") for g in xml(self.file).findall("ChildItems/UsualGroup")],
                         ["Состав", "Состав1", "Состав2"])
