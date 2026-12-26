"""Copy placed controls, links and local pictures through the editor draft."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from app import Conflict, revision, save
from check_forms import expect, project, reader, sync_playwright
from incremental import VersionIndex
from managed_forms import list_settings
from metadata import Dump, xml
from storage import runtime, workspace_scope
from test_form_elements import OUTSIDE, TABLE
from test_mcp_extension import support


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

    def target(self, controls):
        root = self.root.parent / "ДругойПроект"
        path = project(root, controls)["path"] + "/Ext/Form.xml"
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
        data = self.copy("Состав", "Строки")
        request = paste(dump, path, data, parent="Лист")
        preview = save(dump, request, True)
        message = " ".join(preview["addedElement"]["cleared"])
        for value in ("Items.Строки.CurrentData.Цена", "Образец", "Обновить", "Form.Command.Вывести", "Данные.Цена"):
            self.assertIn(value, message)
        request["structure"]["formSteps"][0]["previewRevision"] = preview["previewRevision"]
        save(dump, request)
        form = xml(dump.path(path))
        page = form.find(".//Page")
        for tag in ("DataPath", "RowPictureDataPath", "TypeLink", "Link", "Event"):
            self.assertIsNone(page.find(".//" + tag))
        self.assertEqual(page.findtext(".//Button/CommandName"), "0")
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

    def test_editor(self):
        url = self.enterContext(reader(self.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 950}, permissions=["clipboard-read", "clipboard-write"])
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("path => window.openReference(path)", self.form + ".xml")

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
        preview = page.locator(f"#preview [data-control='{page.evaluate('active.ref')}']").first
        preview.click(button="right")
        menu = page.locator("#context")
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
        page.evaluate("saveActive()")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertIsNotNone(xml(self.file).find('.//UsualGroup/ChildItems/InputField[@name="Поле11"]'))
