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


# The first and the last hidden line of every fold. A region hides its last line, other blocks show it.
RANGES = {
    "method with directives": ("""&НаСервере
Асинх Функция А(Б,
        В) Экспорт
    Г();
КонецФункции""", [[2, 4]]),
    "branches of a condition": ("""Если А Тогда
    Б();
ИначеЕсли В Тогда
    Г();
    Д();
Иначе
    Е();
КонецЕсли;""", [[1, 7], [3, 5], [6, 7]]),
    "loops and an attempt": ("""Для Каждого А Из Б Цикл
Пока В Цикл
Попытка
Г();
Исключение
Д();
КонецПопытки;
КонецЦикла;
КонецЦикла;""", [[1, 8], [2, 7], [3, 6], [5, 6]]),
    "English in any case": ("""PROCEDURE A()
for each B in C do
if D then
E();
elsif F then
G();
else
H();
endif;
enddo;
while I do
try
J();
except
K();
endtry;
EndDo;
EndProcedure
#Region L
async function M()
N();
endfunction
#EndRegion""", [[1, 17], [2, 9], [3, 8], [5, 6], [7, 8], [11, 16], [12, 15], [14, 15], [19, 23], [20, 21]]),
    "regions and preprocessor conditions": ("""#Если Сервер Тогда
# Область А
#Область Б
Перем В;
#КонецОбласти // Б
#КонецОбласти
#Иначе
ВызватьИсключение Г;
#КонецЕсли""", [[1, 8], [2, 6], [3, 5], [7, 8]]),
    "the indent means nothing": ("""    Процедура А()
Если Б Тогда
// В();
            Г = "ВЫБРАТЬ
|ИЗ Д
|ГДЕ Е";
    КонецЕсли;
  КонецПроцедуры""", [[1, 7], [2, 6], [4, 6]]),
    "words that are not keywords": ("""Если А.Если И Б . Для Тогда // Если
В = "Если ""Пока"" // " + Г["Цикл"]; // КонецЕсли
constructor(ЕслиНет, Для_А, toString);
Д = "
|КонецЕсли;
// КонецЕсли
|""КонецЕсли"" ";
КонецЕсли;""", [[1, 7], [4, 7]]),
    "code after a long string": ("""Пока А("Б
|В") Цикл
Г();
КонецЦикла;""", [[1, 3]]),
    "an open quote is not a long string": ("""Если А Тогда
Б = "В;
КонецЕсли;""", [[1, 2]]),
    "one line": ("""Если А Тогда Б(); КонецЕсли;
Если В Тогда
КонецЕсли;""", []),
    "two blocks on a line": ("""Если А Тогда
Б();
КонецЕсли; Если В Тогда
Г();
КонецЕсли;""", [[1, 2], [3, 4]]),
    "calls": ("""А(Б(1,
2),
3);
В = Г(
Д
);
Е(Ж);""", [[1, 3], [4, 5]]),
    "an open bracket": ("""А(Б;
В();
Г(
Если Д Тогда
Е();
КонецЕсли;
Ж());""", [[4, 5]]),
    "comments": ("""////////
// Имя
////////

// 1
// 2
    // 3
// 4
// 5
Перем А;""", [[5, 9]]),
    "a method without its end": ("""Процедура А()
Если Б Тогда
Процедура В()
Г();
КонецПроцедуры
Процедура Д()
Е();
КонецПроцедуры""", [[3, 4], [6, 7]]),
    "a condition and a loop without the end": ("""Процедура А()
Для Б = 1 По 2 Цикл
Если В Тогда
Г();
КонецЦикла;
Пока Д Цикл
Е();
КонецПроцедуры
Процедура Ж()
З();
КонецПроцедуры""", [[1, 7], [2, 4], [9, 10]]),
    "closing words without a beginning": ("""КонецЕсли;
#КонецОбласти
КонецПроцедуры
Иначе
Процедура А()
КонецЦикла;
Б();
КонецПроцедуры
#Иначе
#КонецЕсли""", [[5, 7]]),
    "a region without its end": ("""#Область А
#Если Клиент Тогда
#Область Б
Перем В;
#КонецЕсли
#КонецОбласти""", [[1, 6], [2, 4]]),
}
# The left edge of 1C code: a comment and a query, and a condition with branches.
LEFT = """Процедура Проба()
    Если Истина Тогда
// Сообщить(0);
        Текст = "
|ВЫБРАТЬ
|   1";
    ИначеЕсли Ложь Тогда
        Сообщить(1);
        Сообщить(2);
    Иначе
        Сообщить(3);
    КонецЕсли;
КонецПроцедуры
"""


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

    def watch_menu(self, page):
        # Первый mouseup только снимает подсветку. Обработчик команды Monaco подключает
        # с задержкой, когда ссылка уже есть в пункте меню.
        page.evaluate("""() => {
            const add = HTMLLIElement.prototype.addEventListener;
            HTMLLIElement.prototype.addEventListener = function(type, ...args) {
                add.call(this, type, ...args);
                if (type !== "mouseup") return;
                const link = this.querySelector(":scope > .action-menu-item");
                if (link) link.dataset.mouseReady = "true";
            };
        }""")

    def submenu(self, page, keys):
        names = ("Свернуть", "Развернуть", "Свернуть всё", "Развернуть всё")
        expect(page.locator(".monaco-submenu .action-menu-item")).to_have_text(
            [name + key for name, key in zip(names, keys)])

    def choose(self, page, line, name, gutter=False):
        self.open_menu(page, line, gutter)
        parent = self.item(page, "Сворачивание")
        expect(parent).to_have_attribute("data-mouse-ready", "true")
        parent.click()
        item = page.locator(".monaco-submenu .action-menu-item").filter(has=page.get_by_text(name, exact=True))
        expect(item).to_have_attribute("data-mouse-ready", "true")
        item.click()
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
            # A comment at the left edge is a part of the condition.
            page.evaluate("text => editor.getModel().setValue(text)",
                          NESTED.replace("    КонецЕсли;", "// Сообщить(0);\n    КонецЕсли;"))
            self.lines(page, [[1, 13]])
            page.wait_for_timeout(600)
            self.cursor(page, 8)
            self.press(page, FOLD_ONE, [[1, 5], [8, 13]], 8)

    def test_ranges(self):
        with self.session() as page:
            for name, (text, expected) in RANGES.items():
                with self.subTest(name):
                    self.assertEqual(page.evaluate("""text => {
                        const model = monaco.editor.createModel(text, "bsl");
                        try {
                            return codeFolding.ranges(model).map(r => [r.start, r.end]).sort((a, b) => a[0] - b[0]);
                        } finally { model.dispose(); }
                    }""", text), expected)

    def test_left_edge_and_branches(self):
        write(self.root, COMMON, LEFT)
        with self.session() as page:
            open_module(page, COMMON)
            self.lines(page, [[1, 14]])
            # The query, the whole condition, the method.
            self.cursor(page, 5)
            self.press(page, FOLD_ONE, [[1, 4], [7, 14]], 4)
            self.press(page, FOLD_ONE, [[1, 2], [12, 14]], 2)
            self.press(page, FOLD_ONE, [[1, 1], [13, 14]], 1)
            page.keyboard.press(UNFOLD)
            self.lines(page, [[1, 14]])
            # A branch goes first.
            self.cursor(page, 8)
            self.press(page, FOLD_ONE, [[1, 7], [10, 14]], 7)
            self.press(page, FOLD_ONE, [[1, 2], [12, 14]], 2)
            page.keyboard.press(UNFOLD)
            self.cursor(page, 11)
            self.press(page, FOLD_ONE, [[1, 10], [12, 14]], 10)
            # The closing line means the whole condition.
            self.cursor(page, 12)
            self.press(page, FOLD_ONE, [[1, 2], [12, 14]], 12)
            self.press(page, UNFOLD_ONE, [[1, 10], [12, 14]], 12)

    def test_folds_survive_typing_and_saving(self):
        write(self.root, COMMON, LEFT + MODULE)
        with self.session() as page:
            open_module(page, COMMON)
            self.cursor(page, 12)
            self.press(page, FOLD_ONE, [[1, 2], [12, 27]], 12)
            # Unfinished code after the fold, a line above it, unfinished code in the next method.
            for line, text, visible in ((12, 'Если А("', [[1, 2], [12, 28]]), (1, "// Проба", [[1, 3], [13, 29]]),
                                        (18, "Пока Б Цикл", [[1, 3], [13, 30]])):
                page.evaluate("""([line, text]) => {
                    editor.setPosition({lineNumber: line, column: 1});
                    editor.trigger("keyboard", "type", {text: text + "\\n"});
                }""", [line, text])
                # The folds are counted again after a delay.
                page.wait_for_timeout(600)
                self.assertEqual(page.evaluate(VISIBLE), visible)
            page.click("#save")
            page.wait_for_function("!active.dirty && !active.saving")
            page.wait_for_timeout(600)
            self.assertEqual(page.evaluate(VISIBLE), [[1, 3], [13, 30]])
            self.assertIn("Пока Б Цикл", (self.root / COMMON).read_text("utf-8-sig"))

    def test_context_menu(self):
        write(self.root, COMMON, NESTED)
        keys = (*ONE_KEYS, "Ctrl+Num -", "Ctrl+Num +")
        with self.session() as page:
            open_module(page, COMMON)
            # Modules of configurations on support are read-only.
            page.evaluate("editor.updateOptions({readOnly: true, domReadOnly: true})")
            self.watch_menu(page)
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
