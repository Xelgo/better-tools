"""Opening and editing managed forms in the IDE, #390."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_forms import expect, project, reader, sync_playwright
from clean_dump import launch
from metadata import xml


class FormPreview(unittest.TestCase):
    def open_form(self, controls, save=None):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve() / "Проект"
        data = project(self.root, controls)
        self.source = self.root / data["path"] / "Ext/Form.xml"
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

    def test_worker_dependencies(self):
        page = self.open_form('<InputField name="Код" id="1"><DataPath>Код</DataPath></InputField>')
        field = page.frame_locator("#preview iframe").locator('.fp-item[data-name="Код"]').first
        field.click()
        expect(field).to_have_attribute("data-tag", "InputField")
        self.assertTrue(page.evaluate("formCoreBridge.traces().some(t => t.workerMs >= 0)"))
        optional = {"bsl-system-enums.js", "bsl-form-item-names.js", "query-builder-core.js"}
        self.assertEqual([(name, status) for name, status in self.responses if name in optional and status >= 400], [])

    def inspector(self, save=None):
        page = self.open_form('<InputField name="Поле" id="1"><DataPath>Данные</DataPath></InputField>', save)
        page.locator("#outline .part").get_by_text("Поле", exact=True).click()
        if not page.locator("#palette").is_visible():
            page.keyboard.press("F4")
        with page.expect_popup() as popup:
            page.click("#inspector .panelDetach")
        panel = popup.value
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

    def test_save_from_focused_property(self):
        page, panel, field = self.inspector()
        self.save_from_panel(page, field, "ControlOrMeta+s")
        self.assertFalse(panel.is_closed())

    def test_panel_history_and_reassigned_save(self):
        page, panel, field = self.inspector("Ctrl+Alt+S")
        self.assertEqual(page.evaluate('ideSettings.key("save")'), "Ctrl+Alt+S")
        original = self.source.read_bytes()
        field.press("ControlOrMeta+z")
        self.assertFalse(page.evaluate("active.dirty"))
        panel.keyboard.press("Meta+Shift+z" if sys.platform == "darwin" else "Control+y")
        self.assertTrue(page.evaluate("active.dirty"))
        panel.keyboard.press("ControlOrMeta+s")
        self.assertTrue(page.evaluate("active.dirty && !active.saving"))
        self.assertEqual(self.source.read_bytes(), original)
        self.save_from_panel(page, panel.keyboard, "Control+Alt+s")
