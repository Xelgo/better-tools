"""Copying Designer members in the navigator and in the object draft."""
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, expect, reader, sync_playwright, write
import app
import extension_borrow
from designer_xml import namespaces
from metadata import Dump, object_path, xml
from properties import inspect_xml

BRIDGE = Path(__file__).resolve().parents[2] / "starter/native/src/bin/desktop/bridge.js"


def install_menu(page):
    page.add_script_tag(path=str(BRIDGE.with_name("menu.js")))
    page.evaluate("""() => {
        Object.defineProperty(navigator, "platform", {value: "Linux"});
        createApplicationMenu(() => {}, "test");
    }""")


def edit(page, command):
    page.click("#btMenuEdit")
    page.click("#bt" + command)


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


DOC = "Documents/Приход.xml"
CAT = "Catalogs/Склады.xml"
INFO = "InformationRegisters/Цены.xml"
ACC = "AccumulationRegisters/Остатки.xml"
ENUM = "Enums/Цвета.xml"
STRING = ("<v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>25</v8:Length>"
          "<v8:AllowedLength>Fixed</v8:AllowedLength></v8:StringQualifiers>")
NUMBER = ("<v8:Type>xs:decimal</v8:Type><v8:NumberQualifiers><v8:Digits>12</v8:Digits>"
          "<v8:FractionDigits>3</v8:FractionDigits><v8:AllowedSign>Nonnegative</v8:AllowedSign></v8:NumberQualifiers>")


def field(name, datatype=STRING, props="", kind="Attribute"):
    return (f'<{kind} uuid="{uuid4()}"><Properties><Name>{name}</Name><Synonym><v8:item>'
            f'<v8:lang>ru</v8:lang><v8:content>Поле {name}</v8:content></v8:item></Synonym><Comment>А &amp; Б</Comment>'
            f'<Type>{datatype}</Type>{props}</Properties></{kind}>')


def link(path):
    return ('<ChoiceParameterLinks><xr:Link><xr:Name>Отбор.Ссылка</xr:Name>'
            f'<xr:DataPath xsi:type="xs:string">{path}</xr:DataPath>'
            '<xr:ValueChange>Clear</xr:ValueChange></xr:Link></ChoiceParameterLinks>')


def fixture(root, extension=False):
    generated = "".join(f'<xr:GeneratedType name="Document{role}.Приход.Строки" category="{role}">'
                        f'<xr:TypeId>{uuid4()}</xr:TypeId><xr:ValueId>{uuid4()}</xr:ValueId></xr:GeneratedType>'
                        for role in ("TabularSection", "TabularSectionRow"))
    columns = field("Артикул", props=link("Document.Приход.TabularSection.Строки.Attribute.Вес"))
    columns += field("Вес", NUMBER) + field("Готов", "<v8:Type>xs:boolean</v8:Type>")
    table = (f'<TabularSection uuid="{uuid4()}"><InternalInfo>{generated}</InternalInfo><Properties><Name>Строки</Name>'
             '<Synonym/><Comment/><LineNumberLength>9</LineNumberLength><StandardAttributes>'
             '<xr:StandardAttribute name="LineNumber"><xr:Synonym><v8:item><v8:lang>ru</v8:lang>'
             '<v8:content>Позиция</v8:content></v8:item></xr:Synonym></xr:StandardAttribute></StandardAttributes></Properties>'
             f'<ChildObjects>{columns}</ChildObjects></TabularSection>')
    children = field("Марка", props="<Indexing>Index</Indexing>") + field("Масса", NUMBER)
    children += field("Договор", props=link("Document.Приход.Attribute.Склад") +
                      "<LinkByType><xr:DataPath>Document.Приход.Attribute.Марка</xr:DataPath>"
                      "<xr:LinkItem>0</xr:LinkItem></LinkByType>")
    children += field("Склад", "<v8:Type>cfg:CatalogRef.Склады</v8:Type>") + table
    objects = [("Document", "Приход", children), ("Catalog", "Склады", ""),
               ("InformationRegister", "Цены", ""), ("AccumulationRegister", "Остатки", ""),
               ("Enum", "Цвета", f'<EnumValue uuid="{uuid4()}"><Properties><Name>Белый</Name>'
                '<Synonym/><Comment/></Properties></EnumValue>')]
    props = "<CompatibilityMode>Version8_3_26</CompatibilityMode>"
    if extension:
        objects = [("Catalog", "Доп_Список", "")]
        props = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose><NamePrefix>Доп_</NamePrefix>"
    members = "".join(f"<{k}>{n}</{k}>" for k, n, _ in objects)
    for kind, name, content in [*objects, ("Configuration", root.name, members)]:
        text = descriptor(kind, name, content, props if kind == "Configuration" else "")
        header = '<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" version="2.20"'
        text = header + namespaces("app v8 xr cfg xs xsi", "2.20") + text[text.index(">"):]
        write(root, "Configuration.xml" if kind == "Configuration" else object_path(kind, name), text)
    return Dump(root)


def request(dump, path, preview=False, **body):
    rev = app.revision(dump.path(path).read_bytes())
    return app.save(dump, dict(path=path, revision=rev, changes={}, **body), preview)


def copy(dump, path, *names):
    nodes = inspect_xml(dump.path(path).read_bytes())["nodes"]
    refs = [next(n["id"] for n in nodes if n["name"] == name and n["kind"] != "StandardAttribute") for name in names]
    items = request(dump, path, True, copyMembers=refs)["items"]
    return [dict(item, token=str(uuid4()), parent="0.0") for item in items]


