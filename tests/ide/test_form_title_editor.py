"""Formatted decoration titles in the palette, helper and form preview, issue #388."""

from base64 import b64decode
from html import escape
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch
from metadata import xml


def fixture(root):
    picture, label = name(), name()
    path = f"CommonPictures/{picture}"
    write(root, path + ".xml", descriptor("CommonPicture", picture))
    uid = xml(root / (path + ".xml"))[0].get("uuid")
    folder = root / path / "Ext/Picture"
    folder.mkdir(parents=True)
    with ZipFile(folder / "Picture.zip", "w") as archive:
        archive.writestr("100.png", b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="))
    texts = {lang: f"<link 1>{text}</><link 1> (0)</> <img 0:{uid}/>"
             for lang, text in [("ru", "Список"), ("en", "List")]}
    items = "".join(f"<v8:item><v8:lang>{lang}</v8:lang><v8:content>{escape(value)}</v8:content></v8:item>"
                    for lang, value in texts.items())
    data = project(root, f'<LabelDecoration name="{label}" id="25"><Title formatted="true">{items}</Title>'
                   '</LabelDecoration>', f"<CommonPicture>{picture}</CommonPicture>")
    return data["path"], label, texts, picture


class FormTitleEditor(unittest.TestCase):
    def test_translations(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            path, label, texts, picture = fixture(root)
            with reader(root) as url, sync_playwright() as pw:
                browser = launch(pw)
                page = browser.new_page(viewport={"width": 1600, "height": 990})
                page.set_default_timeout(4500)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url)
                self.exercise(page, root, path, label, texts, picture)
                self.assertEqual(errors, [])
                browser.close()

    def test_picture_chosen_before_its_thumbnail(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            path, label, texts, picture = fixture(root)
            with reader(root) as url, sync_playwright() as pw:
                browser = launch(pw)
                page = browser.new_page(viewport={"width": 1600, "height": 990})
                page.goto(url)
                page.wait_for_selector("#tree .row")
                page.evaluate("path => window.openReference(path)", path + ".xml")
                page.locator("#outline .part").get_by_text(label, exact=True).click()
                if not page.locator("#palette").is_visible():
                    page.dispatch_event("#panelToggle", "click")
                caption = page.frame_locator("#preview iframe").locator(".fp-label-decoration")
                expect(caption.locator("img")).to_have_js_property("naturalWidth", 1)
                page.locator('#palette [data-key="Title"] .chooseTitle').click()
                editor = page.locator("#wsDialog .formTitleEditor [data-lang=ru]")
                text = editor.locator("[contenteditable=true]")
                text.fill("Icon")
                text.press("End")
                held = []
                page.route("**/api/thumbnail?*", held.append, times=1)
                with page.expect_request("**/api/thumbnail?*"):
                    editor.locator("button[data-tag=img]").click()
                page.locator(f'.picturePicker button[title="CommonPicture.{picture}"]').click()
                expect(page.locator(".picturePicker")).to_have_count(0)
                self.assertEqual(len(held), 1)
                held[0].continue_()
                expect(text.locator("img")).to_have_js_property("naturalWidth", 1)
                page.click("#wsApply")
                expect(caption).to_have_text("Icon")
                expect(caption.locator("img")).to_have_js_property("naturalWidth", 1)
                browser.close()

    def exercise(self, page, root, path, label, texts, picture):
        source = root / path / "Ext/Form.xml"
        original = source.read_bytes()

        def select():
            page.wait_for_selector("#tree .row")
            page.evaluate("path => window.openReference(path)", path + ".xml")
            page.locator("#outline .part").get_by_text(label, exact=True).click()
            if not page.locator("#palette").is_visible():
                page.dispatch_event("#panelToggle", "click")

        select()
        row = page.locator('#palette [data-key="Title"]')
        edit = row.locator(".chooseTitle")
        caption = page.frame_locator("#preview iframe").locator(".fp-label-decoration")
        helper = page.locator("#wsDialog .formTitleEditor")
        en = helper.locator('[data-lang=en] [contenteditable=true]')
        ru = helper.locator('[data-lang=ru] [contenteditable=true]')
        expect(caption).to_have_text("Список (0)")
        expect(row).to_have_count(1)
        expect(row.locator(".formattedTitle")).to_have_text("Список (0)")
        expect(row.locator(".formattedIndicator")).to_be_visible()
        # Broken refs stay editable and cannot turn into remote HTML or navigation.
        self.assertTrue(page.evaluate("""() => {
            const box = document.createElement('div');
            renderFormattedTitle(box, '<link javascript:alert(1)>X</><img 0/><img https://invalid.test/a/>',
                                 () => '', {});
            return box.textContent === 'X' && box.querySelectorAll('img.missing').length === 2 &&
              box.querySelector('img').dataset.value === '0' && !box.querySelector('[src],[href]');
        }"""))
        edit.click()
        expect(helper.locator("input[value=formatted]")).to_be_checked()
        for block in (row, caption, ru, en):
            if block is caption:
                # The renderer combines adjacent links with the same destination.
                expect(block.locator(".fp-rich-link")).to_have_text("Список (0)")
            else:
                expect(block.locator(".form-link")).to_have_count(2)
            image = block.locator("img")
            expect(image).to_be_visible()
            expect(image).to_have_js_property("naturalWidth", 1)
        helper.locator("input[value=plain]").check()
        helper.locator("input[value=formatted]").check()
        page.click("#wsApply")
        self.assertFalse(page.evaluate("active.dirty"))
        edit.click()
        en.fill("Cancelled")
        page.click("#wsCancel")
        self.assertFalse(page.evaluate("active.dirty"))
        edit.click()
        expect(en).to_have_text("List (0)")
        en.fill("Another")
        en.press("ControlOrMeta+a")
        helper.locator("[data-lang=en] button[data-tag=b]").click()
        page.click("#wsApply")
        page.evaluate("historyStep(false)")
        self.assertFalse(page.evaluate("active.dirty"))
        page.evaluate("historyStep(true)")
        self.assertEqual(original, source.read_bytes())
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        title = xml(source).find("ChildItems/LabelDecoration/Title")
        self.assertEqual(title.get("formatted"), "true")
        saved = {item.findtext("lang"): item.findtext("content") for item in title}
        self.assertEqual(saved["ru"], texts["ru"])
        self.assertEqual(saved["en"], "<b>Another</>")
        page.reload()
        select()
        edit.click()
        expect(en).to_have_text("Another")
        helper.locator("input[value=plain]").check()
        helper.locator("[data-lang=ru] textarea").fill("<b>Plain</>")
        page.click("#wsApply")
        expect(row.locator(".formattedIndicator")).to_have_count(0)
        expect(caption).to_have_text("<b>Plain</>")
        page.evaluate("historyStep(false)")
        expect(caption.locator("img")).to_have_js_property("naturalWidth", 1)
        self.assertFalse(page.evaluate("active.dirty"))
        edit.click()
        ru.fill("Icon")
        ru.press("End")
        ru.press("Enter")
        helper.locator("[data-lang=ru] button[data-tag=img]").click()
        page.locator(f'.picturePicker button[title="CommonPicture.{picture}"]').click()
        expect(ru.locator("img")).to_have_js_property("naturalWidth", 1)
        page.click("#wsApply")
        expect(caption.locator("img")).to_have_js_property("naturalWidth", 1)
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        content = xml(source).findtext("ChildItems/LabelDecoration/Title/item/content")
        self.assertEqual(content, "Icon\n<img " + texts["ru"].split("<img ")[1])
        edit.click()
        helper.locator("input[value=plain]").check()
        helper.locator("[data-lang=ru] textarea").fill("Plain <link 2>text</>")
        page.click("#wsApply")
        page.keyboard.press("ControlOrMeta+s")
        page.wait_for_function("!active.dirty && !active.saving")
        page.reload()
        select()
        expect(row.locator("textarea")).to_have_value("Plain <link 2>text</>")
        expect(caption).to_have_text("Plain <link 2>text</>")
        edit.click()
        expect(helper.locator("input[value=plain]")).to_be_checked()
        helper.locator("input[value=formatted]").check()
        expect(ru.locator(".form-link")).to_have_text("text")
        page.click("#wsApply")
        expect(caption).to_have_text("Plain text")
        self.assertTrue(page.evaluate("active.dirty"))
