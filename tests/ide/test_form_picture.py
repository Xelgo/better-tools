"""Pictures of managed forms in a synthetic Designer export."""

from base64 import b64encode
import unittest
from unittest.mock import Mock
from zipfile import ZipFile

import test_reader
import test_mcp_modules
import test_subsystem_picture
from test_mcp_extension import support
from test_thumbnails import png
from check_extension_archive import hashes
from check_forms import descriptor, expect, write
from form_resources import picture_paths, replace_pictures
from incremental import VersionIndex, zip_steps
from metadata import Dump, xml
from properties import inspect_xml, patch_xml

FORM = "Catalogs/Товары/Forms/Карточка"
LAYOUT = FORM + "/Ext/Form.xml"
LOCAL = FORM + "/Ext/Form/Items/Знак/Picture.png"
COMMAND = FORM + "/Ext/Form/Items/Picture.png"
BUTTON = FORM + "/Ext/Form/Items/Общая/Picture.png"
HEADER = FORM + "/Ext/Form/Items/Код/HeaderPicture.png"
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
SHARED = f"""<Form xmlns="form" xmlns:xr="xr" version="2.20">
    <ChildItems>
        <Button name="Общая" id="1"><CommandName>Form.Command.Общая</CommandName>{PHOTO}</Button>
        <Button name="Копия" id="2"><CommandName>Form.Command.Общая</CommandName></Button>
        <Button name="Печать" id="3"><CommandName>Form.Command.Вывести</CommandName></Button>
        <InputField name="Код" id="4">{PHOTO.replace("Picture", "HeaderPicture")}</InputField>
    </ChildItems>
    <Commands>
        <Command name="Вывести" id="1">{PHOTO}</Command>
        <Command name="Общая" id="2">{PHOTO}</Command>
    </Commands>
</Form>"""


def pictures(doc, kind=None, key="Picture"):
    return {n["name"]: p for n in doc["nodes"] if not kind or n["kind"] == kind
            for p in n["props"] if p["kind"] == "picture" and p["key"] == key}


