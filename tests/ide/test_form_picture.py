"""Pictures of managed forms in a synthetic Designer export."""

import unittest

import test_reader
import test_subsystem_picture
from test_mcp_extension import support
from test_thumbnails import png
from check_forms import descriptor, expect, write
from form_resources import replace_pictures
from incremental import VersionIndex
from metadata import xml
from properties import inspect_xml, patch_xml

FORM = "Catalogs/Товары/Forms/Карточка"
LAYOUT = FORM + "/Ext/Form.xml"
LOCAL = FORM + "/Ext/Form/Items/Знак/Picture.png"
COMMON = "CommonPicture.Доставка"
PRINT = "StdPicture.Print"
PHOTO = '<Picture><xr:Abs>Picture.png</xr:Abs><xr:LoadTransparent>false</xr:LoadTransparent></Picture>'
ITEMS = f"""<ChildItems>
    <Button name="Печать" id="1"><CommandName>Form.Command.Вывести</CommandName></Button>
    <Button name="Копия" id="2"><CommandName>Form.Command.Вывести</CommandName>
        <Picture><xr:Ref>StdPicture.Write</xr:Ref></Picture></Button>
    <PictureDecoration name="Знак" id="3">{PHOTO}</PictureDecoration>
    <Popup name="Меню" id="4"/>
    <Pages name="Разделы" id="5"><ChildItems><Page name="Данные" id="6"/></ChildItems></Pages>
    <LabelDecoration name="Надпись" id="7"/>
</ChildItems>"""
SOURCE = f"""<Form xmlns:xr="xr" xmlns:v8="v8" version="2.20">{ITEMS}
    <Commands><Command name="Вывести" id="1"><Action>Печать</Action></Command></Commands>
</Form>"""


def pictures(doc):
    return {n["name"]: p for n in doc["nodes"] for p in n["props"] if p["kind"] == "picture"}