def open_members(page, name="Приход"):
    """The navigator and the tree of the members of the object card on the Данные page."""
    tree, card = page.locator("#tree"), page.locator("#outline")
    page.fill("#filter", name)
    tree.get_by_text(name, exact=True).first.click()
    page.wait_for_function("name => active?.ready && active.n.label === name", arg=name)
    page.click("#locate")
    page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
    return tree, card


def card_page(browser, url):
    """The page of the IDE with the navigator of the project and the clipboard of the test."""
    page = browser.new_page(viewport={"width": 1480, "height": 870},
                            permissions=["clipboard-read", "clipboard-write"])
    page.set_default_timeout(15000)
    page.goto(url)
    page.wait_for_selector("#tree .row")
    return page


def member_row(page, card, name):
    """The row of the own attribute of the object in the tree of the members."""
    ref = page.evaluate("name => active.doc.nodes.find(n => n.kind === 'Attribute' "
                        "&& n.parent === active.doc.nodes[0].id && n.name === name).id", name)
    return card.locator(f'[data-ref="{ref}"]')


def hold_save(page):
    """A save whose answer the test lets go with release()."""
    page.evaluate("""() => {
        const post = metadataTools.post;
        window.held = Promise.withResolvers();
        window.release = () => { metadataTools.post = post; held.resolve(); };
        metadataTools.post = async (name, body, ...rest) => {
            if (name === "save") await held.promise;
            return post(name, body, ...rest);
        };
    }""")


