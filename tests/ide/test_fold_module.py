"""Folding of a module: all of it or the block at the cursor, with keys and from the context menu."""

import sys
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
# Three nested regions with a method and a condition inside.
NESTED = """#Область Первая
#Область Вторая
#Область Третья
Процедура Проба()
    Если Истина Тогда
        Сообщить(1);
    КонецЕсли;
КонецПроцедуры
#КонецОбласти
#КонецОбласти
#КонецОбласти
"""
# The visible parts of this text after each step: the condition, the method and the three regions are folded.
# The editor does not report the last empty line when nothing else of its part is visible.
STEPS = [[[1, 12]], [[1, 5], [7, 12]], [[1, 4], [8, 12]], [[1, 3], [10, 12]], [[1, 2], [11, 12]], [[1, 1]]]
MAC = sys.platform == "darwin"
# The keys of the editor itself.
FOLD_ONE = "Meta+Alt+BracketLeft" if MAC else "Control+Shift+BracketLeft"
UNFOLD_ONE = "Meta+Alt+BracketRight" if MAC else "Control+Shift+BracketRight"
ONE_KEYS = ("⌥⌘[", "⌥⌘]") if MAC else ("Ctrl+Shift+[", "Ctrl+Shift+]")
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

    def cursor_line(self, page):
        return page.evaluate("editor.getPosition().lineNumber")

    def press(self, page, key, visible, line):
        page.keyboard.press(key)
        self.lines(page, visible)
        self.assertEqual(self.cursor_line(page), line)

    def point(self, page, line, gutter=False):
        """The point of a line in the text or on its number."""
        return page.evaluate("""([line, gutter]) => {
            const box = editor.getDomNode().getBoundingClientRect(), layout = editor.getLayoutInfo();
            const at = editor.getScrolledVisiblePosition({lineNumber: line, column: 1});
            return {x: box.x + (gutter ? layout.lineNumbersLeft + layout.lineNumbersWidth / 2 : at.left + 40),
                y: box.y + at.top + at.height / 2};
        }""", [line, gutter])

    def item(self, page, name):
        return page.locator(".monaco-menu .action-menu-item").filter(has_text=name)

    def open_menu(self, page, line, gutter=False):
        point = self.point(page, line, gutter)
        page.mouse.click(point["x"], point["y"], button="right")
        expect(self.item(page, "Сворачивание")).to_be_visible()
        # The menu ignores the mouse for a moment after it appears.
        page.wait_for_timeout(200)

    def submenu(self, page, keys):
        names = ("Свернуть", "Развернуть", "Свернуть всё", "Развернуть всё")
        expect(page.locator(".monaco-submenu .action-menu-item")).to_have_text(
            [name + key for name, key in zip(names, keys)])

    def choose(self, page, line, name, gutter=False):
        self.open_menu(page, line, gutter)
        self.item(page, "Сворачивание").click()
        page.wait_for_timeout(200)
        page.locator(".monaco-submenu .action-menu-item").filter(
            has=page.get_by_text(name, exact=True)).click()
        expect(page.locator(".monaco-menu")).to_have_count(0)

    def test_folds_and_unfolds_block_by_block(self):
        write(self.root, COMMON, NESTED)
        with self.session() as page:
            open_module(page, COMMON)
            self.cursor(page, 6)
            self.lines(page, STEPS[0])
            for visible, line in zip(STEPS[1:], (5, 4, 3, 2, 1)):
                self.press(page, FOLD_ONE, visible, line)
            # Nothing is left to fold.
            page.keyboard.press(FOLD_ONE)
            page.wait_for_timeout(300)
            self.lines(page, STEPS[-1])
            # One level at a time, the folds inside stay.
            for line in range(1, 6):
                self.cursor(page, line)
                self.press(page, UNFOLD_ONE, STEPS[5 - line], line)
            # Three nested regions take three presses.
            self.cursor(page, 3)
            for line in (3, 2, 1):
                self.press(page, FOLD_ONE, STEPS[6 - line], line)

    def test_closing_lines_belong_to_their_blocks(self):
        write(self.root, COMMON, NESTED)
        with self.session() as page:
            open_module(page, COMMON)
            # The cursor stays on the closing line until a region hides it.
            self.cursor(page, 7)
            self.press(page, FOLD_ONE, STEPS[1], 7)
            self.press(page, UNFOLD_ONE, STEPS[0], 7)
            self.press(page, FOLD_ONE, STEPS[1], 7)
            self.press(page, FOLD_ONE, STEPS[2], 4)
            self.press(page, UNFOLD_ONE, STEPS[1], 4)
            self.cursor(page, 8)
            self.press(page, FOLD_ONE, STEPS[2], 8)
            self.press(page, UNFOLD_ONE, STEPS[1], 8)
            # The last line of a region is part of its fold.
            self.cursor(page, 9)
            self.press(page, FOLD_ONE, STEPS[3], 3)
            # A comment at the left edge ends the fold, the closing line still means this condition.
            page.evaluate("text => editor.getModel().setValue(text)",
                          NESTED.replace("    КонецЕсли;", "// Сообщить(0);\n    КонецЕсли;"))
            self.lines(page, [[1, 13]])
            page.wait_for_timeout(600)
            self.cursor(page, 8)
            self.press(page, FOLD_ONE, [[1, 5], [7, 13]], 8)

    def test_context_menu(self):
        write(self.root, COMMON, NESTED)
        keys = (*ONE_KEYS, "Ctrl+Num -", "Ctrl+Num +")
        with self.session() as page:
            open_module(page, COMMON)
            # Modules of configurations on support are read-only.
            page.evaluate("editor.updateOptions({readOnly: true, domReadOnly: true})")
            self.open_menu(page, 6)
            self.item(page, "Сворачивание").hover()
            self.submenu(page, keys)
            page.keyboard.press("Escape")
            page.keyboard.press("Escape")
            expect(page.locator(".monaco-menu")).to_have_count(0)
            self.choose(page, 6, "Свернуть")
            self.lines(page, STEPS[1])
            self.choose(page, 5, "Развернуть")
            self.lines(page, STEPS[0])
            # A click on a line number moves the cursor to the line.
            self.choose(page, 7, "Свернуть", gutter=True)
            self.lines(page, STEPS[1])
            self.assertEqual(self.cursor_line(page), 7)
            self.choose(page, 1, "Свернуть всё", gutter=True)
            self.lines(page, STEPS[-1])
            self.choose(page, 1, "Развернуть всё")
            self.lines(page, STEPS[0])
            # The same menu from the keyboard.
            self.cursor(page, 8)
            page.keyboard.press("Shift+F10")
            focused = page.locator(".monaco-menu .action-item.focused")
            for _ in range(30):
                page.keyboard.press("ArrowDown")
                if "Сворачивание" in focused.text_content():
                    break
            page.keyboard.press("ArrowRight")
            self.submenu(page, keys)
            page.keyboard.press("Enter")
            self.lines(page, STEPS[2])
            # Other languages have no submenu.
            page.evaluate("monaco.editor.setModelLanguage(editor.getModel(), 'xml')")
            point = self.point(page, 1)
            page.mouse.click(point["x"], point["y"], button="right")
            expect(page.locator(".monaco-menu")).to_be_visible()
            expect(self.item(page, "Сворачивание")).to_have_count(0)

    def test_assigned_keys_fold_a_block_and_are_in_the_menu(self):
        write(self.root, COMMON, NESTED)
        with self.session() as page:
            open_module(page, COMMON)
            expect(self.assign(page, "fold", "Control+Alt+KeyJ")).to_have_text("Ctrl+Alt+J")
            self.assign(page, "unfold", "Control+Alt+KeyU")
            self.assign(page, "foldAll", "Backspace")
            self.save(page)
            self.cursor(page, 7)
            self.press(page, "Control+Alt+KeyJ", STEPS[1], 7)
            self.press(page, "Control+Alt+KeyU", STEPS[0], 7)
            self.open_menu(page, 7)
            self.item(page, "Сворачивание").hover()
            # Without an assigned key the menu shows the chord of the editor.
            self.submenu(page, ("Ctrl+Alt+J", "Ctrl+Alt+U", "⌘K ⌘0" if MAC else "Ctrl+K Ctrl+0", "Ctrl+Num +"))
            # A tree command may have the same combination as a command of the editor.
            shared = {"bindings": {"fold": "Ctrl+Alt+J", "treeSort": "Ctrl+Alt+J"}, "profiles": [], "selected": 0}
            self.assertEqual(self.settings(page, shared).status, 200)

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
