"""The module structure panel keeps its own setting, and common modules are leaves of the metadata tree."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from check_forms import descriptor, expect, sync_playwright, write
from clean_dump import CATALOG, DOCUMENT, FORM, dump, open_module

COMMON = "CommonModules/ОбщегоНазначения/Ext/Module.bsl"
MANAGER = f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl"


class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = dump(self.folder / "src")

    @contextmanager
    def session(self, width=1500):
        """Start the reader and a clean page. The next session sees what this one has saved."""
        reader = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", str(self.root), "--port", "0"],
            stdout=subprocess.PIPE, text=True, cwd=ROOT,
            env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"))
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(8000)
        try:
            page.goto(reader.stdout.readline().strip())
            page.wait_for_function("() => typeof active === 'object' && active?.ready")
            yield page
            self.assertEqual(errors, [])
        finally:
            page.close()
            reader.terminate()
            reader.wait()
            reader.stdout.close()

    def layout(self, page, **body):
        url = page.url + "api/layout"
        if not body:
            return page.request.get(url).json()
        return page.request.post(url, data=body, headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})

    def open_form(self, page):
        page.locator("#tabs .tab").filter(has_text=FORM).first.click()
        page.wait_for_function("active?.mode === 'form' && active.ready")
        expect(page.locator("#inspector")).to_be_hidden()

    def saved(self, page, visible, perspective=None):
        """Wait until the layout on disk has the current visibility of the inspector."""
        for _ in range(80):
            layout = self.layout(page)
            if perspective:
                layout = layout["perspectives"][perspective]
            if ("inspector" in layout["visible"]) == visible:
                return
            page.wait_for_timeout(50)
        self.fail("The layout is not saved")


class ModulePanel(Browser):
    def shown(self, page, path):
        open_module(page, path)
        expect(page.locator("#inspector")).to_be_visible()
        expect(page.locator("#panelTitle")).to_have_text("Структура модуля")

    def closed(self, page, path):
        open_module(page, path)
        expect(page.locator("#inspector")).to_be_hidden()

    def test_layout_saved_on_form_keeps_panel(self):
        with self.session() as page:
            self.shown(page, COMMON)
            self.open_form(page)
            self.saved(page, False)
        with self.session() as page:
            palette = page.locator("#palette")
            self.shown(page, COMMON)
            palette.get_by_text("ТекущаяДатаПользователя", exact=True).click()
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 6)
            self.shown(page, MANAGER)
            palette.get_by_text("ЭтоЦифра", exact=True).click()
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 5)
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))

    def test_closing_survives_restart_and_other_tabs(self):
        for close in (lambda page: page.keyboard.press("F4"), lambda page: page.click("#closePanel"),
                      lambda page: page.click("#panelToggle")):
            with self.session() as page:
                self.shown(page, COMMON)
                close(page)
                expect(page.locator("#inspector")).to_be_hidden()
                # An object shows its properties, a form hides them. Neither is a choice for modules.
                page.evaluate("path => window.openReference(path)", f"Documents/{DOCUMENT}.xml")
                expect(page.locator("#inspector")).to_be_visible()
                self.closed(page, MANAGER)
                self.open_form(page)
                page.keyboard.press("F4")
                expect(page.locator("#inspector")).to_be_visible()
                self.saved(page, True)
            with self.session() as page:
                self.closed(page, COMMON)
                self.closed(page, MANAGER)
                page.keyboard.press("F4")
                expect(page.locator("#inspector")).to_be_visible()
                self.open_form(page)
                self.saved(page, False)
            with self.session() as page:
                self.shown(page, MANAGER)

    def test_old_layout_shows_panel(self):
        with self.session() as page:
            self.shown(page, COMMON)
            page.keyboard.press("F4")
            self.saved(page, False)
            old = self.layout(page)
            self.assertIs(old["inspector"], False)
            self.assertEqual(self.layout(page, **{**old, "inspector": 1}).status, 400)
            for item in (old, *old["perspectives"].values()):
                del item["inspector"]
            self.assertTrue(self.layout(page, **old).ok)
            self.assertNotIn("inspector", self.layout(page))
        with self.session() as page:
            self.shown(page, COMMON)
            self.shown(page, MANAGER)

    def test_narrow_window_and_perspectives(self):
        with self.session(width=1100) as page:
            self.shown(page, COMMON)
            self.open_form(page)
            page.click("#perspective button[value=debug]")
            self.closed(page, MANAGER)
            page.click("#perspective button[value=development]")
            expect(page.locator("#inspector")).to_be_visible()
            expect(page.locator("#palette")).to_contain_text("ЭтоЦифра")
            # The debugger has its own choice.
            page.click("#perspective button[value=debug]")
            page.keyboard.press("F4")
            expect(page.locator("#inspector")).to_be_visible()
            self.open_form(page)
            self.saved(page, False, "debug")
        with self.session(width=1100) as page:
            page.click("#perspective button[value=debug]")
            self.shown(page, COMMON)


if __name__ == "__main__":
    unittest.main()