class FormPicture(unittest.TestCase):
    api = test_reader.Reader.api
    put = test_subsystem_picture.SubsystemPicture.put
    open = test_subsystem_picture.SubsystemPicture.open

    def setUp(self):
        test_subsystem_picture.SubsystemPicture.setUp(self)
        write(self.root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", "<Form>Карточка</Form>"))
        write(self.root, FORM + ".xml", descriptor("Form", "Карточка"))
        write(self.root, LAYOUT, SOURCE)
        self.local = self.root / LOCAL
        self.local.parent.mkdir(parents=True)
        self.local.write_bytes(png(220, 64, 32))

    def test_schema_order_clear_and_preservation(self):
        for version in ("2.20", "2.21"):
            raw = SOURCE.replace("2.20", version).replace("\n", "\r\n").encode("utf-8-sig")
            props = pictures(inspect_xml(raw))
            self.assertEqual(set(props), {"Печать", "Копия", "Знак", "Меню", "Данные", "Вывести"})
            self.assertEqual(patch_xml(raw, {p["id"]: p["value"] for p in props.values()}), raw)
            saved = patch_xml(raw, {p["id"]: COMMON for p in props.values()})
            self.assertEqual(saved.count(b"<xr:LoadTransparent>true</xr:LoadTransparent>"), 6)
            self.assertNotIn(b"\n", saved.replace(b"\r\n", b""))
            form = xml(saved)
            self.assertEqual([c.tag for c in form.find("ChildItems/Button")], ["CommandName", "Picture"])
            self.assertEqual([c.tag for c in form.find("Commands/Command")], ["Picture", "Action"])
            empty = patch_xml(saved, {p["id"]: "" for p in pictures(inspect_xml(saved)).values()})
            self.assertIsNone(xml(empty).find(".//Picture"))
            for extra in ("<!--keep-->", "<Other/>"):
                other = raw.replace(b"</Picture>", extra.encode() + b"</Picture>")
                self.assertNotIn("Знак", pictures(inspect_xml(other)))
                with self.assertRaises(ValueError):
                    patch_xml(other, {props["Знак"]["id"]: PRINT})

    def test_unknown_file_is_read_only(self):
        write(self.root, LAYOUT, SOURCE.replace("Picture.png", "Other.bin"))
        doc = self.api("document", path=LAYOUT)
        self.assertNotIn("Знак", pictures(doc))
        self.api("save", dict(path=LAYOUT, revision=doc["revision"],
                              changes={pictures(doc)["Меню"]["id"]: PRINT}))
        self.assertEqual(xml(self.root / LAYOUT).findtext("ChildItems/PictureDecoration/Picture/Abs"), "Other.bin")

    def test_failed_publication_restores_picture(self):
        doc = self.api("document", path=LAYOUT)
        raw = (self.root / LAYOUT).read_bytes()
        cleared = patch_xml(raw, {pictures(doc)["Знак"]["id"]: ""})
        with self.assertRaisesRegex(ValueError, "conflict"):
            with replace_pictures(self.root, LAYOUT, raw, cleared, doc["pictureStamps"], ValueError):
                self.assertFalse(self.local.exists())
                raise ValueError("conflict")
        self.assertEqual(self.local.read_bytes(), png(220, 64, 32))

    def test_stale_file_and_partial_load(self):
        doc = self.api("document", path=LAYOUT)
        uid = xml(self.root / (FORM + ".xml"))[0].get("uuid")
        index = VersionIndex('<ConfigDumpInfo><ConfigVersions>'
            f'<Metadata name="Catalog.Товары.Form.Карточка" id="{uid}" configVersion="1"/>'
            '<Metadata name="Catalog.Товары.Form.Карточка.Form" id="layout" configVersion="1"/>'
            '</ConfigVersions></ConfigDumpInfo>')
        previous = {FORM + ".xml": "same", LAYOUT: doc["revision"], LOCAL: "same"}
        saved = self.api("save", dict(path=LAYOUT, revision=doc["revision"],
                                     changes={pictures(doc)["Вывести"]["id"]: COMMON}))
        current = {**previous, LAYOUT: saved["revision"]}
        plan = index.plan(self.root, previous, current)
        self.assertEqual(plan.dependencies, {LOCAL})
        self.assertIn(PHOTO.encode(), (self.root / LAYOUT).read_bytes())
        self.assertEqual(saved["layout"]["children"][0]["picture"], COMMON)
        self.assertEqual(saved["layout"]["children"][1]["picture"], "StdPicture.Write")
        change = dict(path=LAYOUT, revision=saved["revision"], pictureStamps=saved["pictureStamps"],
                      changes={pictures(saved)["Знак"]["id"]: PRINT})
        self.local.write_bytes(b"changed")
        self.api("save", change, 409)
        self.assertEqual(self.local.read_bytes(), b"changed")
        change["pictureStamps"] = self.api("document", path=LAYOUT)["pictureStamps"]
        final = self.api("save", change)
        self.assertFalse(self.local.exists())
        plan = index.plan(self.root, current, {FORM + ".xml": "same", LAYOUT: final["revision"]})
        self.assertEqual(set(plan.files), {FORM + ".xml", LAYOUT})
        self.assertEqual(plan.existing, {uid, "layout"})
        self.assertFalse(plan.dependencies)

    def editor(self, prefix=""):
        page = self.open(prefix + FORM + ".xml")
        page.wait_for_function("active?.mode === 'form' && active.ready")
        if not page.locator("#palette").is_visible():
            page.dispatch_event("#panelToggle", "click")
        return page

    def test_draft_inheritance_and_selection(self):
        page = self.editor()
        parts = page.locator("#outline .part")
        field = page.locator("#palette .pictureRef input")
        clear = page.locator("#palette").get_by_label("Очистить картинку")
        dialog = page.locator(".picturePicker")
        first = page.locator('#preview [title="Печать"]')
        second = page.locator('#preview [title="Копия"]')
        photo = page.locator('#preview [title="Знак"]')
        parts.get_by_text("Надпись", exact=True).click()
        expect(field).to_have_count(0)
        page.locator("#dataTabs").get_by_text("Команды", exact=True).click()
        page.locator("#formData [data-field]").get_by_text("Вывести", exact=True).click()
        field.click()
        dialog.get_by_role("searchbox").fill("отгруз")
        option = dialog.locator(f'button[title="{COMMON}"]')
        expect(option.locator("img")).to_be_visible()
        option.click()
        expect(first.locator("img")).to_be_visible()
        expect(second.locator('[data-picture="save"]')).to_be_visible()
        parts.get_by_text("Копия", exact=True).click()
        clear.click()
        expect(second.locator("img")).to_be_visible()
        page.click("#undoDraft")
        parts.get_by_text("Печать", exact=True).click(modifiers=["ControlOrMeta"])
        expect(field).to_have_attribute("placeholder", "Разные значения")
        clear.click()
        expect(second.locator("img")).to_be_visible()
        field.click()
        expect(dialog.locator('button[title^="StdPicture."]')).to_have_count(18)
        dialog.locator(f'button[title="{PRINT}"]').click()
        expect(first.locator(".glyph")).to_be_visible()
        expect(second.locator(".glyph")).to_be_visible()
        page.click("#undoDraft")
        expect(second.locator("img")).to_be_visible()
        page.click("#undoDraft")
        expect(second.locator('[data-picture="save"]')).to_be_visible()
        parts.get_by_text("Знак", exact=True).click()
        expect(photo.locator("img")).to_be_visible()
        field.click()
        dialog.locator(f'button[title="{PRINT}"]').click()
        expect(photo.locator(".glyph")).to_be_visible()
        page.click("#undoDraft")
        expect(photo.locator("img")).to_be_visible()
        self.assertEqual(self.local.read_bytes(), png(220, 64, 32))
        page.click("#redoDraft")
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        self.assertFalse(self.local.exists())
        expect(first.locator("img")).to_be_visible()
        form = xml(self.root / LAYOUT)
        self.assertIsNone(form.find("ChildItems/Button").find("Picture"))
        self.assertEqual(form.findtext("Commands/Command/Picture/Ref"), COMMON)
        self.assertEqual(form.findtext("ChildItems/PictureDecoration/Picture/Ref"), PRINT)

    def test_locked(self):
        support(self.root, FORM + ".xml", 0)
        page = self.editor()
        page.locator("#outline .part").get_by_text("Знак", exact=True).click()
        expect(page.locator("#palette").get_by_label("Выбрать картинку")).to_be_disabled()
        doc = self.api("document", path=LAYOUT)
        self.api("save", dict(path=LAYOUT, revision=doc["revision"], pictureStamps=doc["pictureStamps"],
                              changes={pictures(doc)["Знак"]["id"]: ""}), 400)
        self.assertTrue(self.local.exists())

    def test_borrowed_outside_workspace(self):
        ext = self.root.parent / "Дополнение"
        write(ext, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<Catalog>Товары</Catalog><CommonPicture>Склад</CommonPicture>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        write(ext, "CommonPictures/Склад.xml", descriptor("CommonPicture", "Склад"))
        for path in ("Catalogs/Товары.xml", FORM + ".xml"):
            raw = (self.root / path).read_text("utf-8-sig")
            link = xml(self.root / path)[0].get("uuid")
            write(ext, path, raw.replace("<Name>", "<ObjectBelonging>Adopted</ObjectBelonging><Name>")
                  .replace("<Comment/>", f"<ExtendedConfigurationObject>{link}</ExtendedConfigurationObject>"))
        write(ext, LAYOUT, SOURCE.replace("</Form>", f"<BaseForm>{ITEMS}</BaseForm></Form>"))
        (ext / LOCAL).parent.mkdir(parents=True)
        (ext / LOCAL).write_bytes(self.local.read_bytes())
        project = self.api("workspace", dict(op="project", kind="extension", owner="main", path=str(ext),
                           revision=self.workspace.state["revision"]))["projects"][-1]
        page = self.editor(project["prefix"])
        page.locator("#outline .part").get_by_text("Знак", exact=True).click()
        page.locator("#palette .pictureRef input").click()
        expect(page.locator('.picturePicker button[title^="CommonPicture."]')).to_have_count(1)
        page.locator('.picturePicker button[title="CommonPicture.Склад"]').click()
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        result = xml(ext / LAYOUT)
        self.assertEqual(result.findtext("ChildItems/PictureDecoration/Picture/Ref"), "CommonPicture.Склад")
        self.assertEqual(result.findtext("BaseForm/ChildItems/PictureDecoration/Picture/Abs"), "Picture.png")
        self.assertEqual((ext / LOCAL).read_bytes(), self.local.read_bytes())
        self.assertIn(PHOTO.encode(), (self.root / LAYOUT).read_bytes())
