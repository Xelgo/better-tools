"""Opening and editing managed forms in the IDE, #390."""

from base64 import b64decode, b64encode
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import descriptor, expect, project, reader, sync_playwright, write
from clean_dump import launch
from metadata import xml
from test_copy_attributes import edit, install_menu
from test_thumbnails import png


class FormPreview(unittest.TestCase):
    def open_form(self, controls, save=None, pictures=None, *, git=False, module=None):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve() / "Проект"
        extra = ""
        for name, image in (pictures or {}).items():
            extra += f"<CommonPicture>{name}</CommonPicture>"
            write(self.root, f"CommonPictures/{name}.xml", descriptor("CommonPicture", name))
            folder = self.root / f"CommonPictures/{name}/Ext/Picture"
            folder.mkdir(parents=True)
            (folder / "Picture.png").write_bytes(image)
        data = project(self.root, controls, extra)
        self.source = self.root / data["path"] / "Ext/Form.xml"
        if "{main}" in controls:
            # Поле имени в палитре доступно у элемента, связанного со строковым реквизитом.
            form = self.source.read_text("utf-8-sig").replace(controls, controls.format(**data))
            self.source.write_text(form, "utf-8-sig")
        if module:
            write(self.root, data["path"] + "/Ext/Form/Module.bsl", module)
        if git:
            subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        url = self.enterContext(reader(self.root))
        browser = launch(self.enterContext(sync_playwright()))
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1600, "height": 960})
        page.set_default_timeout(10000)
        if save:
            def settings(route):
                response = route.fetch()
                route.fulfill(response=response, json={**response.json(), "bindings": {"save": save}})
            page.route("**/api/ide-settings*", settings)
        page.goto(url)
        page.wait_for_selector("#tree .row")
        self.responses = []
        page.context.on("response", lambda r: self.responses.append((r.url.split("/")[-1], r.status)))
        page.evaluate("path => window.openReference(path)", data["path"] + ".xml")
        return page

    def test_inactive_pages_are_measured_and_reused(self):
        page = self.open_form("""
          <Pages name="Разделы" id="101"><ChildItems>
            <Page name="Первая" id="102"><ChildItems>
              <InputField name="Номер" id="103"><DataPath>{main}.Number</DataPath></InputField>
            </ChildItems></Page>
            <Page name="Вторая" id="104"><ChildItems>
              <UsualGroup name="Группа" id="105"><ChildItems>
                <InputField name="Дата" id="106"><DataPath>{main}.Date</DataPath></InputField>
              </ChildItems></UsualGroup>
            </ChildItems></Page>
          </ChildItems></Pages>""")
        view = page.frame_locator("#preview iframe")
        first = view.locator('[data-name="Номер"][data-control]')
        second = view.locator('[data-name="Дата"][data-control]')
        expect(first).to_be_visible()
        expect(second).to_have_count(1)
        expect(second).to_be_hidden()
        second.evaluate("el => window.initialDateField = el")
        view.locator('[data-page-source-name="Вторая"]').first.click()
        expect(second).to_be_visible()
        second.first.click()
        page.wait_for_function("active.byId.get(active.ref).name === 'Дата'")
        view.locator('[data-page-source-name="Первая"]').first.click()
        expect(first).to_be_visible()
        view.locator('[data-page-source-name="Вторая"]').first.click()
        expect(second).to_have_count(1)
        expect(second).to_be_visible()
        self.assertTrue(second.evaluate("el => el === window.initialDateField"))

    def test_button_picture_size(self):
        dot = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        pictures = {"Точка": dot, "Значок": png(220, 64, 32)}
        buttons = "".join(
            f'<Button name="{name}" id="{i}"><Type>UsualButton</Type><Representation>PictureAndText</Representation>'
            f'<Picture><xr:Ref>CommonPicture.{name}</xr:Ref></Picture>'
            f'<Title><v8:item><v8:lang>ru</v8:lang><v8:content>{name}</v8:content></v8:item></Title></Button>'
            for i, name in enumerate(pictures, 1))
        page = self.open_form(buttons, pictures=pictures)
        preview = page.frame_locator("#preview iframe")
        for name, size, fit in (("Значок", 16, "contain"), ("Точка", 1, "none")):
            image = preview.locator(f'[data-name="{name}"] img.fp-btn-icon')
            expect(image).to_be_visible()
            expect(image).to_have_js_property("naturalWidth", size)
            expect(image).to_have_js_property("naturalHeight", size)
            expect(image).to_have_css("object-fit", fit)

    def test_whole_field_selection(self):
        page = self.open_form(
            '<UsualGroup name="Строка" id="10"><Group>Horizontal</Group><ChildItems>'
            '<InputField name="Заголовок" id="1"><DataPath>{main}.{attr}</DataPath>'
            '<TitleLocation>Left</TitleLocation><ChoiceButton>true</ChoiceButton></InputField>'
            '<Button name="Рядом" id="2"><Type>UsualButton</Type></Button>'
            '</ChildItems></UsualGroup>')
        preview = page.frame_locator("#preview iframe")
        field = preview.locator('[data-name="Заголовок"]')
        neighbour = preview.locator('[data-name="Рядом"]')
        selected = preview.locator(".controlSelected")
        tree = page.locator("#outline .part").get_by_text("Заголовок", exact=True)
        # The outer element can have the right CSS outline while the input paints over it.
        border = """async png => {
            const img = new Image();
            img.src = "data:image/png;base64," + png;
            await img.decode();
            const {width: w, height: h} = img;
            const canvas = document.createElement("canvas");
            canvas.width = w;
            canvas.height = h;
            const ctx = canvas.getContext("2d");
            ctx.drawImage(img, 0, 0);
            const {data} = ctx.getImageData(0, 0, w, h);
            const blue = (x, y) => {
                const i = 4 * (y * w + x);
                return data[i] === 40 && data[i+1] === 121 && data[i+2] === 201;
            };
            for (let x = 1; x < w-1; x++) if (!blue(x, 1) || !blue(x, h-2)) return {x};
            for (let y = 1; y < h-1; y++) if (!blue(1, y) || !blue(w-2, y)) return {y};
            return null;
        }"""
        for look in ("taxi", "light", "dark"):
            page.select_option("#formLook", look)
            page.wait_for_function("look => document.querySelector('#preview iframe').drawn?.look === look", arg=look)
            for target in (tree, field.locator(".fp-field-label"), field.locator(".fp-input"),
                           field.locator(".fp-choice-button")):
                with self.subTest(look=look, target=str(target)):
                    neighbour.click()
                    expect(selected).to_have_attribute("data-name", "Рядом")
                    target.click()
                    expect(selected).to_have_attribute("data-name", "Заголовок")
                    png = b64encode(field.screenshot(scale="css")).decode()
                    self.assertIsNone(page.evaluate(border, png))
        self.assertFalse(page.evaluate("active.dirty"))

    def test_worker_dependencies(self):
        page = self.open_form('<InputField name="Код" id="1"><DataPath>Код</DataPath></InputField>')
        field = page.frame_locator("#preview iframe").locator('.fp-item[data-name="Код"]').first
        field.click()
        expect(field).to_have_attribute("data-tag", "InputField")
        self.assertTrue(page.evaluate("formCoreBridge.traces().some(t => t.workerMs >= 0)"))
        optional = {"bsl-system-enums.js", "bsl-form-item-names.js", "query-builder-core.js"}
        self.assertEqual([(name, status) for name, status in self.responses if name in optional and status >= 400], [])

    def properties(self, save=None, *, detached=True, **options):
        page = self.open_form('<InputField name="Поле" id="1"><DataPath>{main}.{attr}</DataPath></InputField>', save, **options)
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.keyboard.press("F4")
        if not detached:
            return page, page
        with page.expect_popup() as popup:
            page.click("#inspector .panelDetach")
        return page, popup.value

    def inspector(self, save=None, **options):
        page, panel = self.properties(save, **options)
        field = panel.locator('#palette [data-key="Title"] :is(input,textarea)').first
        field.fill("Новый заголовок")
        self.assertTrue(page.evaluate("active.dirty"))
        return page, panel, field

    def save_from_panel(self, page, keys, shortcut):
        with page.expect_response("**/api/save") as saved:
            keys.press(shortcut)
        self.assertTrue(saved.value.ok, saved.value.status)
        # Окно IDE за панелью может не получать кадры requestAnimationFrame.
        page.evaluate("active.saving")
        self.assertTrue(page.evaluate("!active.dirty && !active.saving"))
        self.assertEqual(xml(self.source).findtext("ChildItems/InputField/Title/item/content"), "Новый заголовок")

    def test_return_to_explicit_defaults(self):
        page = self.open_form('<InputField name="Поле" id="1"><DataPath>{main}.{attr}</DataPath>'
                              '<Visible>true</Visible><MinWidth>0</MinWidth><!--keep--></InputField>')
        before = self.source.read_bytes()
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.keyboard.press("F4")
        visible = page.locator('#palette [data-key="Visible"] input')
        visible.uncheck()
        self.assertTrue(page.evaluate("active.dirty"))
        visible.check()
        self.assertFalse(page.evaluate("active.dirty"))
        width = page.locator('#palette [data-key="MinWidth"] input')
        width.fill("10")
        # On a Mac, Home does not move the caret in a field.
        width.press("ArrowLeft")
        width.press("ArrowLeft")
        width.press("Delete")
        self.assertFalse(page.evaluate("active.dirty"))
        page.evaluate("saveActive()")
        self.assertEqual(self.source.read_bytes(), before)
        reset = page.locator('#palette [data-key="Visible"] .resetProperty')
        reset.click()
        self.assertTrue(page.evaluate("active.dirty"))
        page.evaluate("historyStep(false)")
        self.assertFalse(page.evaluate("active.dirty"))
        page.evaluate("historyStep(true)")
        page.evaluate("saveActive()")
        self.assertEqual(self.source.read_bytes(), before.replace(b"<Visible>true</Visible>", b""))

    def test_save_from_focused_property(self):
        page, panel, field = self.inspector()
        self.save_from_panel(page, field, "ControlOrMeta+s")
        self.assertFalse(panel.is_closed())

    def test_save_name_alone_in_main_window(self):
        page, _ = self.properties(detached=False)
        field = page.locator('#palette input[id^="fieldName-"]')
        field.fill("Номер")
        field.evaluate("el => el.setSelectionRange(2, 2)")
        self.assertFalse(page.evaluate("active.dirty"))
        with page.expect_response("**/api/save") as saved:
            field.press("ControlOrMeta+s")
        self.assertTrue(saved.value.ok)
        page.evaluate("active.saving")
        self.assertEqual(xml(self.source).find("ChildItems/InputField").get("name"), "Номер")
        expect(field).to_be_focused()
        self.assertEqual(field.evaluate("el => [el.selectionStart, el.selectionEnd]"), [2, 2])

    def test_save_name_and_title_in_panel(self):
        page, panel, _ = self.inspector()
        name = panel.locator('#palette input[id^="fieldName-"]')
        name.fill("Номер")
        self.save_from_panel(page, name, "ControlOrMeta+s")
        self.assertEqual(xml(self.source).find("ChildItems/InputField").get("name"), "Номер")
        expect(name).to_be_focused()

    def test_rejected_name_stops_save(self):
        page, panel, _ = self.inspector()
        original = self.source.read_bytes()
        name = panel.locator('#palette input[id^="fieldName-"]')
        name.fill("1 поле")
        name.press("ControlOrMeta+s")
        expect(page.locator("#status.error")).to_contain_text("Имя должно начинаться")
        expect(name).to_have_value("1 поле")
        self.assertIn("Имя должно начинаться", name.evaluate("el => el.validationMessage"))
        self.assertTrue(page.evaluate("active.dirty && !active.saving"))
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse(any(url == "save" for url, _ in self.responses))
        name.fill("Исправлено")
        self.save_from_panel(page, name, "ControlOrMeta+s")
        self.assertEqual(xml(self.source).find("ChildItems/InputField").get("name"), "Исправлено")

    def test_save_waits_for_module_review(self):
        module = "Процедура Тест()\n    Элементы.Поле.Видимость = Истина;\nКонецПроцедуры\n"
        page, panel, _ = self.inspector(module=module)
        name = panel.locator('#palette input[id^="fieldName-"]')
        for cancel in (True, False):
            name.fill("Номер")
            name.press("ControlOrMeta+s")
            expect(page.locator("#formItemUses")).to_be_visible()
            self.assertFalse(any(url == "save" for url, _ in self.responses))
            if cancel:
                page.click("#wsCancel")
                expect(page.locator("#wsDialog")).to_be_hidden()
            else:
                self.save_from_panel(page, page.locator("#wsApply"), "Enter")
        self.assertEqual(xml(self.source).find("ChildItems/InputField").get("name"), "Номер")
        self.assertIn("Элементы.Номер.", (self.source.with_suffix("") / "Module.bsl").read_text("utf-8-sig"))

    def git_message(self):
        from test_toolbar import SNAPSHOT

        page, _, _ = self.inspector(detached=False, git=True)
        page.route("**/api/git", lambda route: route.fulfill(json=SNAPSHOT))
        page.click("#perspective button[value=git]")
        message = page.locator("#gitMessage")
        expect(message).to_be_enabled()
        page.click("#tabs .tab.dirty")
        self.assertTrue(page.evaluate('$("gitDiff").hidden && active.dirty'))
        message.focus()
        page.keyboard.insert_text("draft")
        expect(message).to_have_value("draft")
        return page, message

    def test_git_message_history_keys(self):
        page, message = self.git_message()
        message.press("ControlOrMeta+z")
        self.assertTrue(page.evaluate("active.dirty"))
        expect(message).to_have_value("")
        message.press("Meta+Shift+z" if sys.platform == "darwin" else "Control+y")
        expect(message).to_have_value("draft")
        self.assertTrue(page.evaluate("active.dirty"))

    def test_git_message_history_menu(self):
        page, message = self.git_message()
        install_menu(page)
        edit(page, "Undo")
        self.assertTrue(page.evaluate("active.dirty"))
        expect(message).to_have_value("")
        edit(page, "Redo")
        expect(message).to_have_value("draft")
        self.assertTrue(page.evaluate("active.dirty"))

    def test_menu_undo_without_frame_focus(self):
        page, _, _ = self.inspector(detached=False)
        install_menu(page)
        frame = page.locator("#preview iframe")
        frame.focus()
        expect(frame).to_be_focused()
        frame.evaluate('el => Object.defineProperty(el.contentDocument, "activeElement", {value: null})')
        edit(page, "Undo")
        self.assertFalse(page.evaluate("active.dirty"))

    def test_detached_git_message_history(self):
        from test_toolbar import SNAPSHOT

        page, _, _ = self.inspector(detached=False, git=True)
        page.route("**/api/git", lambda route: route.fulfill(json=SNAPSHOT))
        page.click("#perspective button[value=git]")
        expect(page.locator("#gitMessage")).to_be_enabled()
        with page.expect_popup() as popup:
            page.click("#gitChanges .panelDetach")
        page.evaluate('panelDock.switchTo("development")')
        self.assertTrue(page.evaluate('$("gitDiff").hidden && active.dirty'))
        message = popup.value.locator("#gitMessage")
        message.focus()
        popup.value.keyboard.insert_text("draft")
        expect(message).to_have_value("draft")
        message.press("ControlOrMeta+z")
        self.assertTrue(page.evaluate("active.dirty"))
        expect(message).to_have_value("")
        message.press("Meta+Shift+z" if sys.platform == "darwin" else "Control+y")
        expect(message).to_have_value("draft")
        self.assertTrue(page.evaluate("active.dirty"))
        message.evaluate("el => el.setSelectionRange(3, 3)")
        self.save_from_panel(page, message, "ControlOrMeta+s")
        expect(message).to_be_focused()
        self.assertEqual(message.evaluate("el => [el.selectionStart, el.selectionEnd]"), [3, 3])

    def test_save_restores_property_selection(self):
        page, _, field = self.inspector()
        field.evaluate('el => el.setSelectionRange(2, 6, "backward")')
        self.save_from_panel(page, field, "ControlOrMeta+s")
        expect(field).to_be_focused()
        self.assertEqual(field.evaluate("el => [el.selectionStart, el.selectionEnd, el.selectionDirection]"),
                         [2, 6, "backward"])

    def test_panel_history_and_reassigned_save(self):
        page, panel, field = self.inspector("Ctrl+Alt+S")
        self.assertEqual(page.evaluate('ideSettings.key("save")'), "Ctrl+Alt+S")
        original = self.source.read_bytes()
        field.press("ControlOrMeta+z")
        self.assertFalse(page.evaluate("active.dirty"))
        panel.keyboard.press("Meta+Shift+z" if sys.platform == "darwin" else "Control+y")
        self.assertTrue(page.evaluate("active.dirty"))
        # Undo and redo replace the inspector controls. Without focusing the new
        # field both shortcuts go to the popup body and bypass saveFromPanel.
        expect(field).to_have_value("Новый заголовок")
        field.press("ControlOrMeta+s")
        self.assertTrue(page.evaluate("active.dirty && !active.saving"))
        self.assertEqual(self.source.read_bytes(), original)
        self.save_from_panel(page, field, "Control+Alt+s")
