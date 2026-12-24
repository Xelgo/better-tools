"""The whole module is folded and unfolded with the minus and plus of the numeric pad."""

import unittest

from test_module_panel import Browser, COMMON, MANAGER, expect, open_module, write

MODULE = """#Область Расчёты
Процедура Первая() Экспорт
    Если Истина Тогда
        Если Ложь Тогда
            Сообщить(1);
        КонецЕсли;
    КонецЕсли;
КонецПроцедуры
#КонецОбласти

Процедура Вторая()
    Сообщить(2);
КонецПроцедуры
"""
FOLD, UNFOLD = "Control+NumpadSubtract", "Control+NumpadAdd"
# First and last lines of the visible parts of the text.
VISIBLE = """() => editor.getVisibleRanges().map(r => [r.startLineNumber, r.endLineNumber])"""
ALL = [[1, 14]]
# The last line of a block is part of the fold only for a region.
FOLDED = [[1, 1], [10, 11], [13, 14]]


class FoldModule(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, COMMON, MODULE)

    def lines(self, page, expected):
        page.wait_for_function(f"expected => JSON.stringify(({VISIBLE})()) === JSON.stringify(expected)", arg=expected)

    def cursor(self, page, line):
        page.evaluate("line => { editor.setPosition({lineNumber: line, column: 1}); editor.focus(); }", line)

    def settings(self, page, data=None):
        url = page.url.rstrip("/") + "/api/ide-settings"
        if data is None:
            return page.request.get(url).json()
        return page.request.post(url, data={"settings": data}, headers={
            "Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})

    def assign(self, page, command, key):
        if not page.locator("#wsDialog").is_visible():
            page.click("#ideSettings")
        button = page.locator(f'[data-binding="{command}"]')
        button.click()
        page.keyboard.press(key)
        return button

    def save(self, page):
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()

    def test_folds_and_unfolds_the_module(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.cursor(page, 5)
            self.lines(page, ALL)
            page.keyboard.press(FOLD)
            self.lines(page, FOLDED)
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 1)
            # The folds inside a fold are closed too.
            page.evaluate("editor.getAction('editor.unfold').run()")
            self.lines(page, [[1, 2], [8, 11], [13, 14]])
            page.keyboard.press(FOLD)
            self.lines(page, FOLDED)
            # Other work with the module opens nothing.
            open_module(page, MANAGER)
            open_module(page, COMMON)
            self.lines(page, FOLDED)
            self.cursor(page, 14)
            page.keyboard.type("// Конец")
            page.wait_for_timeout(600)
            self.lines(page, FOLDED)
            page.keyboard.press(UNFOLD)
            self.lines(page, ALL)

    def test_long_module_is_folded_completely(self):
        block = """Процедура Проба{}()
    Если Истина Тогда
        Сообщить(1);
    КонецЕсли;
КонецПроцедуры
"""
        write(self.root, COMMON, "".join(map(block.format, range(3000))))
        with self.session() as page:
            open_module(page, COMMON)
            self.cursor(page, 1)
            page.keyboard.press(FOLD)
            page.wait_for_function("editor.getVisibleRanges()[1]?.startLineNumber === 5")
            # 6000 regions, more than the editor counts by default.
            page.evaluate("""() => { editor.setPosition({lineNumber: 14996, column: 1});
                editor.revealLineInCenter(14996, 1);
                return editor.getAction("editor.unfold").run(); }""")
            page.wait_for_function("""() => {
                const lines = editor.getVisibleRanges().flatMap(r => [r.startLineNumber, r.endLineNumber]);
                return lines.includes(14997) && !lines.includes(14998);
            }""")

    def test_works_only_in_the_editor(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.cursor(page, 14)
            self.lines(page, ALL)
            page.evaluate("""() => {
                window.handled = [];
                window.addEventListener("keydown", e => e.code.startsWith("Numpad") && handled.push(e.defaultPrevented));
                // The page stops the keys that it handles.
                window.addEventListener("keydown", e => e.code.startsWith("Numpad") &&
                    setTimeout(() => handled.push(e.code + e.defaultPrevented)), true);
            }""")
            page.focus("#filter")
            page.keyboard.press(FOLD)
            page.wait_for_function("handled.length === 2")
            # The window gets the key back, so its own command can run.
            self.assertEqual(page.evaluate("handled"), [False, "NumpadSubtractfalse"])
            self.lines(page, ALL)
            self.cursor(page, 14)
            page.keyboard.press(FOLD)
            self.lines(page, FOLDED)
            page.wait_for_function("handled.length === 3")
            self.assertEqual(page.evaluate("handled[2]"), "NumpadSubtracttrue")

    def test_minus_and_plus_are_recorded(self):
        with self.session() as page:
            open_module(page, COMMON)
            fold = self.assign(page, "foldAll", "Control+Alt+Minus")
            expect(fold).to_have_text("Ctrl+Alt+-")
            # The same signs of the main row and of the numeric pad are different keys.
            unfold = self.assign(page, "unfoldAll", "Control+Equal")
            expect(unfold).to_have_text("Ctrl++")
            step = self.assign(page, "dbgStep", FOLD)
            expect(step).to_have_text("Ctrl+Num -")
            self.assign(page, "dbgIn", "Control+Alt+Minus")
            expect(page.locator("#wsError")).to_have_text('Ctrl+Alt+- уже назначено команде «Свернуть всё в модуле».')
            for key in ("Minus", "Shift+NumpadAdd", "Meta+Minus", "Shift+Meta+Equal"):
                self.assign(page, "dbgIn", key)
                expect(page.locator("#wsError")).to_contain_text("минус либо плюс")
            page.keyboard.press("Escape")
            self.save(page)
            saved = self.settings(page)["bindings"]
            self.assertEqual([saved[name] for name in ("foldAll", "unfoldAll", "dbgStep")],
                             ["Ctrl+Alt+Minus", "Ctrl+Equal", "Ctrl+NumpadSubtract"])
            self.cursor(page, 14)
            page.keyboard.press("Control+Alt+Minus")
            self.lines(page, FOLDED)
            page.keyboard.press("Control+Equal")
            self.lines(page, ALL)

    def test_settings_stay_readable_for_older_versions(self):
        with self.session() as page:
            open_module(page, COMMON)
            # Settings of a version without these commands.
            old = {"bindings": {"dbgStep": "F8"}, "profiles": [], "selected": 0}
            self.assertEqual(self.settings(page, old).status, 200)
            page.reload()
            page.wait_for_function("() => typeof active === 'object' && active?.ready")
            open_module(page, COMMON)
            self.cursor(page, 14)
            page.keyboard.press(FOLD)
            self.lines(page, FOLDED)
            self.assign(page, "dbgStep", "F6")
            self.save(page)
            saved = self.settings(page)["bindings"]
            self.assertEqual(saved["dbgStep"], "F6")
            # Older versions refuse the whole file with an unknown key.
            self.assertFalse({"foldAll", "unfoldAll"} & set(saved))
            # A removed combination is written.
            self.assign(page, "foldAll", "Backspace")
            self.save(page)
            self.assertEqual(self.settings(page)["bindings"]["foldAll"], "")
            for key in ("Minus", "Ctrl+Numpad", "Ctrl+NumpadMultiply"):
                self.assertEqual(self.settings(page, dict(old, bindings={"foldAll": key})).status, 400, key)

    def test_native_menu_gets_the_names_of_electron(self):
        with self.session() as page:
            page.evaluate("window.oneCDebugMenu = {look: value => { if (value.keys) window.menuKeys = value.keys; }}")
            self.assign(page, "dbgStep", "Control+Alt+Minus")
            self.assign(page, "dbgIn", "Alt+NumpadAdd")
            self.save(page)
            keys = page.evaluate("menuKeys")
            self.assertEqual((keys["dbgStep"], keys["dbgIn"]), ("Ctrl+Alt+-", "Alt+numadd"))


if __name__ == "__main__":
    unittest.main()
