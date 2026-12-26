"""Copying Designer members in the navigator and in the object draft."""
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
from designer_xml import namespaces
from metadata import Dump, object_path, xml
from properties import inspect_xml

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


def fixture(root, extension=False):
    generated = "".join(f'<xr:GeneratedType name="Document{role}.Приход.Строки" category="{role}">'
                        f'<xr:TypeId>{uuid4()}</xr:TypeId><xr:ValueId>{uuid4()}</xr:ValueId></xr:GeneratedType>'
                        for role in ("TabularSection", "TabularSectionRow"))
    columns = field("Артикул") + field("Вес", NUMBER) + field("Готов", "<v8:Type>xs:boolean</v8:Type>")
    table = (f'<TabularSection uuid="{uuid4()}"><InternalInfo>{generated}</InternalInfo><Properties><Name>Строки</Name>'
             f'<Synonym/><Comment/><LineNumberLength>9</LineNumberLength></Properties>'
             f'<ChildObjects>{columns}</ChildObjects></TabularSection>')
    children = field("Марка", props="<Indexing>Index</Indexing>") + field("Масса", NUMBER)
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
        text = header + namespaces("v8 xr cfg xs xsi", "2.20") + text[text.index(">"):]
        write(root, "Configuration.xml" if kind == "Configuration" else object_path(kind, name), text)
    return Dump(root)


def request(dump, path, preview=False, **body):
    rev = app.revision(dump.path(path).read_bytes())
    return app.save(dump, dict(path=path, revision=rev, changes={}, **body), preview)


def copy(dump, path, *names):
    nodes = inspect_xml(dump.path(path).read_bytes())["nodes"]
    refs = [next(n["id"] for n in nodes if n["name"] == name) for name in names]
    items = request(dump, path, True, copyMembers=refs)["items"]
    return [dict(item, token=str(uuid4()), parent="0.0") for item in items]


class Clipboard(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        self.dump = fixture(self.folder / "Основа")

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
        self.assertEqual([t.get("name") for t in table.findall("InternalInfo/GeneratedType")],
                         ["CatalogTabularSection.Склады.Строки", "CatalogTabularSectionRow.Склады.Строки"])
        cols = table.find("ChildObjects")
        self.assertEqual([c.findtext("Properties/Name") for c in cols], ["Артикул", "Вес", "Готов"])
        self.assertEqual(cols[1].findtext("Properties/Type/NumberQualifiers/FractionDigits"), "3")
        self.assertIsNone(cols[0].find("Properties/Use"))
        ids = [e.get("uuid") for e in [table, *cols]] + [e.text for e in table.findall("InternalInfo/GeneratedType/*")]
        self.assertEqual(len(set(ids)), 8)
        self.assertTrue(all(uid.encode() not in before for uid in ids))
        self.assertIn(table.get("uuid"), [n.get("supportId") for n in preview["nodes"]])
        self.assertEqual(source.read_bytes(), before)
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
        dimension, value = xml(self.dump.path(ACC))[0].find("ChildObjects")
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
                page.click("#locate")
                expect(tree.locator(".selected .label")).to_have_text(name)

            show("Приход")
            page.locator("#objectTabs").get_by_text("Данные", exact=True).click()
            card.get_by_text("Марка", exact=True).click()
            card.get_by_text("Масса", exact=True).click(modifiers=["ControlOrMeta"])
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
            page.locator("#context").get_by_text("Вставить", exact=True).click()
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
            tree.get_by_text("Строки", exact=True).first.click()
            key("ControlOrMeta+c")
            expect(page.locator("#status")).to_contain_text("Скопировано элементов — 1")
            show("Склады")
            tree.focus()
            key("ControlOrMeta+v")
            page.wait_for_function("active.dirty && !active.previewing && active.n.kind === 'Catalog'")
            expect(card.locator(".picked")).to_have_text("Строки")
            card.get_by_text("Строки", exact=True).click(button="right")
            page.locator("#wsMenu").get_by_text("Копировать", exact=True).click()
            page.wait_for_function("document.getElementById('status').textContent.includes('Скопировано')")
            card.get_by_text("Строки", exact=True).click()
            key("ControlOrMeta+v")
            expect(card.locator(".picked")).to_have_text("Строки1")
            expect(tree.locator(".selected .label")).to_have_text("Строки1")
            page.click("#undoDraft")
            page.click("#undoDraft")
            self.assertFalse(page.evaluate("active.dirty"))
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
