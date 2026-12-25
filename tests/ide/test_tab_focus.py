"""A tab opened with the mouse or a shortcut is ready for typing. Moving along the strip keeps the focus there."""

import unittest

from test_module_panel import Browser, COMMON, FORM, open_module

FILLING = "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
NAMES = {COMMON: "ОбщегоНазначения", FILLING: "ЗаполнениеДокументов"}


class TabFocus(Browser):
    def tab(self, page, path):
        return page.locator("#tabs .tab").filter(has_text=NAMES[path])

    def in_text(self, page, path):
        page.wait_for_function("""path => active?.ready && active.path === path &&
            editor.getModel() === active.model && editor.hasTextFocus()""", arg=path)

    def on_strip(self, page, path):
        """The module is on the screen, the focus is on its tab."""
        page.wait_for_function("""path => active?.ready && active.path === path && editor.getModel() === active.model &&
            document.activeElement.matches(".tab.active")""", arg=path)
        page.wait_for_timeout(100)
        self.assertFalse(page.evaluate("editor.hasTextFocus()"))

    def two_modules(self, page):
        open_module(page, COMMON)
        page.evaluate("editor.setPosition({lineNumber: 2, column: 3})")
        open_module(page, FILLING)

    def test_click_returns_to_the_place_in_the_text(self):
        with self.session() as page:
            self.two_modules(page)
            self.tab(page, COMMON).click()
            page.keyboard.type("я")
            self.in_text(page, COMMON)
            self.assertEqual(page.evaluate("[editor.getPosition().lineNumber, editor.getPosition().column]"), [2, 4])
            self.assertEqual(page.evaluate("editor.getModel().getLineContent(2)[2]"), "я")
            # The same tab again.
            page.locator("#filter").focus()
            self.tab(page, COMMON).click()
            self.in_text(page, COMMON)
            self.assertEqual(page.evaluate("editor.getPosition().column"), 4)

    def test_shortcuts_and_the_list_of_tabs(self):
        with self.session() as page:
            self.two_modules(page)
            self.tab(page, COMMON).click()
            for path in (FILLING, COMMON):
                page.keyboard.press("Control+Shift+Tab" if path == COMMON else "Control+Tab")
                self.in_text(page, path)
            page.click("#tabListButton")
            page.fill("#tabSearch", NAMES[FILLING])
            page.keyboard.press("Enter")
            self.in_text(page, FILLING)
            page.keyboard.press("Control+w")
            page.wait_for_function("path => active?.path !== path", arg=FILLING)
            page.keyboard.press("Control+Shift+t")
            self.in_text(page, FILLING)

    def test_keys_of_the_strip_keep_the_focus(self):
        with self.session() as page:
            self.two_modules(page)
            self.tab(page, FILLING).focus()
            page.keyboard.press("ArrowLeft")
            self.on_strip(page, COMMON)
            page.keyboard.press("ArrowRight")
            self.on_strip(page, FILLING)
            page.keyboard.press("Enter")
            self.on_strip(page, FILLING)
            page.keyboard.press("Home")
            page.keyboard.press("End")
            self.on_strip(page, FILLING)

    def test_tree_and_form_keep_the_focus(self):
        with self.session() as page:
            self.form_tab(page)
            page.locator("#tree").focus()
            open_module(page, COMMON)
            self.assertEqual(page.evaluate("document.activeElement.id"), "tree")
            page.locator("#tabs .tab").filter(has_text=FORM).first.click()
            page.wait_for_function("active?.mode === 'form' && active.ready")
            self.assertTrue(page.evaluate("document.activeElement.matches('.tab.active')"))

    def test_module_that_is_still_read(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("""async path => {
                const read = loadTab;
                loadTab = async t => { await new Promise(done => { window.finish = done; }); return read(t); };
                await show(await resolveFileNode(path), "bsl", true);
            }""", FILLING)
            self.tab(page, FILLING).click()
            page.wait_for_function("path => active.path === path && !!window.finish", arg=FILLING)
            # The user goes on to another field: the module must not take the focus from it.
            page.locator("#filter").focus()
            page.evaluate("finish()")
            page.wait_for_function("active.ready && editor.getModel() === active.model")
            page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("document.activeElement.id"), "filter")
            page.evaluate("path => { closeOwners(tabs.filter(t => t.path === path), tabs[0]); window.finish = null; }", FILLING)
            page.evaluate("async path => { await show(await resolveFileNode(path), 'bsl', true); }", FILLING)
            self.tab(page, FILLING).click()
            page.wait_for_function("path => active.path === path && !!window.finish", arg=FILLING)
            page.evaluate("finish()")
            self.in_text(page, FILLING)


if __name__ == "__main__":
    unittest.main()
