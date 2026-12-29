"""Interactions between the maximized editor, the normal layout and the saved session."""

import unittest

from test_module_panel import Browser, COMMON, MANAGER, expect, open_module, wait_for_ide, write
from test_editor_zoom import TAB, FILLING, geometry


class ZoomInteractions(Browser):
    def test_journal_resumes_after_visibility_change(self):
        with self.session() as page:
            open_module(page, COMMON)
            with page.expect_response("**/api/events?after=*") as first:
                page.click("#toggleJournal")
            first.value.finished()
            page.dblclick(TAB)
            expect(page.locator("#journal")).to_be_hidden()
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            with page.expect_response(lambda r: r.url.endswith("/api/events") and r.request.method == "POST"):
                page.evaluate("status('Проверка обновления журнала', true)")
            reads = []
            page.on("request", lambda r: reads.append(r.url) if "/api/events?after=" in r.url else None)
            page.dblclick(TAB)
            expect(page.locator("#journal")).to_be_visible()
            expect(page.locator("#eventRows")).to_contain_text("Проверка обновления журнала")
            self.assertTrue(reads)

    def test_search_keys_keep_editor_maximized(self):
        write(self.root, MANAGER, "// Первое совпадение\n// Второе совпадение\n")
        with self.session() as page:
            open_module(page, MANAGER)
            page.keyboard.press("ControlOrMeta+Shift+f")
            page.select_option("#searchScope", "open")
            page.fill("#wsQuery", "совпадение")
            page.press("#wsQuery", "Enter")
            hits = page.locator("#wsHits button")
            expect(hits).to_have_count(2)
            hits.first.click()
            page.wait_for_function("editor.getSelection().startLineNumber === 1 && !editor.getSelection().isEmpty()")
            page.dblclick(TAB)
            for key, line in (("F8", 2), ("Shift+F8", 1)):
                page.keyboard.press(key)
                expect(hits.nth(line - 1)).to_have_attribute("aria-current", "true")
                page.wait_for_function("line => editor.getSelection().startLineNumber === line", arg=line)
                expect(page.locator("#navigator")).to_be_hidden()

    def test_preview_selection_and_explicit_properties(self):
        with self.session() as page:
            self.open_form(page)
            page.keyboard.press("F4")
            inspector = page.locator("#inspector")
            expect(inspector).to_be_visible()
            page.dblclick(TAB)
            field = page.frame_locator("#preview iframe").locator('.fp-item[data-name="Комментарий"]').first
            field.click()
            expect(page.locator("#outline .part.picked")).to_contain_text("Комментарий")
            expect(page.locator("#navigator")).to_be_hidden()
            expect(inspector).to_be_hidden()
            page.locator("#outline .part.picked").dblclick()
            expect(inspector).to_be_visible()
            page.dblclick(TAB)
            page.keyboard.press("F4")
            expect(inspector).to_be_visible()

    def test_git_keeps_document_actions(self):
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, FILLING)
            page.click('#perspective button[value="git"]')
            expect(page.locator("#gitDiff")).to_be_visible()
            page.click("#tabActions")
            menu = page.locator("#tabMenu")
            for action in ("pin", "others", "all", "editorZoom"):
                expect(menu.locator(f'[data-command="{action}"]')).to_be_enabled()
            menu.locator('[data-command="others"]').click()
            expect(page.locator("#tabs .tab")).to_have_count(1)
            self.assertEqual(page.evaluate("tabs[0].path"), FILLING)

    def test_active_tab_reveals_linked_node(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#linkWithEditor")
            leaf = page.locator("#tree .selected .label")
            expect(leaf).to_have_text("ОбщегоНазначения")
            page.click("#collapse")
            expect(leaf).to_have_count(0)
            page.click(TAB)
            expect(leaf).to_have_text("ОбщегоНазначения")

    def test_reselect_while_another_tab_loads(self):
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, FILLING)
            page.evaluate("flushTabs()")
            page.reload()
            wait_for_ide(page)
            self.assertEqual(page.evaluate("active.path"), FILLING)
            held = []
            page.route("**/api/branch?*", held.append)
            with page.expect_request("**/api/branch?*"):
                page.locator("#tabs .tab").first.click()
            page.click(TAB)
            held.pop().continue_()
            page.unroute("**/api/branch?*")
            page.evaluate("flushTabs()")
            page.reload()
            wait_for_ide(page)
            self.assertEqual(page.evaluate("active.path"), FILLING)

    def test_zoom_focus_from_tree_and_menu(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#ideSettings")
            page.click('[data-binding="editorZoom"]')
            page.keyboard.press("Control+Shift+9")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.focus("#tree")
            page.keyboard.press("Control+Shift+9")
            expect(page.locator("#navigator")).to_be_hidden()
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))
            page.click(TAB, button="right")
            page.click('#tabMenu [data-command="editorZoom"]')
            expect(page.locator("#navigator")).to_be_visible()
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))

    def test_return_detached_panel(self):
        with self.session() as page:
            open_module(page, COMMON)
            with page.expect_popup() as opened:
                page.click("#navigator .panelDetach")
            page.dblclick(TAB)
            opened.value.click("#navigator .panelDetach")
            expect(page.locator("#navigator")).to_be_visible()
            expect(page.locator('[data-panel="navigator"]')).to_be_focused()
            with page.expect_popup() as opened:
                page.click("#navigator .panelDetach")
            page.dblclick(TAB)
            opened.value.close()
            expect(page.locator("#navigator")).to_be_attached()
            page.dblclick(TAB)
            expect(page.locator("#navigator")).to_be_visible()

    def test_perspective_layouts(self):
        with self.session() as page:
            open_module(page, COMMON)
            for perspective, tab in (("debug", TAB), ("git", "#gitDiffTab")):
                page.click(f'#perspective button[value="{perspective}"]')
                page.press("#grip", "ArrowRight")
                before = geometry(page)
                page.dblclick(tab)
                expect(page.locator("#navigator")).to_be_hidden()
                page.dblclick(tab)
                self.assertEqual(geometry(page), before)


if __name__ == "__main__":
    unittest.main()