class Clipboard(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.dump = fixture(self.folder / "Основа")

    def test_copy_locked_source(self):
        from test_mcp_extension import support
        support(self.dump.root, DOC, 0)
        self.assertEqual(copy(self.dump, DOC, "Марка")[0]["kind"], "Attribute")

    def test_long_exported_member(self):
        name = "Свойство" * 11
        path = self.dump.path(DOC)
        path.write_bytes(path.read_bytes().replace("Марка".encode(), name.encode()))
        request(self.dump, CAT, structure=dict(add=copy(self.dump, DOC, name)))
        self.assertEqual(xml(self.dump.path(CAT)).findtext(".//Attribute/Properties/Name"), name)

    def test_section_and_columns(self):
        source = self.dump.path(DOC)
        before = source.read_bytes()
        target = fixture(self.folder / "Цель")
        items = copy(self.dump, DOC, "Строки", "Марка")
        structure = dict(add=items)
        preview = request(target, CAT, True, structure=structure)
        self.assertIsNone(xml(target.path(CAT)).find(".//TabularSection"))
        request(target, CAT, structure=structure)
        children = xml(target.path(CAT))[0].find("ChildObjects")
        self.assertEqual([e.tag for e in children], ["Attribute", "TabularSection"])
        self.assertEqual(children[0].findtext("Properties/Indexing"), "Index")
        table = children[1]
        self.assertEqual(table.findtext("Properties/LineNumberLength"), "5")
        self.assertEqual(table.findtext("Properties/Use"), "ForItem")
        self.assertEqual(table.findtext("Properties/StandardAttributes/StandardAttribute/Synonym/item/content"), "Позиция")
        self.assertEqual([t.get("name") for t in table.findall("InternalInfo/GeneratedType")],
                         ["CatalogTabularSection.Склады.Строки", "CatalogTabularSectionRow.Склады.Строки"])
        cols = table.find("ChildObjects")
        self.assertEqual([c.findtext("Properties/Name") for c in cols], ["Артикул", "Вес", "Готов"])
        self.assertEqual(cols[1].findtext("Properties/Type/NumberQualifiers/FractionDigits"), "3")
        self.assertIsNone(cols[0].find("Properties/Use"))
        self.assertEqual(cols[0].findtext(".//DataPath"), "Catalog.Склады.TabularSection.Строки.Attribute.Вес")
        self.assertEqual(source.read_bytes(), before)
        request(self.dump, DOC, structure=dict(add=items[:1]))
        self.assertEqual(xml(source).findall(".//TabularSection")[-1].findtext(".//DataPath"),
                         "Document.Приход.TabularSection.Строки1.Attribute.Вес")
        ids = [e.get("uuid") for e in [table, *cols]] + [e.text for e in table.findall("InternalInfo/GeneratedType/*")]
        self.assertEqual(len(set(ids)), 8)
        self.assertTrue(all(uid.encode() not in before for uid in ids))
        self.assertIn(table.get("uuid"), [n.get("supportId") for n in preview["nodes"]])
        col = copy(self.dump, DOC, "Артикул")[0]
        col["parent"] = next(n["id"] for n in inspect_xml(target.path(CAT).read_bytes())["nodes"]
                             if n["kind"] == "TabularSection")
        request(target, CAT, structure=dict(add=[col]))
        props = xml(target.path(CAT)).findall(".//TabularSection/ChildObjects/Attribute/Properties")[-1]
        self.assertEqual(props.findtext("Name"), "Артикул1")
        self.assertEqual(props.findtext("Synonym/item/content"), "Поле Артикул")
        self.assertEqual(props.findtext("Comment"), "А & Б")

    def test_registers_and_enum(self):
        dim, resource = copy(self.dump, DOC, "Марка", "Масса")
        dim.update(kind="Dimension")
        resource.update(kind="Resource")
        request(self.dump, INFO, structure=dict(add=[resource, dim]))
        items = copy(self.dump, INFO, "Марка", "Масса")
        request(self.dump, ACC, structure=dict(add=items))
        value, dimension = xml(self.dump.path(ACC))[0].find("ChildObjects")
        self.assertEqual(dimension.tag, "Dimension")
        self.assertIsNone(dimension.find("Properties/Master"))
        self.assertEqual(dimension.findtext("Properties/UseInTotals"), "true")
        self.assertEqual(value.tag, "Resource")
        self.assertIsNone(value.find("Properties/Indexing"))
        self.assertEqual(value.findtext("Properties/Type/NumberQualifiers/Digits"), "12")
        request(self.dump, ENUM, structure=dict(add=copy(self.dump, ENUM, "Белый")))
        first, second = xml(self.dump.path(ENUM))[0].find("ChildObjects")
        self.assertNotEqual(first.get("uuid"), second.get("uuid"))
        self.assertEqual(second.findtext("Properties/Name"), "Белый1")

    def test_links_use_the_target_and_later_members(self):
        items = copy(self.dump, DOC, "Договор", "Склад")
        preview = request(self.dump, CAT, True, structure=dict(add=items))
        self.assertEqual(preview["cleared"], {items[0]["token"]: ["Связь по типу у Договор"]})
        request(self.dump, CAT, structure=dict(add=items))
        props = xml(self.dump.path(CAT)).find(".//Attribute/Properties")
        self.assertEqual(props.findtext("ChoiceParameterLinks/Link/DataPath"), "Catalog.Склады.Attribute.Склад")
        self.assertEqual(len(props.find("LinkByType")), 0)
        request(self.dump, CAT, structure=dict(add=copy(self.dump, DOC, "Марка", "Договор")))
        props = xml(self.dump.path(CAT)).findall(".//Attribute/Properties")[-1]
        self.assertEqual(props.findtext("LinkByType/DataPath"), "Catalog.Склады.Attribute.Марка")
        self.assertEqual(props.findtext("ChoiceParameterLinks/Link/DataPath"), "Catalog.Склады.Attribute.Склад")

    def test_choice_and_fill_values(self):
        value = "Enum.Цвета.EnumValue.Белый"
        form = "Catalog.Склады.Form.Подбор"
        choice = ('<ChoiceParameters><app:item name="Отбор.Цвет">'
                  f'<app:value xsi:type="xr:DesignTimeRef">{value}</app:value></app:item></ChoiceParameters>')
        props = choice + f'<ChoiceForm>{form}</ChoiceForm><FillValue xsi:type="xr:DesignTimeRef">{value}</FillValue>'
        data = field("Цвет", "<v8:Type>cfg:EnumRef.Цвета</v8:Type>", props)
        data += field("Основной", props='<FillValue xsi:type="xr:DesignTimeRef">Catalog.Склады.PredefinedItem.Центр</FillValue>')
        data += field("Текст", props='<FillValue xsi:type="xs:string">Enum.Цвета.EnumValue.Белый</FillValue>')
        doc = self.dump.path(DOC)
        doc.write_bytes(doc.read_bytes().replace(b"<ChildObjects>", ("<ChildObjects>" + data).encode(), 1))
        items = copy(self.dump, DOC, "Цвет", "Основной", "Текст")
        for present in (True, False):
            target = fixture(self.folder / str(present))
            if present:
                path = target.path(CAT)
                path.write_bytes(path.read_bytes().replace(b"<ChildObjects>", "<ChildObjects><Form>Подбор</Form>".encode()))
                write(target.root, "Catalogs/Склады/Ext/Predefined.xml",
                      "<PredefinedData><Item><Name>Центр</Name></Item></PredefinedData>")
            else:
                write(target.root, ENUM, descriptor("Enum", "Цвета"))
            preview = request(target, CAT, True, structure=dict(add=items))
            request(target, CAT, structure=dict(add=items))
            color, main, text = xml(target.path(CAT)).findall(".//Attribute/Properties")
            self.assertEqual(text.findtext("FillValue"), value)
            if present:
                self.assertNotIn("cleared", preview)
                self.assertEqual(color.findtext("ChoiceParameters/item/value"), value)
                self.assertEqual(color.findtext("ChoiceForm"), form)
                self.assertEqual(color.findtext("FillValue"), value)
                self.assertEqual(main.findtext("FillValue"), "Catalog.Склады.PredefinedItem.Центр")
            else:
                self.assertCountEqual(preview["cleared"][items[0]["token"]],
                                      ["Параметры выбора у Цвет", "Форма выбора у Цвет", "Значение заполнения у Цвет"])
                self.assertEqual(preview["cleared"][items[1]["token"]], ["Значение заполнения у Основной"])
                self.assertEqual(len(color.find("ChoiceParameters")), 0)
                self.assertEqual(color.findtext("ChoiceForm"), "")
                self.assertEqual(color.findtext("FillValue"), "")
                self.assertEqual(main.findtext("FillValue"), "")

    def test_register_insertion_keeps_existing_order(self):
        path = self.dump.path(INFO)
        data = (field("Цена", NUMBER, kind="Resource") + field("Описание") + field("Товар", kind="Dimension")
                + "<Recalculation>Итоги</Recalculation><Form>Список</Form>")
        write(self.dump.root, INFO, descriptor("InformationRegister", "Цены", data))
        original = path.read_bytes()
        items = copy(self.dump, DOC, "Марка", "Масса")
        items[1]["kind"] = "Resource"
        for additions in (items, [dict(parent="0.0", name="Марка", kind="Attribute"),
                                  dict(parent="0.0", name="Масса", kind="Resource")]):
            path.write_bytes(original)
            request(self.dump, INFO, structure=dict(add=additions))
            self.assertEqual([e.findtext("Properties/Name") or e.text for e in xml(path)[0].find("ChildObjects")],
                             ["Цена", "Масса", "Описание", "Марка", "Товар", "Итоги", "Список"])
        borrowed = extension_borrow.insert_child(original, xml(original)[0], "0.0", "Attribute", field("Марка"))
        self.assertEqual([e.tag for e in xml(borrowed)[0].find("ChildObjects")],
                         ["Resource", "Attribute", "Attribute", "Dimension", "Recalculation", "Form"])

    def test_standard_names(self):
        data = "".join(field(name) for name in ("Код", "Наименование", "ТипЗначения", "ЭтотУзел", "НомерОтправленного", "НомерПринятого", "Ссылка"))
        write(self.dump.root, CAT, descriptor("Catalog", "Склады", data))
        for kind, names in (("ChartOfCharacteristicTypes", ["Код", "Наименование", "ТипЗначения"]),
                            ("ExchangePlan", ["Код", "ЭтотУзел", "НомерОтправленного", "НомерПринятого"])):
            path = object_path(kind, "План")
            config = self.dump.path("Configuration.xml")
            config.write_bytes(config.read_bytes().replace(b"</ChildObjects>", f"<{kind}>План</{kind}></ChildObjects>".encode()))
            write(self.dump.root, path, descriptor(kind, "План"))
            request(self.dump, path, structure=dict(add=copy(self.dump, CAT, *names)))
            self.assertEqual([n.text for n in xml(self.dump.path(path)).findall(".//Attribute/Properties/Name")],
                             [name + "1" for name in names])
        col = copy(self.dump, CAT, "Ссылка")[0]
        col["parent"] = next(n["id"] for n in inspect_xml(self.dump.path(DOC).read_bytes())["nodes"]
                             if n["kind"] == "TabularSection")
        request(self.dump, DOC, structure=dict(add=[col]))
        self.assertEqual(xml(self.dump.path(DOC)).findall(".//TabularSection//Attribute/Properties/Name")[-1].text, "Ссылка1")

    def test_all_invalid_fields_are_named(self):
        data = field("Текст", STRING.replace(">25<", ">0<").replace("Fixed", "Variable"))
        data += field("Файл", "<v8:Type>v8:ValueStorage</v8:Type>")
        data += field("Строки", "<v8:Type>v8:ValueTable</v8:Type>") + field("Пункты", "<v8:Type>v8:ValueListType</v8:Type>")
        data += field("Номер", props="<Indexing>IndexWithAdditionalOrder</Indexing>")
        write(self.dump.root, CAT, descriptor("Catalog", "Склады", data))
        with self.assertRaisesRegex(ValueError, "Строки.*ТаблицаЗначений.*Пункты.*СписокЗначений"):
            copy(self.dump, CAT, "Строки", "Пункты")
        items = [dict(item, kind="Dimension") for item in copy(self.dump, CAT, "Текст", "Файл", "Номер")]
        for path in (INFO, ACC):
            before = self.dump.path(path).read_bytes()
            with self.assertRaisesRegex(ValueError, "(?s)Текст.*неограниченной.*Файл.*Хранилище"):
                request(self.dump, path, structure=dict(add=items))
            self.assertEqual(self.dump.path(path).read_bytes(), before)
        request(self.dump, ACC, structure=dict(add=items[-1:]))
        self.assertEqual(xml(self.dump.path(ACC)).findtext(".//Dimension/Properties/Indexing"), "DontIndex")

    def test_invalid_batch_is_atomic(self):
        target = fixture(self.folder / "Дополнение", True)
        path = "Catalogs/Доп_Список.xml"
        items = copy(self.dump, DOC, "Марка", "Склад")
        before = target.path(path).read_bytes()
        for preview in (True, False):
            with self.assertRaisesRegex(ValueError, "CatalogRef.Склады"):
                request(target, path, preview, structure=dict(add=items))
        bad = items[0]["paste"].replace("Марка", "../<Name/>")
        for item in (dict(items[0], paste=bad), dict(items[0], path=DOC), dict(items[0], parent="../0")):
            with self.assertRaises(ValueError):
                request(target, path, structure=dict(add=[items[0], item]))
        self.assertEqual(target.path(path).read_bytes(), before)
        request(target, path, structure=dict(add=items[:1]))
        self.assertEqual(xml(target.path(path)).findtext(".//Attribute/Properties/Name"), "Марка")
        with self.assertRaisesRegex(ValueError, "число"):
            request(self.dump, ACC, structure=dict(add=[dict(items[0], kind="Resource")]))
        with self.assertRaises(ValueError):
            request(self.dump, CAT, structure=dict(add=[dict(items[0], kind="TabularSection")]))
        with patch.object(self.dump.support, "error", "Правила поддержки"), self.assertRaisesRegex(ValueError, "поддержки"):
            request(self.dump, CAT, structure=dict(add=items[:1]))

    def test_adopted_type_becomes_own(self):
        target = fixture(self.folder / "Дополнение", True)
        path = "Catalogs/Доп_Список.xml"
        adopted = ('<Attribute uuid="' + str(uuid4()) + '"><InternalInfo/><Properties>'
                   '<ObjectBelonging>Adopted</ObjectBelonging><Name>Контроль</Name>'
                   '<Type xsi:type="xr:ExtendedProperty"><xr:CheckValue xsi:type="v8:TypeDescription">'
                   '<v8:Type>xs:boolean</v8:Type></xr:CheckValue><xr:ExtendValue xsi:type="v8:TypeDescription">'
                   + STRING + '</xr:ExtendValue></Type></Properties></Attribute>')
        write(target.root, path, descriptor("Catalog", "Доп_Список", adopted))
        items = copy(target, path, "Контроль")
        request(target, path, structure=dict(add=items))
        props = xml(target.path(path))[0].findall("ChildObjects/Attribute/Properties")[-1]
        self.assertIsNone(props.find("ObjectBelonging"))
        self.assertEqual([e.text for e in props.findall("Type/Type")], ["xs:boolean", "xs:string"])
        self.assertEqual(props.findtext("Type/StringQualifiers/AllowedLength"), "Fixed")

    def test_editor(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                for linked in (False, True):
                    with self.subTest(linked=linked):
                        self.editor(browser, linked)
            finally:
                browser.close()

    def editor(self, browser, linked):
        root = self.dump.root
        workspace = root
        if linked:
            workspace = self.folder / "Область"
            workspace.mkdir()
        errors = []
        with reader(workspace) as url:
            page = browser.new_page(viewport={"width": 1480, "height": 870},
                                    permissions=["clipboard-read", "clipboard-write"])
            page.set_default_timeout(15000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(url)
            if linked:
                page.click("#addProject")
                page.select_option("#wsKind", "configuration")
                page.fill("#wsPath", str(root))
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
            tree, card = page.locator("#tree"), page.locator("#outline")
            key = page.keyboard.press

            def show(name):
                page.fill("#filter", name)
                tree.get_by_text(name, exact=True).first.click()
                page.wait_for_function("name => active?.ready && active.n.label === name", arg=name)
                page.click("#locate")
                expect(tree.locator(".selected .label")).to_have_text(name)

            show("Приход")
            page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
            for first, last in (("Строки", "Марка"), ("Марка", "Строки")):
                card.get_by_text(first, exact=True).click()
                card.get_by_text(last, exact=True).click(modifiers=["ControlOrMeta"])
                key("ControlOrMeta+c")
                key("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                self.assertEqual(page.evaluate("active.structure.add.map(a => [a.kind,a.parent])"),
                                 [["Attribute", "0.0"], ["TabularSection", "0.0"]])
                page.click("#undoDraft")
            card.get_by_text("Масса", exact=True).click()
            card.get_by_text("Марка", exact=True).click(modifiers=["ControlOrMeta"])
            expect(card.locator(".picked")).to_have_count(2)
            key("ControlOrMeta+c")
            expect(page.locator("#status")).to_contain_text("Скопировано элементов — 2")
            text = page.evaluate("navigator.clipboard.readText()")
            self.assertIn("Марка — Строка (25)", text)
            self.assertIn("Масса — Число (12, 3)", text)
            page.fill("#filterOutline", "")
            page.focus("#filterOutline")
            key("ControlOrMeta+v")
            page.wait_for_function("document.getElementById('filterOutline').value.includes('Марка')")
            self.assertFalse(page.evaluate("active.dirty"))
            page.fill("#filterOutline", "")
            show("Цены")
            tree.get_by_text("Измерения", exact=True).first.click(button="right")
            mod = "⌘" if page.evaluate("/Mac/.test(navigator.platform)") else "Ctrl+"
            paste = page.locator("#context").get_by_role("menuitem", name="Вставить", exact=True)
            expect(paste.locator("small")).to_have_text(mod + "V")
            paste.click()
            page.wait_for_function("active.dirty && !active.previewing && active.n.kind === 'InformationRegister'")
            self.assertEqual(page.evaluate("active.doc.nodes.filter(n => n.kind === 'Dimension').map(n => n.name)"),
                             ["Марка", "Масса"])
            expect(card.locator(".picked")).to_have_text("Масса")
            page.click("#undoDraft")
            self.assertFalse(page.evaluate("active.doc.nodes.some(n => n.kind === 'Dimension')"))
            expect(tree.locator(".selected .label")).to_have_text("Цены")
            expect(page.locator("#save")).to_be_disabled()
            show("Приход")
            if not tree.get_by_text("Строки", exact=True).is_visible():
                tree.get_by_text("Табличные части", exact=True).first.click()
            tree.get_by_text("Строки", exact=True).first.click(button="right")
            menu = page.locator("#context")
            expect(menu.get_by_role("menuitem", name="Создать копию…")).to_contain_text("F9")
            expect(menu.get_by_role("menuitem", name="Копировать", exact=True)).to_contain_text(mod + "C")
            menu.get_by_role("menuitem", name="Копировать", exact=True).click()
            expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
            show("Склады")
            tree.focus()
            key("ControlOrMeta+v")
            page.wait_for_function("active.dirty && !active.previewing && active.n.kind === 'Catalog'")
            expect(card.locator(".picked")).to_have_text("Строки")
            card.get_by_text("Строки", exact=True).click(button="right")
            command = page.locator("#wsMenu").get_by_role("menuitem", name="Копировать", exact=True)
            expect(command.locator("small")).to_have_text(mod + "C")
            command.click()
            page.wait_for_function("document.getElementById('status').textContent.includes('Скопировано')")
            card.get_by_text("Строки", exact=True).click()
            key("ControlOrMeta+v")
            expect(card.locator(".picked")).to_have_text("Строки1")
            expect(tree.locator(".selected .label")).to_have_text("Строки1")
            page.click("#undoDraft")
            page.click("#undoDraft")
            self.assertFalse(page.evaluate("active.dirty"))
            show("Приход")
            page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
            card.get_by_text("Договор", exact=True).click()
            key("ControlOrMeta+c")
            expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
            show("Склады")
            tree.focus()
            key("ControlOrMeta+v")
            expect(page.locator("#status")).to_contain_text("Очищено: Связи параметров выбора у Договор")
            page.click("#undoDraft")
            page.evaluate("navigator.clipboard.writeText('Марка')")
            tree.focus()
            key("ControlOrMeta+v")
            expect(page.locator("#status")).to_contain_text("Скопируйте")
            self.assertFalse(page.evaluate("active.dirty"))
            if not linked:
                extension = fixture(self.folder / "Дополнение", True)
                page.click("#addProject")
                page.select_option("#wsKind", "extension")
                page.fill("#wsPath", str(extension.root))
                page.select_option("#wsParent", "main")
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                show("Приход")
                page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
                card.get_by_text("Марка", exact=True).click()
                tree.get_by_text("Марка", exact=True).click()
                tree.get_by_text("Масса", exact=True).click(modifiers=["ControlOrMeta"])
                expect(tree.locator(".selected")).to_have_count(2)
                key("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 2")
                show("Доп_Список")
                page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
                card.get_by_text("Реквизиты", exact=True).click(button="right")
                page.locator("#wsMenu").get_by_role("menuitem", name="Вставить").click()
                expect(card.locator(".picked")).to_have_text("Масса")
                page.click("#save")
                page.wait_for_function("!active.dirty && !active.saving")
                saved = xml(extension.path("Catalogs/Доп_Список.xml"))[0]
                self.assertEqual([e.text for e in saved.findall("ChildObjects/Attribute/Properties/Name")],
                                 ["Марка", "Масса"])
            self.assertFalse((root / ".build" / "BetterTools").exists())
            self.assertEqual(errors, [])
            page.close()

    def test_window_menu_in_navigator(self):
        url = self.enterContext(reader(self.dump.root))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = card_page(browser, url)
        install_menu(page)
        tree, card = open_members(page, "Склады")
        tree.focus()
        edit(page, "Copy")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        edit(page, "Paste")
        expect(page.locator("#wsFields")).to_contain_text("Склады1")
        page.click("#wsCancel")

        open_members(page)
        member_row(page, card, "Марка").click()
        tree.get_by_text("Марка", exact=True).click()
        tree.focus()
        page.evaluate("status('')")
        edit(page, "Copy")
        expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
        self.assertIn("Марка", page.evaluate("navigator.clipboard.readText()"))
        edit(page, "Paste")
        expect(card.locator(".picked")).to_have_text("Марка1")
        member_row(page, card, "Масса").click()
        edit(page, "Copy")
        edit(page, "Paste")
        expect(card.locator(".picked")).to_have_text("Масса1")

    def test_paste_of_a_member_from_the_shell(self):
        # WebKitGTK shows the page only text/plain: the shell reads the target of the copy.
        with reader(self.dump.root) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1480, "height": 870},
                                        permissions=["clipboard-read", "clipboard-write"])
                page.set_default_timeout(15000)
                page.goto(url)
                page.wait_for_selector("#tree .row")
                tree, card = page.locator("#tree"), page.locator("#outline")
                page.fill("#filter", "Приход")
                tree.get_by_text("Приход", exact=True).first.click()
                page.wait_for_function("name => active?.ready && active.n.label === name", arg="Приход")
                page.click("#locate")
                page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
                card.get_by_text("Марка", exact=True).click()
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                text = page.evaluate("""async () => {
                    const mime = "web application/x-bettertools-members";
                    const item = (await navigator.clipboard.read()).find(item => item.types.includes(mime));
                    return item ? item.getType(mime).then(blob => blob.text()) : null;
                }""")
                self.assertEqual([item["kind"] for item in json.loads(text)], ["Attribute"])
                # The page of WebKitGTK sees no such target at all: only the shell can supply it now.
                page.evaluate("() => navigator.clipboard.writeText('Марка')")
                page.evaluate("""text => {
                    window.reads = [];
                    window.oneCReadClipboard = async mime => { reads.push(mime); return text; };
                }""", text)
                card.get_by_text("Масса", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                self.assertEqual(page.evaluate("reads.at(-1)"), "web application/x-bettertools-members")
                self.assertEqual([item["kind"] for item in page.evaluate("active.structure.add")],
                                 ["Attribute"])
                # The owner has no such target: the same as an empty clipboard.
                page.click("#undoDraft")
                page.wait_for_function("!active.dirty")
                page.evaluate("() => { window.oneCReadClipboard = async () => null; }")
                # An undo redraws the rows and the focus leaves them: the paste needs its place again.
                card.get_by_text("Масса", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                expect(page.locator("#status")).to_contain_text(
                    "Скопируйте реквизит, табличную часть или значение в IDE.")
                self.assertFalse(page.evaluate("active.dirty"))
            finally:
                browser.close()

    def test_copy_and_paste_of_a_member_through_the_shell_on_linux(self):
        # The bridge of the Rust window on Linux hands the copy of the page to the shell, and a
        # paste that comes before the write waits for the copy in progress.
        with reader(self.dump.root) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1480, "height": 870})
                page.set_default_timeout(15000)
                page.goto(url)
                page.wait_for_selector("#tree .row")
                tree, card = page.locator("#tree"), page.locator("#outline")
                page.fill("#filter", "Приход")
                tree.get_by_text("Приход", exact=True).first.click()
                page.wait_for_function("name => active?.ready && active.n.label === name", arg="Приход")
                page.click("#locate")
                page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
                install_shell(page)
                card.get_by_text("Марка", exact=True).click()
                page.keyboard.press("ControlOrMeta+c")
                page.wait_for_function("messages.some(m => m.action === 'clipboardWrite')", timeout=10000)
                write = page.evaluate("messages.filter(m => m.action === 'clipboardWrite').at(-1)")
                self.assertEqual(write["data"]["mime"], "web application/x-bettertools-members")
                self.assertIn("Марка", write["data"]["text"])
                self.assertEqual([item["kind"] for item in json.loads(write["data"]["data"])],
                                 ["Attribute"])
                self.assertFalse(page.evaluate("messages.some(m => m.action === 'clipboard')"))
                # The shell has not written the copy yet: the paste waits for it and reads nothing.
                card.get_by_text("Масса", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                self.assertFalse(page.evaluate("messages.some(m => m.action === 'clipboard')"))
                self.assertFalse(page.evaluate("active.dirty"))
                page.evaluate("""() => {
                    const copy = messages.filter(m => m.action === "clipboardWrite").at(-1);
                    window.written = copy.data;
                    btDesktop.reply(copy.id, {});
                }""")
                page.wait_for_function("active.dirty && !active.previewing")
                self.assertEqual([item["kind"] for item in page.evaluate("active.structure.add")],
                                 ["Attribute"])
                self.assertEqual(page.evaluate(
                    "messages.filter(m => m.action === 'clipboard').at(-1).data.mime"),
                    "web application/x-bettertools-members")
            finally:
                browser.close()

    def test_copy_of_a_member_through_the_shell(self):
        # The shell of the Rust window on macOS writes the copy: WebKit forgets the gesture of the
        # user after the answer of the server and refuses a write from the page.
        with reader(self.dump.root) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1480, "height": 870})
                page.set_default_timeout(15000)
                page.goto(url)
                page.wait_for_selector("#tree .row")
                tree, card = page.locator("#tree"), page.locator("#outline")
                page.fill("#filter", "Приход")
                tree.get_by_text("Приход", exact=True).first.click()
                page.wait_for_function("name => active?.ready && active.n.label === name", arg="Приход")
                page.click("#locate")
                page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
                page.evaluate("""() => {
                    const denied = async () => { throw new DOMException("Access denied", "NotAllowedError"); };
                    Object.defineProperty(navigator, "clipboard", {value: {read: denied, write: denied}});
                    window.writes = [];
                    window.oneCWriteClipboard = async (mime, text, data) => { writes.push([mime, text, data]); };
                }""")
                card.get_by_text("Марка", exact=True).click()
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                mime, text, data = page.evaluate("writes.at(-1)")
                self.assertEqual(mime, "web application/x-bettertools-members")
                self.assertIn("Марка", text)
                self.assertEqual([item["kind"] for item in json.loads(data)], ["Attribute"])
                # A refusal of the shell is shown in the language of the page.
                page.evaluate("() => { window.oneCWriteClipboard = async () => { throw Error('not-written'); }; }")
                page.evaluate("status('')")
                card.get_by_text("Масса", exact=True).click()
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Не удалось записать буфер обмена.")
                page.evaluate("() => { window.oneCWriteClipboard = async () => { throw Error('too-large'); }; }")
                page.evaluate("status('')")
                card.get_by_text("Масса", exact=True).click()
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text(
                    "Выделенные элементы занимают больше 32 МБ.")
                self.assertFalse(page.evaluate("active.dirty"))
            finally:
                browser.close()

    def test_copy_of_a_member_during_a_save(self):
        with reader(self.dump.root) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = card_page(browser, url)
                tree, card = open_members(page)
                # A previous copy stays in the clipboard until the new one is written.
                member_row(page, card, "Марка").click()
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                self.assertIn("Марка", page.evaluate("navigator.clipboard.readText()"))
                page.evaluate("""() => {
                    window.clipboardWrites = 0;
                    const clipboard = navigator.clipboard;
                    Object.defineProperty(navigator, "clipboard", {value: {
                        read: (...args) => clipboard.read(...args),
                        readText: (...args) => clipboard.readText(...args),
                        write: items => { clipboardWrites++; return clipboard.write(items); },
                    }});
                }""")
                # A draft change, then a real save whose answer the test holds back.
                card.get_by_text("Строки", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                hold_save(page)
                member_row(page, card, "Марка").click()
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!!active.saving")
                # The copy pressed during the save takes the member of the key press and not the
                # previous one: it waits for the end of the save and for the rebuilt navigator nodes.
                member_row(page, card, "Масса").click()
                page.keyboard.press("ControlOrMeta+c")
                # A click on another member during the wait does not change the copy.
                member_row(page, card, "Договор").click()
                self.assertEqual(page.evaluate("clipboardWrites"), 0)
                expect(page.locator("#status")).to_contain_text("Сохранение…")
                page.evaluate("release()")
                page.wait_for_function("!active.saving && !active.dirty")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                self.assertEqual(page.evaluate("clipboardWrites"), 1)
                # The text of a copy has a line for each member: its name and its type.
                self.assertRegex(page.evaluate("navigator.clipboard.readText()"), r"\AМасса — [^\n]+\Z")
                # A member that changes while the save is running is refused, the clipboard is kept.
                card.get_by_text("Строки", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                written = page.evaluate("clipboardWrites")
                page.evaluate("""() => {
                    const post = metadataTools.post;
                    window.held = Promise.withResolvers();
                    window.release = () => { metadataTools.post = post; held.resolve(); };
                    metadataTools.post = async (name, body, ...rest) => {
                        if (name !== "save") return post(name, body, ...rest);
                        await held.promise;
                        const data = await post(name, body, ...rest);
                        // The object has changed while the answer was on its way.
                        data.nodes.find(n => n.kind === "Attribute" && n.parent === data.nodes[0].id &&
                            n.name === "Масса").name = "Другая";
                        return data;
                    };
                }""")
                member_row(page, card, "Масса").click()
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!!active.saving")
                page.keyboard.press("ControlOrMeta+c")
                self.assertNotIn("изменился", page.locator("#status").text_content())
                page.evaluate("release()")
                page.wait_for_function("!active.saving")
                expect(page.locator("#status")).to_contain_text(
                    "Состав объекта изменился. Повторите копирование.")
                self.assertEqual(page.evaluate("clipboardWrites"), written)
                self.assertIn("Масса", page.evaluate("navigator.clipboard.readText()"))
            finally:
                browser.close()

    def test_paste_during_a_save_is_refused(self):
        with reader(self.dump.root) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = card_page(browser, url)
                tree, card = open_members(page)
                members = ("() => active.doc.nodes.filter(n => n.kind === 'Attribute' "
                           "&& n.name.startsWith('Масса')).length")
                member_row(page, card, "Марка").click()
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                card.get_by_text("Строки", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                count = page.evaluate(members)
                hold_save(page)
                member_row(page, card, "Масса").click()
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!!active.saving")
                # A copy waits for the end of the save, a paste is refused at once: it must not be
                # held back and applied after the save.
                page.keyboard.press("ControlOrMeta+c")
                page.keyboard.press("ControlOrMeta+v")
                expect(page.locator("#status")).to_contain_text("Сейчас объект нельзя изменить.")
                page.evaluate("release()")
                page.wait_for_function("!active.saving && !active.dirty")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                self.assertEqual(page.evaluate(members), count)
                # The object itself in the navigator: the clipboard is read first, since it may hold
                # an object, and the members are refused after it.
                card.get_by_text("Строки", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                count = page.evaluate(members)
                hold_save(page)
                member_row(page, card, "Масса").click()
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!!active.saving")
                page.keyboard.press("ControlOrMeta+c")
                tree.get_by_text("Приход", exact=True).first.click()
                page.keyboard.press("ControlOrMeta+v")
                page.evaluate("release()")
                page.wait_for_function("!active.saving && !active.dirty")
                expect(page.locator("#status")).to_contain_text("Сейчас объект нельзя изменить.")
                self.assertEqual(page.evaluate(members), count)
            finally:
                browser.close()

    def test_focus_of_the_member_row_after_a_save(self):
        with reader(self.dump.root) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = card_page(browser, url)
                tree, card = open_members(page)
                member_row(page, card, "Марка").click()
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                card.get_by_text("Строки", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                # Ctrl+S with the focus on the row of the member keeps the focus on the same row:
                # the next Ctrl+C belongs to this member without another click.
                member_row(page, card, "Марка").click()
                self.assertEqual(page.evaluate("document.activeElement.dataset.ref"),
                                 page.evaluate("active.ref"))
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!active.dirty && !active.saving")
                self.assertEqual(page.evaluate("document.activeElement.dataset.ref"),
                                 page.evaluate("active.ref"))
                self.assertTrue(page.evaluate("!!document.activeElement.closest('#outline')"))
                expect(card.locator(".picked")).to_have_text("Марка")
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                # The focus moved during the save stays where the user has put it.
                card.get_by_text("Строки", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                hold_save(page)
                member_row(page, card, "Масса").click()
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!!active.saving")
                page.click("#filterOutline")
                page.evaluate("release()")
                page.wait_for_function("!active.saving && !active.dirty")
                self.assertEqual(page.evaluate("document.activeElement.id"), "filterOutline")
                # A click on another member during the save wins: the focus comes back to it.
                card.get_by_text("Строки", exact=True).click()
                page.keyboard.press("ControlOrMeta+v")
                page.wait_for_function("active.dirty && !active.previewing")
                hold_save(page)
                member_row(page, card, "Марка").click()
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!!active.saving")
                member_row(page, card, "Масса").click()
                page.evaluate("release()")
                page.wait_for_function("!active.saving && !active.dirty")
                self.assertTrue(page.evaluate("!!document.activeElement.closest('#outline')"))
                self.assertEqual(page.evaluate("document.activeElement.dataset.ref"),
                                 page.evaluate("active.ref"))
                page.keyboard.press("ControlOrMeta+c")
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                self.assertIn("Масса", page.evaluate("navigator.clipboard.readText()"))
            finally:
                browser.close()

    def test_copy_of_a_member_from_the_navigator_without_a_tab(self):
        with reader(self.dump.root) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = card_page(browser, url)
                # The member is found by the navigator search and copied from it: the object has no
                # open tab, so the copy reads the document of the project.
                page.fill("#filter", "Документ.Приход.Реквизиты.Масса")
                page.locator("#tree").get_by_text("Масса", exact=True).first.click(button="right")
                page.locator("#context").get_by_text("Копировать", exact=True).click()
                expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
                self.assertFalse(page.evaluate("tabs.some(t => t.mode === 'object')"))
                self.assertIn("Масса", page.evaluate("navigator.clipboard.readText()"))
            finally:
                browser.close()
