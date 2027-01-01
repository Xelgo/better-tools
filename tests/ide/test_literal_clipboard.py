"""Explicit BSL clipboard actions on a disposable Monaco model."""
from test_module_panel import Browser, COMMON, open_module


class LiteralClipboard(Browser):
    def open(self, page):
        open_module(page, COMMON)
        page.evaluate("""() => {
            window.clip = "";
            Object.defineProperty(navigator, "clipboard", {value: {
                readText: async () => window.clip, writeText: async value => { window.clip = value; }
            }});
            window.literal = op => editor.getAction("one-c.literal." + op).run();
            window.selectLiteral = (start, end = start) => {
                const model = editor.getModel();
                editor.setSelection(monaco.Range.fromPositions(model.getPositionAt(start), model.getPositionAt(end)));
            };
        }""")

    def test_edt_shortcuts(self):
        with self.session() as page:
            self.open(page)
            page.evaluate("""() => {
                editor.setValue('""');
                editor.focus();
                selectLiteral(1);
                window.clip = 'abc';
            }""")
            page.keyboard.press("ControlOrMeta+Shift+v")
            self.assertEqual(page.evaluate("editor.getValue()"), '"abc"')
            page.evaluate("() => { selectLiteral(0, 5); window.clip = '' }")
            page.keyboard.press("ControlOrMeta+Shift+c")
            self.assertEqual(page.evaluate("window.clip"), 'abc')
            page.keyboard.press("ControlOrMeta+Shift+x")
            self.assertEqual(page.evaluate("editor.getValue()"), '')
            page.keyboard.press("ControlOrMeta+z")
            self.assertEqual(page.evaluate("editor.getValue()"), '"abc"')

    def test_round_trip(self):
        with self.session() as page:
            self.open(page)
            for eol in ("\n", "\r\n"):
                value = eol.join(['Товар "А"', '', '  Цена  ', '|Код', ''])
                encoded = '"' + eol.join(['Товар ""А""', '|', '|  Цена  ', '||Код', '|']) + '"'
                before = 'Текст = "";'
                page.evaluate("""async ([value, crlf]) => {
                    editor.setValue('Текст = "";');
                    editor.getModel().setEOL(Number(crlf));
                    selectLiteral(9);
                    window.clip = value;
                    await literal("paste");
                }""", [value, eol == "\r\n"])
                expected = 'Текст = ' + encoded + ';'
                self.assertEqual(page.evaluate("editor.getValue()"), expected)
                page.evaluate("end => { selectLiteral(8, end); window.clip = ''; return literal('copy') }", len(expected)-1)
                self.assertEqual(page.evaluate("window.clip"), value)
                page.evaluate("""async () => { window.clip = 'X"Y'; await literal("paste") }""")
                self.assertEqual(page.evaluate("editor.getValue()"), 'Текст = "X""Y";')
                page.evaluate("editor.getModel().undo()")
                self.assertEqual(page.evaluate("editor.getValue()"), expected)
                page.evaluate("end => { selectLiteral(8, end); return literal('cut') }", len(expected)-1)
                self.assertEqual(page.evaluate("window.clip"), value)
                self.assertEqual(page.evaluate("editor.getValue()"), 'Текст = ;')
                page.evaluate("editor.getModel().undo()")
                self.assertEqual(page.evaluate("editor.getValue()"), expected)
                page.evaluate("editor.getModel().undo()")
                self.assertEqual(page.evaluate("editor.getValue()"), before)

    def test_paste_empty_clipboard(self):
        with self.session() as page:
            self.open(page)
            for start, end in ((4, 9), (0, 0)):
                with self.subTest(start=start, end=end):
                    result = page.evaluate("""async ([start, end]) => {
                        editor.setValue('X = "abc";');
                        selectLiteral(start, end);
                        status("");
                        const model = editor.getModel();
                        const version = model.getVersionId();
                        await literal("paste");
                        return [model.getValue(), model.getVersionId() === version,
                                document.querySelector("#status.error")?.textContent];
                    }""", [start, end])
                    self.assertEqual(result, ['X = "abc";', True, "В буфере обмена нет текста."])

    def test_invalid_selection_denied_and_delayed_access(self):
        with self.session() as page:
            self.open(page)
            for code in ('"one" + "two"', '"incomplete', '"one" +', '"one\nnext"', '// "comment"'):
                page.evaluate("""async code => {
                    editor.setValue(code);
                    window.clip = "unchanged";
                    editor.setSelection(editor.getModel().getFullModelRange());
                    for (const op of ["copy", "cut", "paste"]) await literal(op);
                }""", code)
                self.assertEqual(page.evaluate("editor.getValue()").replace("\r\n", "\n"), code)
                self.assertEqual(page.evaluate("window.clip"), "unchanged")
            page.evaluate("""async () => {
                editor.setValue("X = ;");
                selectLiteral(4);
                window.clip = 'a"b';
                await literal("paste");
                selectLiteral(4, 10);
                navigator.clipboard.writeText = async () => { throw Error("denied") };
                await literal("cut");
            }""")
            self.assertEqual(page.evaluate("editor.getValue()"), 'X = "a""b";')
            page.evaluate("""async () => {
                navigator.clipboard.writeText = async () => selectLiteral(0);
                await literal("cut");
            }""")
            self.assertEqual(page.evaluate("editor.getValue()"), 'X = "a""b";')
            self.assertEqual(page.evaluate("editor.getPosition().column"), 1)
