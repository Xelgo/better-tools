"""The central editor and the docked panels share one temporary maximized view."""

import unittest

from test_module_panel import Browser, COMMON, DOCUMENT, MANAGER, descriptor, expect, open_module, write
from test_sheet_borders import PATH, SHEET, TEMPLATE, open_sheet
from test_tab_focus import FILLING
from test_tab_signs import connect

TAB = "#tabs .tab.active > span"
CENTER = "#middle > section"


def geometry(page):
    return page.evaluate("""() => [...document.querySelectorAll(
        '[data-dock-edge], .dockRail, .dockTab, .dock > .panel, #middle > section'
    )].map(el => [el.id, el.dataset.panel, el.ariaSelected, el.ariaExpanded,
        el.hidden, el.getBoundingClientRect().toJSON()])""")


class EditorZoom(Browser):
    def maximized(self, page):
        self.assertEqual(page.locator(CENTER).bounding_box(), page.locator("main").bounding_box())
        expect(page.locator("[data-dock-edge]:visible, .dockRail:visible, #dockFlyout:visible")).to_have_count(0)
        for selector in ("body > header", "#toolbar", "body > footer"):
            expect(page.locator(selector)).to_be_visible()

    def monaco(self, page):
        page.wait_for_function("""() => {
            const {width, height} = editor.getLayoutInfo();
            return width === $('editor').clientWidth && height === $('editor').clientHeight;
        }""")

    def test_double_click_and_layout(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#toggleProblems")
            page.click("#toggleProcesses")
            page.press("#grip", "ArrowRight")
            page.click('[data-panel="problems"]', button="right")
            page.locator("#panelMenu").get_by_text("Автоматически скрывать").click()
            expect(page.locator(".dockRail:visible")).to_have_count(1)
            before = geometry(page)
            page.dblclick(TAB)
            self.maximized(page)
            self.monaco(page)
            page.keyboard.press("Escape")
            self.maximized(page)
            page.dblclick(TAB)
            self.monaco(page)
            self.assertEqual(geometry(page), before)
            expect(page.locator("#tabs .pinned")).to_have_count(0)

    def test_tab_menu_and_git_comparison(self):
        with self.session() as page:
            page.click('#perspective button[value="git"]')
            git = page.locator("#gitDiffTab")
            git.click(button="right")
            maximize = page.get_by_role("menuitem", name="Развернуть редактор")
            expect(maximize).to_be_visible()
            maximize.click()
            self.maximized(page)
            git.dblclick()
            expect(page.locator("#gitChanges")).to_be_visible()
            open_module(page, COMMON)
            page.click(TAB, button="right")
            maximize.click()
            self.maximized(page)
            git.click()
            self.maximized(page)
            page.click("#tabActions")
            page.get_by_role("menuitem", name="Восстановить панели").click()
            expect(page.locator("#gitDiff")).to_be_visible()
            expect(page.locator("#gitChanges")).to_be_visible()

    def test_key(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#ideSettings")
            key = page.get_by_role("button", name="Назначить · Развернуть редактор", exact=True)
            expect(key).to_have_text("Назначить")
            key.click()
            page.keyboard.press("Control+Shift+9")
            expect(key).to_have_text("Ctrl+Shift+9")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.evaluate("editor.focus()")
            page.keyboard.press("Control+Shift+9")
            self.maximized(page)
            page.keyboard.press("Control+Shift+9")
            expect(page.locator("#navigator")).to_be_visible()

    def test_definition_and_opening_files(self):
        with self.session() as page:
            open_module(page, FILLING)
            page.click("#linkWithEditor")
            page.dblclick(TAB)
            page.evaluate("jumpLine(2, 41)")
            page.keyboard.press("F12")
            page.wait_for_function("path => active?.path === path && active.ready", arg=COMMON)
            self.maximized(page)
            page.locator("#tabs .tab").first.click()
            self.assertEqual(page.evaluate("active.path"), FILLING)
            self.maximized(page)
            open_module(page, MANAGER)
            self.maximized(page)
            page.click(TAB, button="middle")
            expect(page.locator("#tabs .tab")).to_have_count(2)
            self.maximized(page)
            page.click(TAB, button="right")
            page.locator('#tabMenu [data-command="all"]').click()
            expect(page.locator("#navigator")).to_be_visible()

    def test_panel_requests(self):
        with self.session() as page:
            open_module(page, COMMON)
            for button, panel in (("#toggleProblems", "#problems"), ("#toggleProcesses", "#processes")):
                page.click(button)
                expect(page.locator(panel)).to_be_visible()
                page.dblclick(TAB)
                self.maximized(page)
                page.click(button)
                expect(page.locator(panel)).to_be_visible()
                expect(page.locator("#navigator")).to_be_visible()
            page.dblclick(TAB)
            self.maximized(page)
            page.keyboard.press("ControlOrMeta+Shift+f")
            expect(page.locator("#wsQuery")).to_be_focused()
            page.fill("#wsQuery", "СообщитьПользователю")
            page.press("#wsQuery", "Enter")
            expect(page.locator("#wsHits mark").first).to_be_visible()
            expect(page.locator("#navigator")).to_be_visible()

    def test_debugger_stop(self):
        settings = dict(types=["Server"], users=[], errors=False, filters=[], points=[])
        state = dict(session="s1", application="Пример", targets=[], stops={}, version=0, settings=settings)

        def debug(route):
            route.fulfill(json={"values": []} if route.request.post_data_json["op"] == "evaluate" else state)

        with self.session() as page:
            open_module(page, COMMON)
            with self.polled(page, "**/api/debug", debug):
                page.evaluate("options => debugTools.started(options)", settings)
                expect(page.locator("#dbgStack")).to_be_visible()
                state.pop("settings")
                page.dblclick(TAB)
                self.maximized(page)
                state["stops"] = {"target": dict(id="pause", frames=[dict(path=MANAGER, line=2)])}
                page.wait_for_function("path => active?.path === path && active.ready", arg=MANAGER)
                expect(page.locator("#dbgStack .dbgSelected")).to_be_visible()
                expect(page.locator("#navigator")).to_be_visible()

    def test_restart(self):
        with self.session() as page:
            open_module(page, COMMON)
            with page.expect_response(lambda r: r.url.endswith("/api/layout") and
                                      r.request.method == "POST" and "processes" in r.request.post_data_json["visible"]) as saved:
                page.click("#toggleProcesses")
            self.assertTrue(saved.value.ok)
            expect(page.locator("#processes")).to_be_visible()
            page.dblclick(TAB)
            self.maximized(page)
            self.assertEqual(self.layout(page), saved.value.request.post_data_json)
        with self.session() as page:
            open_module(page, COMMON)
            for panel in ("#navigator", "#inspector", "#processes"):
                expect(page.locator(panel)).to_be_visible()

    def test_form_object_and_detached_window(self):
        with self.session() as page:
            self.open_form(page)
            preview = page.locator("#preview iframe")
            expect(preview).to_be_visible()
            width = preview.bounding_box()["width"]
            page.dblclick(TAB)
            self.maximized(page)
            page.wait_for_function("w => document.querySelector('#preview iframe').clientWidth > w", arg=width)
            page.dblclick(TAB)
            page.wait_for_function("w => document.querySelector('#preview iframe').clientWidth === w", arg=width)
            with page.expect_popup() as popup:
                page.click("#navigator .panelDetach")
            nav = popup.value.locator("#navigator")
            expect(nav).to_be_visible()
            page.evaluate("path => window.openReference(path)", f"Documents/{DOCUMENT}.xml")
            expect(page.locator("#objectPage")).to_be_visible()
            page.dblclick(TAB)
            self.maximized(page)
            expect(nav).to_be_visible()

    def test_detached_panel_window(self):
        """The shell reads the panel and its size from the fragment and closes the window on request."""
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("""() => {
                Object.defineProperty(navigator, "platform", {get: () => "MacIntel"});
                window.btDesktop = {panelWindows: true, closed: [], titled: [], keys: [],
                    menuKey(id, key) { this.keys.push([id, key]); },
                    panelClosed(id) { this.closed.push(id); },
                    panelTitle(id, title) { this.titled.push([id, title]); }};
            }""")
            with page.expect_popup() as event:
                page.click("#navigator .panelDetach")
            window = event.value
            first = page.evaluate("window.btDesktop.titled[0][0]")
            self.assertRegex(first, r"^[A-Za-z][A-Za-z0-9]{0,47}$")
            self.assertRegex(window.url, rf"^about:blank#bt-panel={first}&width=\d+&height=\d+$")
            self.assertEqual(window.evaluate("window.name"), "bt-panel-navigator-" + first)
            expect(window.locator("#navigator")).to_be_visible()
            self.assertEqual(window.evaluate("document.title"), "Навигатор · Better Tools")
            self.assertEqual(page.evaluate("window.btDesktop.titled"),
                             [[first, "Навигатор · Better Tools"]])
            # The shell closes the window itself: the page only reports the panel back.
            window.click("#navigator .panelDetach")
            expect(page.locator("#navigator")).to_be_visible()
            self.assertFalse(window.is_closed())
            self.assertEqual(page.evaluate("window.btDesktop.closed"), [first])

            # A late PanelReturn for the first window must not pull the next one back.
            with page.expect_popup() as event:
                page.click("#navigator .panelDetach")
            second_window = event.value
            second = page.evaluate("window.btDesktop.titled[1][0]")
            self.assertNotEqual(first, second)
            self.assertRegex(second_window.url, rf"^about:blank#bt-panel={second}&width=\d+&height=\d+$")
            page.evaluate("id => window.oneCPanelClose(id)", first)
            window.close()
            expect(second_window.locator("#navigator")).to_be_visible()
            self.assertEqual(page.evaluate("window.btDesktop.closed"), [first])
            second_window.evaluate("""document.body.dispatchEvent(new KeyboardEvent("keydown",
                {code: "KeyH", key: "h", metaKey: true, bubbles: true, cancelable: true}))""")
            self.assertEqual(page.evaluate("window.btDesktop.keys"), [[second, "h"]])
            page.evaluate("id => window.oneCPanelClose(id)", second)
            expect(page.locator("#navigator")).to_be_visible()
            self.assertEqual(page.evaluate("window.btDesktop.closed"), [first, second])
            second_window.close()

    def test_external_project_and_pinned_tab(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Правки",
              "<CommonModule>ОбщегоНазначения</CommonModule>",
              "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        write(addon, "CommonModules/ОбщегоНазначения.xml", descriptor("CommonModule", "ОбщегоНазначения"))
        write(addon, COMMON, "// Дополнение")
        with self.session() as page:
            prefix = connect(page, addon, "extension", "Правки")
            open_module(page, COMMON)
            open_module(page, prefix + COMMON)
            tabs = page.locator("#tabs .tab")
            tabs.last.drag_to(tabs.first, target_position={"x": 6, "y": 18})
            self.assertEqual(tabs.first.evaluate("el => el.doc.path"), prefix + COMMON)
            tabs.first.locator(".tabPin").click()
            expect(page.locator("#navigator")).to_be_visible()
            tabs.last.click()
            expect(page.locator("#navigator")).to_be_visible()
            page.dblclick("#pinnedTabs .tab > span")
            self.maximized(page)
            self.assertEqual(page.evaluate("active.path"), prefix + COMMON)
            page.dblclick(TAB)
            expect(page.locator("#navigator")).to_be_visible()
            expect(page.locator("#pinnedTabs .tab.active")).to_have_count(1)

    def test_template(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример", "<CommonTemplate>Печать</CommonTemplate>"))
        write(self.root, TEMPLATE + ".xml", descriptor("CommonTemplate", "Печать", properties=
              "<TemplateType>SpreadsheetDocument</TemplateType>"))
        write(self.root, PATH, SHEET.decode("utf-8-sig"))
        with self.session() as page:
            open_sheet(page)
            page.dblclick(TAB)
            self.maximized(page)
            expect(page.locator("#sheetGrid .mxCell").first).to_be_visible()
            page.dblclick(TAB)
            expect(page.locator("#navigator")).to_be_visible()


if __name__ == "__main__":
    unittest.main()
