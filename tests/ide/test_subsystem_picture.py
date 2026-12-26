"""Picture references in Designer metadata, on synthetic exports only."""

import unittest

import test_reader
from test_mcp_extension import support
import test_thumbnails
from check_forms import descriptor, expect, sync_playwright, write
from incremental import VersionIndex
from metadata import xml
from properties import inspect_xml, patch_xml
from restructure import described

ROOT = "Subsystems/Продажи.xml"
NESTED = "Subsystems/Продажи/Subsystems/Опт.xml"
PICTURE = "CommonPicture.Доставка"
STANDARD = "StdPicture.Print"
MISSING = "CommonPicture.Архив"


def picture(doc):
    return next(p for n in doc["nodes"] for p in n["props"] if p["key"] == "Picture")


def reference(value):
    return f"<Picture><xr:Ref>{value}</xr:Ref><xr:LoadTransparent>false</xr:LoadTransparent></Picture>"


class SubsystemPicture(unittest.TestCase):
    api = test_reader.Reader.api
    put = test_thumbnails.Thumbnails.put

    def setUp(self):
        test_reader.Reader.setUp(self)
        write(self.root, "Configuration.xml", descriptor("Configuration", "Учёт",
              "<Subsystem>Продажи</Subsystem><CommonPicture>Доставка</CommonPicture>"
              "<CommonCommand>Печать</CommonCommand><Catalog>Товары</Catalog>"))
        write(self.root, ROOT, descriptor("Subsystem", "Продажи", "<Subsystem>Опт</Subsystem>", "<Picture/><Content/>"))
        write(self.root, NESTED, descriptor("Subsystem", "Опт", properties=(
            "<Synonym/><IncludeInCommandInterface>true</IncludeInCommandInterface>"
            "<UseOneCommand>false</UseOneCommand><Explanation/>" + reference(MISSING) + "<Content/>")))
        write(self.root, "CommonPictures/Доставка.xml", descriptor("CommonPicture", "Доставка").replace(
            "<Comment/>", "<Synonym><item><lang>ru</lang><content>Отгрузка</content></item></Synonym>"))
        self.put("Доставка", "png", test_thumbnails.png(20, 134, 207))
        write(self.root, "CommonCommands/Печать.xml", descriptor("CommonCommand", "Печать", properties="<Picture/>"))
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары",
              '<Command><Properties><Name>Этикетка</Name><Picture/></Properties></Command>'))

    def test_preserve_and_clear(self):
        old = ("<Picture><xr:Ref>StdPicture.Другая</xr:Ref><xr:LoadTransparent>true</xr:LoadTransparent>"
               '<xr:TransparentPixel x="1" y="2"/></Picture>')
        raw = descriptor("Subsystem", "Склад", properties=old).encode("utf-8-sig")
        doc = inspect_xml(raw)
        field = picture(doc)
        self.assertEqual((field["kind"], field["value"]), ("picture", "StdPicture.Другая"))
        comment = next(p["id"] for p in doc["nodes"][0]["props"] if p["key"] == "Comment")
        self.assertEqual(patch_xml(raw, {field["id"]: field["value"], comment: "А"}),
                         raw.replace(b"<Comment/>", "<Comment>А</Comment>".encode()))
        self.assertEqual(patch_xml(raw, {field["id"]: ""}), raw.replace(old.encode(), b"<Picture/>"))
        for bad in ("Catalog.Товары", "CommonPicture.", "StdPicture.A.B", "CommonPicture.<X/>"):
            with self.assertRaises(ValueError):
                patch_xml(raw, {field["id"]: bad})
        for extra in ("<xr:Abs>Picture.png</xr:Abs>", "<!--keep-->", "<Other/>"):
            source = raw.replace(b"</Picture>", extra.encode() + b"</Picture>")
            self.assertEqual(picture(inspect_xml(source))["kind"], "readonly")
            with self.assertRaises(ValueError):
                patch_xml(source, {field["id"]: ""})

    def test_partial_update(self):
        path = self.root / NESTED
        doc = self.api("document", path=NESTED)
        body = dict(path=NESTED, revision=doc["revision"], changes={picture(doc)["id"]: PICTURE})
        saved = self.api("save", body)
        self.api("save", body, 409)
        self.assertEqual(picture(saved)["value"], PICTURE)
        self.assertIn(f"<xr:Ref>{PICTURE}</xr:Ref>".encode(), path.read_bytes())
        self.assertIn(b"<xr:LoadTransparent>true</xr:LoadTransparent>", path.read_bytes())
        obj = xml(path)[0]
        uid = obj.get("uuid")
        index = VersionIndex('<ConfigDumpInfo><ConfigVersions><Metadata name="Subsystem.Продажи.Subsystem.Опт" '
                             f'id="{uid}" configVersion="1"/></ConfigVersions></ConfigDumpInfo>')
        plan = index.plan(self.root, {NESTED: doc["revision"]}, {NESTED: saved["revision"]})
        self.assertEqual((plan.files, plan.existing), ([NESTED], {uid}))
        self.assertFalse(described(ROOT) or described(NESTED))

    def open(self, path):
        self.api("workspace")
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1500, "height": 880})
        page.goto(f"http://127.0.0.1:{self.server.server_port}")
        page.wait_for_selector("#tree .row")
        page.evaluate("async path => choose(await resolveFileNode(path))", path)
        return page

    def test_browser_picture(self):
        page = self.open(NESTED)
        row = page.locator("#objectPage .pictureRef")
        field = row.locator("input")
        expect(field).to_have_value(MISSING)
        row.get_by_label("Выбрать картинку").click()
        dialog = page.locator(".picturePicker")
        search = dialog.get_by_role("searchbox")
        search.fill("нет совпадений")
        expect(dialog).to_contain_text("Ничего не найдено")
        search.press("Escape")
        expect(dialog).to_have_count(0)
        expect(field).to_have_value(MISSING)
        row.get_by_label("Выбрать картинку").click()
        search.fill("отГРУЗ")
        option = dialog.locator("button[title='" + PICTURE + "']")
        expect(option.locator("img")).to_be_visible()
        expect(dialog.locator(".pictureOptions button:visible")).to_have_count(1)
        search.fill("дост")
        option.click()
        expect(field).to_have_value(PICTURE)
        self.assertTrue(field.evaluate("e => e.scrollWidth <= e.clientWidth"))
        expect(page.locator("#palette .pictureRef input")).to_have_value(PICTURE)
        expect(page.locator("#tabs .tab.active.dirty")).to_have_count(1)
        field.click()
        search.fill("print")
        search.press("Enter")
        expect(field).to_have_value(STANDARD)
        page.click("#undoDraft")
        expect(field).to_have_value(PICTURE)
        page.click("#undoDraft")
        expect(field).to_have_value(MISSING)
        expect(page.locator("#save")).to_be_disabled()
        page.click("#redoDraft")
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        path = self.root / NESTED
        self.assertEqual(xml(path).findtext("Subsystem/Properties/Picture/Ref"), PICTURE)
        row.get_by_label("Очистить картинку").click()
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertIn(b"<Picture/>", path.read_bytes())
        field.click()
        dialog.locator('button[title="StdPicture.Print"]').click()
        changed = path.read_bytes().replace(b"<Picture/>", reference(MISSING).encode())
        path.write_bytes(changed)
        page.wait_for_function("active.pendingMetadata")
        page.click("#save")
        # The watcher can replace the answer of the server with its own message.
        expect(page.locator("#status")).to_contain_text("изменён", ignore_case=True)
        self.assertEqual(path.read_bytes(), changed)
        expect(field).to_have_value(STANDARD)
        page.click("#undoDraft")
        expect(field).to_have_value(MISSING, timeout=10000)

    def test_support_and_commands(self):
        support(self.root, ROOT, 0)
        page = self.open(ROOT)
        button = page.locator("#objectPage").get_by_label("Выбрать картинку")
        expect(button).to_be_disabled()
        expect(button).to_have_attribute("title", "Изменение запрещено правилами поддержки")
        doc = self.api("document", path=ROOT)
        self.api("save", dict(path=ROOT, revision=doc["revision"], changes={picture(doc)["id"]: STANDARD}), 400)
        for path in ("CommonCommands/Печать.xml", "Catalogs/Товары.xml"):
            if path.startswith("CommonCommands"):
                # A double click opens the command module. The card is in the context menu.
                page.fill("#filter", "Печать")
                page.locator("#tree .row").filter(has=page.get_by_text("Печать", exact=True)).click(button="right")
                page.locator("#context").get_by_text("Свойства", exact=True).click()
                page.wait_for_function("path => active?.ready && active.path === path", arg=path)
                expect(page.locator("#objectPage .pictureRef input")).to_be_enabled()
            else:
                page.evaluate("async path => choose(await resolveFileNode(path))", path)
                page.locator("#objectTabs").get_by_text("Команды", exact=True).click()
                page.locator("#outline .part").filter(has_text="Этикетка").click()
            if not page.locator("#palette").is_visible():
                page.dispatch_event("#panelToggle", "click")
            page.locator("#palette .pictureRef input").click()
            page.locator('.picturePicker button[title="StdPicture.Print"]').click()
            page.click("#save")
            page.wait_for_function("!active.dirty && !active.saving")
            self.assertEqual(xml(self.root / path).findtext(".//Picture/Ref"), STANDARD)

    def test_adopted_outside_workspace(self):
        ext = self.root.parent / "Расширение"
        write(ext, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<Subsystem>Продажи</Subsystem><CommonPicture>Склад</CommonPicture>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        base = (self.root / ROOT).read_bytes()
        link = xml(base)[0].get("uuid")
        write(ext, ROOT, descriptor("Subsystem", "Продажи", properties=(
              f"<ExtendedConfigurationObject>{link}</ExtendedConfigurationObject><Content/>")).replace(
              "<Name>", "<ObjectBelonging>Adopted</ObjectBelonging><Name>"))
        write(ext, "CommonPictures/Склад.xml", descriptor("CommonPicture", "Склад").replace(
              "<Name>", "<ObjectBelonging>Adopted</ObjectBelonging><Name>"))
        project = self.api("workspace", dict(op="project", kind="extension", owner="main", path=str(ext),
                                              revision=self.workspace.state["revision"]))["projects"][-1]
        page = self.open(project["prefix"] + ROOT)
        page.locator("#objectPage .pictureRef input").click()
        # 1C replaces a reference to a picture that is not in the extension with 0.
        expect(page.locator('.picturePicker button[title^="CommonPicture."]')).to_have_count(1)
        page.locator('.picturePicker button[title="CommonPicture.Склад"]').click()
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        props = xml(ext / ROOT).find("Subsystem/Properties")
        self.assertEqual([p.tag for p in props][-2:], ["Picture", "Content"])
        self.assertEqual(props.findtext("Picture/Ref"), "CommonPicture.Склад")
        self.assertEqual(props.findtext("Picture/LoadTransparent"), "true")
        self.assertEqual((self.root / ROOT).read_bytes(), base)
