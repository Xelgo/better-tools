"""Back and forward through the places in the code that the user left."""

import json
import sys
import unittest

from test_module_panel import Browser, COMMON, DOCUMENT, MANAGER, descriptor, expect, open_module, wait_for_ide, write

FILLING = "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
MAC = sys.platform == "darwin"
BACK, FORWARD = ("Control+Minus", "Control+Shift+Minus") if MAC else ("Alt+ArrowLeft", "Alt+ArrowRight")
DEFAULTS = ("Ctrl+Minus", "Ctrl+Shift+Minus") if MAC else ("Alt+ArrowLeft", "Alt+ArrowRight")
CALL = 402
READING = "**/api/document?*"


def method(name, body="    Сообщить(1);\n"):
    return f"Процедура {name}() Экспорт\n{body}{'    // Текст' + chr(10) if body else ''}КонецПроцедуры\n\n"


class CodeHistory(Browser):
    def setUp(self):
        super().setUp()
        # Every method takes five lines: "Проба20" starts at the line 101.
        write(self.root, COMMON, "".join(method(f"Проба{n}") for n in range(100)))
        write(self.root, FILLING, "".join(method(f"Заполнить{n}") for n in range(80))
              + method("Вызов", "    ОбщегоНазначения.Проба60();\n"))

    def at(self, page, path, line):
        page.wait_for_function("""([path, line]) => active?.ready && active.path === path &&
            editor.getModel() === active.model && editor.getPosition().lineNumber === line""", arg=[path, line])

    def jump(self, page, line):
        """The list of methods above the text."""
        page.select_option("#methods", str(line))
        self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), line)

    def back(self, page, path, line):
        page.keyboard.press(BACK)
        self.at(page, path, line)

    def forward(self, page, path, line):
        page.keyboard.press(FORWARD)
        self.at(page, path, line)

    def stays(self, page, key, path, line):
        page.keyboard.press(key)
        page.wait_for_timeout(300)
        self.at(page, path, line)

    def definition(self, page, line, column):
        page.evaluate("([line, column]) => { editor.setPosition({lineNumber: line, column}); editor.focus(); }", [line, column])
        page.keyboard.press("F12")

    def close(self, page, path):
        page.evaluate("path => closeOwners(tabs.filter(t => t.path === path))", path)

    def route(self, page, handler):
        """The page can send some requests past its first route, wait until it catches them."""
        page.route(READING, handler)
        page.route("**/route-works", lambda route: route.fulfill(body="yes"))
        page.wait_for_function("() => fetch('/route-works').then(r => r.text()).then(text => text === 'yes')")

    def hold(self, page):
        """Modules are read only when the test lets them."""
        held = []
        self.route(page, lambda route: held.append(route))
        return held

    def held(self, page, held):
        for _ in range(300):
            if held:
                return held.pop()
            page.wait_for_timeout(50)
        self.fail("Nothing is read")

    def finish(self, page, reading):
        """Until the answer comes the keys only join the queue, and it is dropped when the user has moved."""
        with page.expect_request_finished(lambda request: request == reading.request):
            reading.continue_()

    def settings(self, page, bindings):
        url = page.url.rstrip("/")
        answer = page.request.post(url + "/api/ide-settings", headers={"Origin": url, "X-1C-Editor": "1"},
                                   data={"settings": {"bindings": bindings, "profiles": [], "selected": 0}})
        self.assertEqual(answer.status, 200, answer.text())
        page.reload()
        wait_for_ide(page)

    def test_definition_in_another_module(self):
        with self.session() as page:
            open_module(page, FILLING)
            self.definition(page, CALL, 25)
            self.at(page, COMMON, 301)
            # The first line, where the module opens before the jump, is not a place.
            self.back(page, FILLING, CALL)
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))
            self.assertEqual(page.evaluate("editor.getPosition().column"), 25)
            self.forward(page, COMMON, 301)
            self.stays(page, FORWARD, COMMON, 301)

    def test_places_inside_a_module(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            page.locator("#palette").get_by_text("Проба40", exact=True).click()
            self.at(page, COMMON, 201)
            # The keys move the current place and add nothing.
            for _ in range(14):
                page.keyboard.press("ArrowDown")
            self.at(page, COMMON, 215)
            # Nearby places are one place.
            self.jump(page, 221)
            self.jump(page, 401)
            self.back(page, COMMON, 221)
            self.back(page, COMMON, 101)
            self.forward(page, COMMON, 221)
            self.forward(page, COMMON, 401)
            self.back(page, COMMON, 221)
            # A new jump after "back" drops the places ahead.
            self.jump(page, 301)
            self.stays(page, FORWARD, COMMON, 301)
            self.back(page, COMMON, 221)

    def test_definition_in_the_same_module(self):
        write(self.root, COMMON, method("Цель") + method("Проба") * 30 + method("Вызов", "    Цель();\n"))
        with self.session() as page:
            open_module(page, COMMON)
            self.definition(page, 157, 6)
            self.at(page, COMMON, 1)
            self.back(page, COMMON, 157)

    def test_edits_move_the_places(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            self.jump(page, 301)
            self.jump(page, 401)
            page.evaluate("""() => editor.executeEdits("test", [{range: new monaco.Range(1, 1, 1, 1), text: "// 1\\n// 2\\n// 3\\n"},
                {range: new monaco.Range(150, 1, 160, 1), text: ""}])""")
            self.back(page, COMMON, 294)
            self.assertEqual(page.evaluate("editor.getModel().getLineContent(294)"), "Процедура Проба60() Экспорт")
            self.back(page, COMMON, 104)
            # Undo returns them. It also shows the place of the edit, that is a new jump.
            page.evaluate("editor.getModel().undo()")
            self.at(page, COMMON, 401)
            self.back(page, COMMON, 101)
            # The text is read again after a change outside the editor.
            page.evaluate("active.model.setValue(active.model.getValue())")
            self.forward(page, COMMON, 401)

    def test_closed_tab_is_opened_again(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            open_module(page, FILLING)
            self.jump(page, 201)
            open_module(page, COMMON)
            page.evaluate("editor.executeEdits('test', [{range: new monaco.Range(1, 1, 1, 1), text: '//\\n'}])")
            page.keyboard.press("Control+w")
            page.locator("dialog.question").get_by_role("button", name="Отмена").click()
            self.at(page, COMMON, 102)
            page.evaluate("editor.getModel().undo()")
            page.wait_for_function("!active.dirty")
            # Closing shows the other tab, that is a new place.
            page.keyboard.press("Control+w")
            page.wait_for_function("path => active?.ready && active.path !== path", arg=COMMON)
            self.assertFalse(page.evaluate("path => tabs.some(t => t.path === path)", COMMON))
            self.back(page, COMMON, 101)
            self.assertEqual(page.evaluate("path => tabs.filter(t => t.path === path).length", COMMON), 1)

    def test_deleted_module_is_skipped(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            open_module(page, FILLING)
            open_module(page, MANAGER)
            page.evaluate("path => closeOwners(tabs.filter(t => t.path === path))", FILLING)
            (self.root / FILLING).unlink()
            self.back(page, COMMON, 101)
            self.assertFalse(page.evaluate("path => tabs.some(t => t.path === path)", FILLING))
            self.forward(page, MANAGER, 1)

    def test_module_that_cannot_be_read_is_skipped(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            open_module(page, FILLING)
            open_module(page, MANAGER)
            self.close(page, FILLING)
            self.route(page, lambda route: route.fulfill(status=500, json={"error": "Нет доступа"}))
            self.back(page, COMMON, 101)
            self.assertFalse(page.evaluate("path => tabs.some(t => t.path === path)", FILLING))

    def test_slow_reading_leaves_the_user_in_place(self):
        def comparison(page):
            page.click("#gitDiffTab")
            expect(page.locator("#gitDiff")).to_be_visible()

        def other(page):
            # The module of an object is shown in the tab of the object.
            page.evaluate("""path => [...document.querySelectorAll("#tabs .tab")]
                .find(el => (el.doc.lastView || el.doc).path === path).click()""", MANAGER)

        def dialog(page):
            page.click("#ideSettings")
            expect(page.locator("#wsDialog")).to_be_visible()

        # What the user does while the closed module is read, and the place where he has to stay.
        actions = {
            "typing": (lambda page: page.keyboard.type("абвгд"), FILLING, 1),
            "cursor": (lambda page: page.keyboard.press("ArrowDown"), FILLING, 2),
            "jump": (lambda page: page.evaluate("jumpLine(301)"), FILLING, 301),
            "tab": (other, MANAGER, 1),
            "tab list": (lambda page: page.click("#tabListButton"), FILLING, 1),
            "tree": (lambda page: page.fill("#filter", "Валюты"), FILLING, 1),
            "comparison": (comparison, FILLING, 1),
            "dialog": (dialog, FILLING, 1),
        }
        url = self.enterContext(self.reader_url())
        for name, (act, path, line) in actions.items():
            with self.subTest(name), self.page_at(url) as page:
                if name == "comparison":
                    page.click("#perspective button[value=git]")
                open_module(page, MANAGER)
                open_module(page, COMMON)
                self.jump(page, 101)
                open_module(page, FILLING)
                page.evaluate("editor.focus()")
                self.close(page, COMMON)
                held = self.hold(page)
                # The second press waits for the first one and is dropped with it.
                page.keyboard.press(BACK)
                page.keyboard.press(BACK)
                reading = self.held(page, held)
                act(page)
                self.finish(page, reading)
                page.unroute(READING)
                page.wait_for_timeout(500)
                self.at(page, path, line)
                self.assertFalse(page.evaluate("path => tabs.some(t => t.path === path)", COMMON))
                if name == "typing":
                    self.assertEqual(page.evaluate("editor.getModel().getLineContent(1).slice(0, 5)"), "абвгд")
                if name == "comparison":
                    expect(page.locator("#gitDiff")).to_be_visible()
                if name == "jump":
                    # The jump made during the reading is remembered.
                    self.back(page, FILLING, 1)
                    self.back(page, COMMON, 101)

    def test_opening_module_does_not_take_the_focus(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            open_module(page, FILLING)
            self.close(page, COMMON)
            held = self.hold(page)
            page.keyboard.press(BACK)
            self.held(page, held).continue_()
            # The tab is on the screen already and reads its text.
            reading = self.held(page, held)
            page.wait_for_function("path => active.path === path", arg=COMMON)
            page.fill("#filter", "Валюты")
            reading.continue_()
            self.at(page, COMMON, 101)
            page.wait_for_timeout(100)
            self.assertEqual(page.evaluate("document.activeElement.id"), "filter")

    def test_discarded_edits_do_not_move_the_places(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            self.jump(page, 201)
            page.evaluate("""() => editor.executeEdits("test", [{range: new monaco.Range(1, 1, 1, 1), text: "//\\n".repeat(60)}])""")
            open_module(page, FILLING)
            self.close(page, COMMON)
            self.back(page, COMMON, 201)
            self.back(page, COMMON, 101)

    def test_change_outside_the_editor_moves_the_places(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            page.keyboard.press("ArrowDown")
            self.jump(page, 301)
            self.jump(page, 401)
            page.evaluate("active.model.setValue('//\\n'.repeat(41) + active.model.getValue())")
            self.back(page, COMMON, 342)
            # The line 102 is the same in every method, so the number stays.
            self.back(page, COMMON, 102)

    def test_quick_return_to_a_tab_is_not_an_error(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            page.wait_for_function("editor.saveViewState().contributionsState['editor.contrib.wordHighlighter']")
            # The restored cursor starts the highlighting of the word, and the restored highlighting cancels it.
            page.evaluate("""() => {
                const view = editor.saveViewState();
                editor.setPosition({lineNumber: 1, column: 1});
                editor.restoreViewState(view);
            }""")
            page.wait_for_timeout(500)  # The session checks the errors of the page.

    def test_return_to_the_same_tab_is_not_a_new_place(self):
        with self.session() as page:
            page.click("#perspective button[value=git]")
            open_module(page, COMMON)
            self.jump(page, 101)
            self.jump(page, 301)
            page.locator("#tabs .tab.active").click()
            self.at(page, COMMON, 301)
            self.back(page, COMMON, 101)
            self.forward(page, COMMON, 301)
            # From the comparison "back" returns to the code that it covers.
            page.click("#gitDiffTab")
            expect(page.locator("#gitDiff")).to_be_visible()
            page.keyboard.press(BACK)
            expect(page.locator("#gitDiff")).to_be_hidden()
            self.at(page, COMMON, 301)
            self.back(page, COMMON, 101)

    def test_held_key_makes_one_step(self):
        with self.session() as page:
            open_module(page, COMMON)
            for line in (101, 201, 301, 401):
                self.jump(page, line)
            modifier, key = BACK.split("+")
            page.keyboard.down(modifier)
            for _ in range(3):
                page.keyboard.down(key)
            page.keyboard.up(key)
            page.keyboard.up(modifier)
            page.wait_for_timeout(300)
            self.at(page, COMMON, 301)

    def test_list_of_tabs_is_closed(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            self.jump(page, 301)
            page.click("#tabListButton")
            expect(page.locator("#tabList")).to_be_visible()
            self.back(page, COMMON, 101)
            expect(page.locator("#tabList")).to_be_hidden()

    def test_works_inside_the_editor_of_a_schema(self):
        configuration = self.root / "Configuration.xml"
        configuration.write_text(configuration.read_text("utf-8").replace(
            "</ChildObjects>", "<CommonTemplate>Схема</CommonTemplate></ChildObjects>"), "utf-8")
        write(self.root, "CommonTemplates/Схема.xml", descriptor(
            "CommonTemplate", "Схема", "", "<TemplateType>DataCompositionSchema</TemplateType>"))
        write(self.root, "CommonTemplates/Схема/Ext/Template.xml",
              '<DataCompositionSchema xmlns="http://v8.1c.ru/8.1/data-composition-system/schema"/>')
        press = """el => {
            const event = new MouseEvent("mouseup", {button: 3, bubbles: true, cancelable: true});
            el.dispatchEvent(event);
            return event.defaultPrevented;
        }"""

        def schema(page):
            page.evaluate("path => window.openReference(path)", "CommonTemplates/Схема.xml")
            page.wait_for_function("active?.mode === 'dcs' && active.ready && active.dcsFrame.contentDocument.body?.innerText")
            return page.frame_locator("#dcs iframe").locator("body")

        with self.session() as page:
            self.settings(page, {"dbgStep": "Alt+F8"})
            open_module(page, COMMON)
            self.jump(page, 101)
            body = schema(page)
            # A released Alt does not open the menu of the window.
            body.evaluate("""el => {
                el.tabIndex = 0;
                el.focus();
                el.ownerDocument.defaultView.addEventListener("keyup", e => {
                    if (e.key === "Alt") el.dataset.prevented = e.defaultPrevented;
                });
            }""")
            page.keyboard.press("Alt+F8")
            expect(body).to_have_attribute("data-prevented", "true")
            self.assertTrue(body.evaluate(press))
            self.at(page, COMMON, 101)
            # Typing in the schema is also a reason to stay.
            body = schema(page)
            self.close(page, COMMON)
            held = self.hold(page)
            body.evaluate(press)
            reading = self.held(page, held)
            body.evaluate("el => el.dispatchEvent(new Event('input', {bubbles: true}))")
            self.finish(page, reading)
            page.unroute(READING)
            page.wait_for_timeout(500)
            self.assertEqual(page.evaluate("active.mode"), "dcs")

    def test_chosen_key_wins_over_the_default(self):
        """The settings come from another system, where this combination was free."""
        keys = "[ideSettings.key('dbgStep'), ideSettings.key('codeBack'), ideSettings.key('codeForward')]"
        with self.session() as page:
            self.settings(page, {"dbgStep": DEFAULTS[0]})
            self.assertEqual(page.evaluate(keys), [DEFAULTS[0], "", DEFAULTS[1]])
            # Saving does not take the default key away from the other system.
            page.click("#ideSettings")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            saved = page.request.get(page.url.rstrip("/") + "/api/ide-settings").json()["bindings"]
            self.assertEqual(saved["dbgStep"], DEFAULTS[0])
            self.assertNotIn("codeBack", saved)
            self.settings(page, {})
            self.assertEqual(page.evaluate(keys)[1:], list(DEFAULTS))

    def test_returns_from_a_card(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            open_module(page, FILLING)
            page.evaluate("path => window.openReference(path)", f"Documents/{DOCUMENT}.xml")
            page.wait_for_function("active?.mode === 'object' && active.ready")
            self.back(page, FILLING, 1)
            self.back(page, COMMON, 101)

    def test_side_buttons_of_the_mouse(self):
        press = """button => {
            const event = new MouseEvent("mouseup", {button, bubbles: true, cancelable: true});
            document.querySelector("#editor").dispatchEvent(event);
            return event.defaultPrevented;
        }"""
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            self.jump(page, 301)
            self.assertTrue(page.evaluate(press, 3))
            self.at(page, COMMON, 101)
            self.assertTrue(page.evaluate(press, 4))
            self.at(page, COMMON, 301)
            self.assertFalse(page.evaluate(press, 0))
            # A dialog keeps the code behind it in place, and the page is not left.
            page.click("#ideSettings")
            self.assertTrue(page.evaluate(press, 3))
            page.wait_for_timeout(300)
            self.at(page, COMMON, 301)

    def test_history_is_limited(self):
        with self.session() as page:
            open_module(page, COMMON)
            count = "editor.getModel().getAllDecorations().filter(d => d.range.isEmpty()).length"
            before = page.evaluate(count)
            page.evaluate("() => { for (let i = 0; i < 70; i++) jumpLine(i % 2 ? 100 + i : 400 - i); }")
            self.at(page, COMMON, 169)
            for _ in range(80):
                page.keyboard.press(BACK)
            # 50 places: the jumps with the numbers from 20 to 69.
            self.at(page, COMMON, 380)
            page.wait_for_timeout(300)
            self.at(page, COMMON, 380)
            # The dropped places leave no marks in the text.
            self.assertLessEqual(page.evaluate(count), before + 50)
            self.jump(page, 101)
            self.assertLessEqual(page.evaluate(count), before + 2)

    def test_each_project_has_its_own_history(self):
        def add(page, kind, folder, owner=""):
            """Connect the project and return the prefix of its paths."""
            known = page.evaluate("() => projects.nodes.map(p => p.cfg.path)")
            page.evaluate("body => projects.post(body)", dict(op="project", kind=kind, path=str(folder), owner=owner))
            page.reload()
            page.wait_for_function("count => projects.nodes.length > count", arg=len(known))
            path = page.evaluate("known => projects.nodes.map(p => p.cfg.path).find(p => !known.includes(p))", known)
            return path[:-len("Configuration.xml")]

        second, addon = self.folder / "second", self.folder / "addon"
        for root, name, properties in ((second, "Вторая", ""), (addon, "Дополнение", "<ConfigurationExtensionPurpose>"
                                       "Customization</ConfigurationExtensionPurpose><NamePrefix>Доп_</NamePrefix>")):
            write(root, "Configuration.xml", descriptor("Configuration", name,
                                                        "<CommonModule>Модуль</CommonModule>", properties))
            write(root, "CommonModules/Модуль.xml", descriptor("CommonModule", "Модуль", "", "<Server>true</Server>"))
            write(root, "CommonModules/Модуль/Ext/Module.bsl", "".join(method(f"Метод{n}") for n in range(60)))
        def show(path):
            """Several projects start without an open tab."""
            page.evaluate("path => window.openReference(path)", path)
            page.wait_for_function("path => active?.ready && active.path === path && editor.getModel() === active.model", arg=path)

        with self.session() as page:
            other = add(page, "configuration", second) + "CommonModules/Модуль/Ext/Module.bsl"
            extension = add(page, "extension", addon, "main") + "CommonModules/Модуль/Ext/Module.bsl"
            show(COMMON)
            self.jump(page, 101)
            show(other)
            self.jump(page, 201)
            # Back stays inside the second configuration.
            self.back(page, other, 1)
            self.stays(page, BACK, other, 1)
            show(extension)
            self.jump(page, 51)
            self.back(page, extension, 1)
            # An extension and its configuration have one history.
            self.back(page, COMMON, 101)

    def test_keys_of_the_configurator_can_be_assigned(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.jump(page, 101)
            self.jump(page, 301)
            page.click("#ideSettings")
            error = page.locator("#wsError")
            for command, key, shown in (("dbgIn", "Alt+Shift+ArrowLeft", "Alt+Shift+Left"),
                                        ("codeBack", "Control+Minus", "Ctrl+-"),
                                        ("codeForward", "Control+Shift+Minus", "Ctrl+Shift+-")):
                page.click(f'[data-binding="{command}"]')
                page.keyboard.press(key)
                expect(page.locator(f'[data-binding="{command}"]')).to_have_text(shown)
            page.click('[data-binding="dbgStep"]')
            page.keyboard.press("Control+ArrowLeft")
            expect(error).to_contain_text("Стрелки влево и вправо доступны с Alt")
            page.keyboard.press("Escape")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.evaluate("""() => window.addEventListener("keydown", e => {
                if (e.code === "Minus") setTimeout(() => { window.minus = e.defaultPrevented; });
            }, true)""")
            page.keyboard.press("Control+Minus")
            self.at(page, COMMON, 101)
            # The window does not get the key and keeps its size.
            page.wait_for_function("window.minus === true")
            page.keyboard.press("Control+Shift+Minus")
            self.at(page, COMMON, 301)
            saved = page.request.get(page.url.rstrip("/") + "/api/ide-settings").json()["bindings"]
            self.assertEqual(saved["dbgIn"], "Alt+Shift+ArrowLeft")

    def test_default_keys_belong_to_the_system(self):
        with self.session() as page:
            self.assertEqual(page.evaluate("[ideSettings.key('codeBack'), ideSettings.key('codeForward')]"), list(DEFAULTS))
            page.click("#ideSettings")
            page.click('[data-section="transfer"]')
            page.evaluate("window.showSaveFilePicker = undefined")
            with page.expect_download() as download:
                page.click("#settingsExport")
            with open(download.value.path(), encoding="utf-8") as file:
                exported = json.load(file)["bindings"]
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            saved = page.request.get(page.url.rstrip("/") + "/api/ide-settings").json()["bindings"]
            for keys in (exported, saved):
                self.assertEqual(keys["debug"], "F5")
                self.assertFalse({"codeBack", "codeForward"} & set(keys))

    def test_release_of_alt_does_not_open_the_menu(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("""() => { window.alt = []; window.addEventListener("keyup", e => {
                if (e.key === "Alt") setTimeout(() => alt.push(e.defaultPrevented)); }, true); }""")
            page.click("#ideSettings")
            page.click('[data-binding="dbgStep"]')
            page.keyboard.press("Alt+F8")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.keyboard.press("Alt")
            page.keyboard.press("Alt+F8")
            page.keyboard.press("Alt")
            page.wait_for_function("alt.length === 4")
            self.assertEqual(page.evaluate("alt"), [True, False, True, False])


if __name__ == "__main__":
    unittest.main()
