"""Back and forward through the places in the code that the user left."""

import json
import sys
import unittest

from test_module_panel import Browser, COMMON, DOCUMENT, MANAGER, descriptor, expect, open_module, write

FILLING = "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
MAC = sys.platform == "darwin"
BACK, FORWARD = ("Control+Minus", "Control+Shift+Minus") if MAC else ("Alt+ArrowLeft", "Alt+ArrowRight")
DEFAULTS = ("Ctrl+Minus", "Ctrl+Shift+Minus") if MAC else ("Alt+ArrowLeft", "Alt+ArrowRight")
CALL = 402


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