def inline(data):
    return "data:image/png;base64," + b64encode(data).decode()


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

    def test_formatted_title_pictures(self):
        path = "CommonPictures/Доставка.xml"
        uid = xml(self.root / path)[0].get("uuid")
        ext = self.root / "Расширение"
        write(ext, "Configuration.xml", descriptor("Configuration", "Расширение",
              "<CommonPicture>Доставка</CommonPicture>", test_mcp_modules.PURPOSE))
        write(ext, path, descriptor("CommonPicture", "Доставка"))
        local = xml(ext / path)[0].get("uuid").upper()
        self.put("Доставка", "png", png(255, 0, 0), ext)
        raw = f"""<Form version="2.20"><ChildItems><LabelDecoration name="Знак" id="1">
            <Title formatted="true">
                <item><lang>ru</lang><content>&lt;link 1&gt;Текст&lt;/&gt; &lt;img 0:{uid}/&gt;</content></item>
                <item><lang>en</lang><content>&lt;img 0:{local}/&gt; &lt;img 0/&gt;</content></item>
            </Title></LabelDecoration></ChildItems></Form>""".encode()
        write(ext, LAYOUT, raw.decode())
        base, extension = Dump(self.root), Dump(ext)
        expected = {"0:" + uid: inline(png(20, 134, 207))}
        self.assertEqual(base.form(LAYOUT, raw)["pictures"], expected)
        self.assertFalse(base.form(LAYOUT, raw.replace(b'"true"', b'"false"'))["pictures"])
        extension.base_dump = base
        expected["0:" + local] = inline(png(255, 0, 0))
        self.assertEqual(extension.form(LAYOUT)["pictures"], expected)
        # Reprojecting a draft must not substitute another picture with the same name.
        write(self.root, path, descriptor("CommonPicture", "Доставка"))
        del expected["0:" + uid]
        self.assertEqual(extension.form(LAYOUT, raw)["pictures"], expected)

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

    def test_button_background_preserves_picture(self):
        raw = SOURCE.replace("2.20", "2.21").encode()
        background = pictures(inspect_xml(raw), "Button", "BackPicture")
        self.assertIn("Копия", background)
        saved = patch_xml(raw, {background["Копия"]["id"]: COMMON})
        doc = inspect_xml(saved)
        self.assertEqual(pictures(doc, "Button")["Копия"]["value"], "StdPicture.Write")
        back = pictures(doc, "Button", "BackPicture")["Копия"]
        self.assertEqual(back["value"], COMMON)
        cleared = xml(patch_xml(saved, {back["id"]: ""}))
        self.assertIsNone(cleared.find(".//BackPicture"))
        self.assertEqual(cleared.findtext("ChildItems/Button[@name='Копия']/Picture/Ref"), "StdPicture.Write")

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

    def index(self):
        uid = xml(self.root / (FORM + ".xml"))[0].get("uuid")
        index = VersionIndex('<ConfigDumpInfo><ConfigVersions>'
            f'<Metadata name="Catalog.Товары.Form.Карточка" id="{uid}" configVersion="1"/>'
            '<Metadata name="Catalog.Товары.Form.Карточка.Form" id="layout" configVersion="1"/>'
            '</ConfigVersions></ConfigDumpInfo>')
        return index, uid

    def test_stale_file_and_partial_load(self):
        doc = self.api("document", path=LAYOUT)
        index, uid = self.index()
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
        self.assertFalse(self.local.parent.exists())
        plan = index.plan(self.root, current, {FORM + ".xml": "same", LAYOUT: final["revision"]})
        self.assertEqual(set(plan.files), {FORM + ".xml", LAYOUT})
        self.assertEqual(plan.existing, {uid, "layout"})
        self.assertFalse(plan.dependencies)

    def shared(self):
        write(self.root, LAYOUT, SHARED)
        self.local.parent.rename((self.root / BUTTON).parent)
        for path, color in ((COMMAND, (0, 0, 255)), (HEADER, (0, 255, 0))):
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(png(*color))
        return self.api("document", path=LAYOUT)

    def test_partial_update_with_header_and_command(self):
        doc = self.shared()
        index, _ = self.index()
        other = "CommonForms/Другая/Ext/Form/Items/Picture.png"
        write(self.root, other, "other")
        current = hashes(self.root)
        for changed in (LAYOUT, FORM + ".xml"):
            plan = index.plan(self.root, {**current, changed: "old"}, current)
            self.assertEqual(plan.dependencies, {COMMAND, BUTTON, HEADER})
            self.assertEqual(set(plan.files), {FORM + ".xml", LAYOUT})
        archive = self.workspace.runtime / "tmp" / "form.zip"
        zip_steps(self.root, "", "Товары", plan, current, True, archive, Mock())
        with ZipFile(archive) as packed:
            self.assertEqual(set(packed.namelist()), {FORM + ".xml", LAYOUT, COMMAND, BUTTON, HEADER})
            self.assertEqual(packed.read(HEADER), png(0, 255, 0))
        self.assertEqual(picture_paths(SHARED.encode(), LAYOUT), {COMMAND, BUTTON, HEADER})
        self.assertEqual(set(doc["pictureStamps"]), {COMMAND, BUTTON, HEADER})

    def rename(self, doc, name, new, **edits):
        spec = dict(name=name, newName=new)
        body = dict(path=LAYOUT, revision=doc["revision"], pictureStamps=doc["pictureStamps"], changes={},
                    structure=dict(formSteps=[dict(renameItem=spec, **edits)]))
        preview = self.api("preview", body)
        spec.update(moduleRevision=preview["renameReview"]["revision"], selected=[])
        return body, preview

    def test_replace_before_rename(self):
        doc = self.api("document", path=LAYOUT)
        change = {pictures(doc)["Знак"]["id"]: PRINT}
        body, preview = self.rename(doc, "Знак", "Логотип", changes=change)
        self.assertEqual(preview["layout"]["children"][2]["picture"], PRINT)
        saved = self.api("save", body)
        self.assertEqual(saved["layout"]["children"][2]["picture"], PRINT)
        self.assertFalse(self.local.parent.exists())
        self.assertFalse(self.local.parent.with_name("Логотип").exists())
        archived, = self.workspace.runtime.glob("projects/**/Removed/*/" + LOCAL)
        self.assertEqual(archived.read_bytes(), png(220, 64, 32))

    def test_rename_before_replace(self):
        doc = self.api("document", path=LAYOUT)
        body, preview = self.rename(doc, "Знак", "Логотип")
        self.assertEqual(preview["layout"]["pictures"]["Items.Логотип"], inline(self.local.read_bytes()))
        body["changes"] = {pictures(preview)["Логотип"]["id"]: COMMON}
        self.local.write_bytes(png(0, 0, 255))
        self.api("save", body, 409)
        self.assertEqual(self.local.read_bytes(), png(0, 0, 255))
        body["pictureStamps"] = self.api("document", path=LAYOUT)["pictureStamps"]
        saved = self.api("save", body)
        self.assertEqual(saved["layout"]["children"][2]["picture"], COMMON)
        self.assertFalse(self.local.parent.with_name("Логотип").exists())
        archived, = self.workspace.runtime.glob("projects/**/Removed/*/" + LOCAL)
        self.assertEqual(archived.read_bytes(), png(0, 0, 255))

    def reuse_name(self, separate):
        doc = self.shared()
        previous = hashes(self.root)
        gone = [n["id"] for n in doc["nodes"] if n["kind"] == "Button" and n["name"] == "Общая"]
        (self.root / BUTTON).with_name("Thumbs.db").write_bytes(b"extra")
        if separate:
            doc = self.api("save", dict(path=LAYOUT, revision=doc["revision"], pictureStamps=doc["pictureStamps"],
                                        changes={}, removeFormItems=gone))
        body, _ = self.rename(doc, "Код", "Общая", removed=[] if separate else gone)
        saved = self.api("save", body)
        new = HEADER.replace("/Код/", "/Общая/")
        self.assertEqual(set(saved["pictureStamps"]), {COMMAND, new})
        self.assertEqual((self.root / new).read_bytes(), png(0, 255, 0))
        self.assertFalse((self.root / BUTTON).exists())
        archived, = self.workspace.runtime.glob("projects/**/Removed/*/" + BUTTON)
        self.assertEqual(archived.read_bytes(), png(220, 64, 32))
        other, = self.workspace.runtime.glob("projects/**/Removed/**/Общая/Thumbs.db")
        self.assertEqual(other.read_bytes(), b"extra")
        index, _ = self.index()
        plan = index.plan(self.root, previous, hashes(self.root))
        self.assertEqual(plan.dependencies, {COMMAND, new})

    def test_reuse_name_in_one_save(self):
        self.reuse_name(False)

    def test_reuse_name_after_save(self):
        self.reuse_name(True)

    def test_command_and_button_with_same_name(self):
        layout = self.shared()["layout"]
        own, inherited, other = layout["children"][:3]
        self.assertEqual(layout["pictures"][own["picture"]], inline(png(220, 64, 32)))
        for button in (inherited, other):
            self.assertEqual(layout["pictures"][button["picture"]], inline(png(0, 0, 255)))

    def test_last_command_releases_shared_file(self):
        doc = self.shared()
        self.assertEqual(pictures(doc, "Command")["Общая"]["value"], "Items/Picture.png")

        def change(current, name, value):
            return self.api("save", dict(path=LAYOUT, revision=current["revision"], pictureStamps=current["pictureStamps"],
                            changes={pictures(current, "Command")[name]["id"]: value}))

        saved = change(doc, "Общая", PRINT)
        self.assertEqual((self.root / COMMAND).read_bytes(), png(0, 0, 255))
        self.assertEqual(saved["layout"]["children"][1]["picture"], PRINT)
        inherited = saved["layout"]["children"][2]["picture"]
        self.assertEqual(saved["layout"]["pictures"][inherited], inline(png(0, 0, 255)))
        final = change(saved, "Вывести", "")
        self.assertFalse((self.root / COMMAND).exists())
        archived, = self.workspace.runtime.glob("projects/**/Removed/*/" + COMMAND)
        self.assertEqual(archived.read_bytes(), png(0, 0, 255))
        self.assertEqual((self.root / BUTTON).read_bytes(), png(220, 64, 32))
        index, _ = self.index()
        current = dict.fromkeys([FORM + ".xml", BUTTON, HEADER], "same")
        plan = index.plan(self.root, {**current, LAYOUT: saved["revision"], COMMAND: "old"},
                          {**current, LAYOUT: final["revision"]})
        self.assertEqual(plan.dependencies, {BUTTON, HEADER})

    def test_external_form_picture(self):
        folder = self.root.parent / "Обработки"
        write(folder, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен", "<Form>Карточка</Form>"))
        write(folder, "Обмен/Forms/Карточка.xml", descriptor("Form", "Карточка"))
        rel = "Обмен/Forms/Карточка/Ext/Form.xml"
        write(folder, rel, SOURCE)
        photo = folder / "Обмен/Forms/Карточка/Ext/Form/Items/Знак/Picture.png"
        photo.parent.mkdir(parents=True)
        photo.write_bytes(self.local.read_bytes())
        project = self.api("workspace", dict(op="project", kind="external", owner="main", path=str(folder / "Обмен.xml"),
                           revision=self.workspace.state["revision"]))["projects"][-1]
        path = project["prefix"] + rel
        doc = self.api("document", path=path)
        self.assertEqual(doc["layout"]["pictures"]["Items.Знак"], inline(photo.read_bytes()))
        self.api("save", dict(path=path, revision=doc["revision"], pictureStamps=doc["pictureStamps"],
                              changes={pictures(doc)["Знак"]["id"]: PRINT}))
        self.assertFalse(photo.exists())
        self.assertFalse((folder / ".metadata").exists())

    def editor(self, prefix=""):
        page = self.open(prefix + FORM + ".xml")
        page.wait_for_function("active?.mode === 'form' && active.ready")
        if not page.locator("#palette").is_visible():
            page.dispatch_event("#panelToggle", "click")
        return page

    def test_catalog_bar_keeps_picture_representation(self):
        self.check_object_bar("CatalogObject")

    def test_document_bar_keeps_picture_representation(self):
        self.check_object_bar("DocumentObject")

    def check_object_bar(self, kind):
        write(self.root, LAYOUT, f"""<Form xmlns:xr="xr" xmlns:v8="v8" xmlns:cfg="cfg" version="2.21">
            <AutoCommandBar name="Панель" id="-1"><Autofill>false</Autofill><ChildItems>
                <Button name="Фиксация" id="1"><Type>CommandBarButton</Type>
                    <Representation>Picture</Representation><CommandName>Form.StandardCommand.Write</CommandName>
                    <Picture><xr:Ref>StdPicture.SaveFile</xr:Ref></Picture></Button>
                <Button name="Завершение" id="2"><Type>CommandBarButton</Type>
                    <Representation>Text</Representation><CommandName>Form.StandardCommand.WriteAndClose</CommandName>
                    <Picture><xr:Ref>StdPicture.WriteAndClose</xr:Ref></Picture></Button>
            </ChildItems></AutoCommandBar>
            <Attributes><Attribute name="Основа" id="1">
                <Type><v8:Type>cfg:{kind}.Товары</v8:Type></Type><MainAttribute>true</MainAttribute>
            </Attribute></Attributes>
        </Form>""")
        page = self.editor()
        preview = page.frame_locator("#preview iframe")
        for look in ("taxi", "light", "dark"):
            page.select_option("#formLook", look)
            page.wait_for_function("formCoreBridge.reusable(active)")
            button = preview.locator('[data-name="Фиксация"] button')
            expect(button.locator('img[data-std-picture="StdPicture.SaveFile"]')).to_be_visible()
            expect(button).to_have_text("")
            expect(preview.locator('[data-name="Завершение"] button img')).to_have_count(0)
        page.close()

    def test_standard_pictures_on_open(self):
        write(self.root, LAYOUT, """<Form xmlns:xr="xr" version="2.20">
            <AutoCommandBar name="Панель" id="-1"><Autofill>false</Autofill><ChildItems>
                <Button name="Сохранить" id="4"><Type>CommandBarButton</Type><Representation>Picture</Representation>
                    <CommandName>Form.StandardCommand.Write</CommandName>
                    <Picture><xr:Ref>StdPicture.SaveFile</xr:Ref></Picture></Button>
            </ChildItems></AutoCommandBar>
            <ChildItems>
                <Button name="Запись" id="1"><CommandName>Form.StandardCommand.Write</CommandName>
                    <Representation>Picture</Representation></Button>
                <Button name="Удаление" id="2"><CommandName>Form.Command.Действие</CommandName>
                    <Representation>Picture</Representation></Button>
                <PictureDecoration name="Выполнение" id="5"><Picture><xr:Ref>StdPicture.ExecuteTask</xr:Ref></Picture></PictureDecoration>
                <PictureDecoration name="Знак" id="3"><Picture><xr:Ref>StdPicture.Information</xr:Ref></Picture></PictureDecoration>
            </ChildItems>
            <Commands><Command name="Действие" id="1"><Picture><xr:Ref>StdPicture.DeleteListItem</xr:Ref></Picture></Command></Commands>
        </Form>""")
        page = self.editor()
        preview = page.frame_locator("#preview iframe")
        for look in ("taxi", "light", "dark"):
            page.select_option("#formLook", look)
            for element, name in [("Знак", "Information"), ("Запись", "Write"), ("Выполнение", "ExecuteTask"),
                                  ("Сохранить", "SaveFile"), ("Удаление", "DeleteListItem")]:
                img = preview.locator(f'[data-name="{element}"] img[data-std-picture="StdPicture.{name}"]')
                expect(img).to_be_visible()
                self.assertTrue(img.evaluate("async el => { await el.decode(); return el.naturalWidth > 0 }"))
        self.assertFalse(page.evaluate("active.dirty"))
        self.assertTrue(page.evaluate("""async () => {
            const catalog = standardPictures;
            const images = await Promise.all(catalog.names.map(async name => {
                const img = new Image();
                img.src = catalog.url("StdPicture." + name);
                await img.decode();
                return img.naturalWidth > 0 && catalog.resolve("БиблиотекаКартинок." + catalog.russian(name)) === name;
            }));
            return images.length === 301 && images.every(Boolean) && !catalog.url("CommonPicture.Write");
        }"""))

    def test_draft_inheritance_and_selection(self):
        page = self.editor()
        parts = page.locator("#outline .part")
        field = page.locator("#palette .pictureRef input")
        clear = page.locator("#palette").get_by_label("Очистить картинку")
        dialog = page.locator(".picturePicker")
        preview = page.frame_locator("#preview iframe")
        first = preview.locator('[data-name="Печать"]')
        second = preview.locator('[data-name="Копия"]')
        photo = preview.locator('[data-name="Знак"]')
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
        expect(second.locator('img[data-std-picture="StdPicture.Write"]')).to_be_visible()
        parts.get_by_text("Копия", exact=True).click()
        clear.click()
        expect(second.locator("img")).to_be_visible()
        page.click("#undoDraft")
        parts.get_by_text("Печать", exact=True).click(modifiers=["ControlOrMeta"])
        expect(field).to_have_attribute("placeholder", "Разные значения")
        clear.click()
        expect(second.locator("img")).to_be_visible()
        field.click()
        expect(dialog.locator('button[title^="StdPicture."]')).to_have_count(301)
        for name in ("CreateListItem", "Change", "InputFieldOpen", "GotoExternalURL", "AddListItem", "SortedAsc"):
            expect(dialog.locator(f'button[title="StdPicture.{name}"]')).to_have_count(1)
        expect(dialog.locator('button[title^="StdPicture."] svg')).to_have_count(301)
        search = dialog.get_by_role("searchbox")
        search.fill("сохранить")
        expect(dialog.locator('button[title="StdPicture.SaveFile"] svg')).to_be_visible()
        search.fill("sa")
        expect(dialog.locator(".pictureOptions button:visible").first).to_have_attribute("title", "StdPicture.SaveFile")
        expect(dialog.locator('button[title="StdPicture.SaveReportSettings"]')).to_be_visible()
        search.fill("print")
        dialog.locator(f'button[title="{PRINT}"]').click()
        expect(first.locator('img[data-std-picture="StdPicture.Print"]')).to_be_visible()
        expect(second.locator('img[data-std-picture="StdPicture.Print"]')).to_be_visible()
        page.click("#undoDraft")
        expect(second.locator("img")).to_be_visible()
        page.click("#undoDraft")
        expect(second.locator('img[data-std-picture="StdPicture.Write"]')).to_be_visible()
        parts.get_by_text("Знак", exact=True).click()
        expect(photo.locator("img")).to_be_visible()
        field.click()
        dialog.locator(f'button[title="{PRINT}"]').click()
        expect(photo.locator('img[data-std-picture="StdPicture.Print"]')).to_be_visible()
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

    def test_picture_chosen_before_its_thumbnail(self):
        page = self.editor()
        page.locator("#outline .part").get_by_text("Знак", exact=True).click()
        photo = page.frame_locator("#preview iframe").locator('[data-name="Знак"]')
        expect(photo.locator("img")).to_be_visible()
        before = photo.locator("img").get_attribute("src")
        held = []
        page.route("**/api/thumbnail?*", held.append, times=1)
        with page.expect_request("**/api/thumbnail?*"):
            page.locator("#palette .pictureRef input").click()
        page.locator(f'.picturePicker button[title="{COMMON}"]').click()
        expect(page.locator(".picturePicker")).to_have_count(0)
        self.assertEqual(len(held), 1)
        held[0].continue_()
        expect(page.locator("#palette .pictureRef input")).to_have_value(COMMON)
        expect(photo.locator("img")).not_to_have_attribute("src", before)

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


class McpPictures(test_mcp_modules.McpArea):
    def setUp(self):
        super().setUp()
        main = self.folder / "Учёт"
        write(main, "Configuration.xml", descriptor("Configuration", "Учёт", "<CommonPicture>Доставка</CommonPicture>"))
        write(main, "CommonPictures/Доставка.xml", descriptor("CommonPicture", "Доставка"))
        self.attach("configuration", main)
        self.ext = self.folder / "Дополнение"
        write(self.ext, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<Catalog>Товары</Catalog><CommonPicture>Склад</CommonPicture>", test_mcp_modules.PURPOSE))
        write(self.ext, "CommonPictures/Склад.xml", descriptor("CommonPicture", "Склад"))
        write(self.ext, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", "<Form>Карточка</Form>"))
        write(self.ext, FORM + ".xml", descriptor("Form", "Карточка"))
        write(self.ext, LAYOUT, SOURCE)
        self.photo = self.ext / LOCAL
        self.photo.parent.mkdir(parents=True)
        self.photo.write_bytes(png(255, 0, 0))
        self.attach("extension", self.ext, owner="main")
        form = "Catalog.Товары.Form.Карточка"
        state = self.ask("get_form_layout_snapshot", formPath=form)
        self.args = dict(formPath=form, revision=state["revision"], refs=[state["children"][2]["ref"]])

    def test_replace_local_picture(self):
        result = self.ask("form_element_properties", **self.args, changes=[dict(name="Picture", value=PRINT)])
        self.assertEqual(result.get("updated"), 1, result)
        self.assertEqual(xml(self.ext / LAYOUT).findtext("ChildItems/PictureDecoration/Picture/Ref"), PRINT)
        self.assertFalse(self.photo.exists())

    def test_extension_requires_own_or_borrowed_picture(self):
        result = self.ask("form_element_properties", **self.args, changes=[dict(name="Picture", value=COMMON)])
        self.assertIn(COMMON, result.get("error", ""))
        self.assertTrue(self.photo.exists())
        result = self.ask("form_element_properties", **self.args, changes=[dict(name="Picture", value="CommonPicture.Склад")])
        self.assertEqual(result.get("updated"), 1, result)

    def test_remove_element_with_picture(self):
        result = self.ask("remove_form_elements", **self.args)
        self.assertEqual(result.get("removed"), 1, result)
        self.assertFalse(self.photo.exists())
        archived, = self.ws.runtime.glob("projects/**/Removed/*/" + LOCAL)
        self.assertEqual(archived.read_bytes(), png(255, 0, 0))
