"""Indentation and the block commands in the BSL editor."""

from test_module_panel import Browser, COMMON, descriptor, expect, open_module, write

FORMAT = "Alt+Shift+KeyF"
TEXT = "editor.getModel().getValue(monaco.editor.EndOfLinePreference.LF)"
MODULE = """Процедура Проба()
  Если А Тогда // КонецЕсли
    Б();
  КонецЕсли;
КонецПроцедуры
"""


class Indents(Browser):
    def setUp(self):
        super().setUp()
        write(self.root, COMMON, MODULE)

    def draft(self, page, text):
        page.evaluate("""text => {
            const model = editor.getModel();
            model.setValue(text);
            editor.setPosition(model.getFullModelRange().getEndPosition());
            editor.focus();
        }""", text)

    def select(self, page, first, end):
        page.evaluate("""([first, end]) => {
            editor.setSelection(new monaco.Selection(first, 1, end, 1));
            editor.focus();
        }""", [first, end])

    def test_enter(self):
        with self.session() as page:
            open_module(page, COMMON)
            # Enter accepts an open suggestion instead of starting a new line.
            page.evaluate("editor.updateOptions({quickSuggestions: false})")
            for code in ("Если А Тогда // Б", "ИначеЕсли Б Тогда", "Иначе", "Пока А Цикл", "Попытка",
                         "Исключение", "Процедура А()", "Функция Б()", "#Область В", "if A then", "else",
                         "elsif B then", "For Each A In B Do", "try", "Except", "Procedure A()", "Function B()",
                         "#Region A", "А(); Если Б Тогда", "Если А\n  И Б Тогда"):
                with self.subTest(code):
                    self.draft(page, "  " + code)
                    page.keyboard.press("Enter")
                    self.assertEqual(page.evaluate(TEXT), "  " + code + "\n    ")
                    self.assertEqual(page.evaluate("editor.getPosition().column"), 5)
            for code in ('А = "Тогда";', "Если А Тогда Б(); КонецЕсли;", "// Тогда", "А.Цикл", '|КонецЕсли";'):
                with self.subTest(code):
                    self.draft(page, code)
                    page.keyboard.press("Enter")
                    self.assertEqual(page.evaluate(TEXT), code + "\n")
            for code in ('  Текст = "Имя ""А""', '  |ГДЕ А = ""Б""'):
                self.draft(page, code + ' конец";')
                page.evaluate("column => editor.setPosition({lineNumber: 1, column})", len(code) + 1)
                page.keyboard.press("Enter")
                self.assertEqual(page.evaluate(TEXT), code + '\n  | конец";')
                self.assertEqual(page.evaluate("editor.getPosition().column"), 4)

    def test_align(self):
        with self.session() as page:
            open_module(page, COMMON)
            for start, end in (("Если А Тогда", "Иначе"), ("Если А Тогда", "ИначеЕсли"),
                               ("Если А Тогда\nЕсли Б Тогда В(); КонецЕсли;", "КонецЕсли"),
                               ("Пока А Цикл", "КонецЦикла"), ("Попытка", "Исключение"),
                               ("Попытка", "КонецПопытки"), ("Процедура А()", "КонецПроцедуры"),
                               ("Функция Б()", "КонецФункции"), ("If A Then", "eLsIf"), ("If A Then", "Else"),
                               ("If A Then", "EndIf"), ("While A Do", "EndDo"), ("Try", "Except"),
                               ("Try", "EndTry"), ("Procedure A()", "EndProcedure"), ("Function A()", "EndFunction"),
                               ("#Область А", "#КонецОбласти"), ("#Region A", "#EndRegion")):
                with self.subTest(end):
                    before = "  " + start + '\n// КонецЕсли\n    |If";\n'
                    self.draft(page, before + "      ")
                    page.keyboard.type(end)
                    self.assertEqual(page.evaluate(TEXT), before + "  " + end)
                    self.assertEqual(page.evaluate("editor.getPosition().column"), len(end) + 3)
            for prefix in ('  |', '  // ', '  А = "', '  А.', '  '):
                self.draft(page, prefix)
                page.keyboard.type("КонецЕсли")
                self.assertEqual(page.evaluate(TEXT), prefix + "КонецЕсли")

    def test_selection_and_undo(self):
        with self.session() as page:
            open_module(page, COMMON)
            original = """Процедура А()
Если А Тогда // Если
Б(); Если В Тогда Г(); КонецЕсли;
Запрос.Текст = "ВЫБРАТЬ
 |  ""Иначе"" // Тогда
|КонецЕсли";
// Иначе
   Иначе
Д();
 КонецЕсли;
   КонецПроцедуры"""
            self.draft(page, original)
            self.select(page, 2, 11)
            expected = "\n".join("  " * level + (row.lstrip() if level else row)
                                 for level, row in zip([0, 1, 2, 2, 0, 0, 0, 1, 2, 1, 0], original.splitlines()))
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), expected)
            version = page.evaluate("active.model.getVersionId()")
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate("active.model.getVersionId()"), version)
            page.keyboard.press("ControlOrMeta+Z")
            self.assertEqual(page.evaluate(TEXT), original)

    def test_scope_and_unfinished_blocks(self):
        with self.session() as page:
            open_module(page, COMMON)
            def answer(key=None):
                if key is not None:
                    page.select_option(".question select", key)
                page.click(".question .yes")
                # ask() resolves from the dialog's close event on the next frame.
                expect(page.locator(".question")).to_have_count(0)

            first = "Процедура А()\nЕсли А Тогда\nКонецПроцедуры\n"
            second = "Function B()\nTry\nA();\nEndFunction\n"
            self.draft(page, first + second)
            self.select(page, 2, 2)
            page.keyboard.press(FORMAT)
            expect(page.locator(".question select")).to_have_value("0")
            page.keyboard.press("Escape")
            expect(page.locator(".question")).to_have_count(0)
            self.assertEqual(page.evaluate(TEXT), first + second)
            page.keyboard.press(FORMAT)
            answer()
            corrected = first.replace("Если", "  Если")
            self.assertEqual(page.evaluate(TEXT), corrected + second)
            self.select(page, 2, 2)
            page.keyboard.press(FORMAT)
            answer("1")
            self.assertEqual(page.evaluate(TEXT), corrected + "Function B()\n  Try\n    A();\nEndFunction\n")
            # The following declaration ends an unfinished method but belongs to the next one.
            self.draft(page, "Процедура А()\nБ();\n    " + second)
            self.select(page, 2, 2)
            page.keyboard.press(FORMAT)
            answer()
            self.assertEqual(page.evaluate(TEXT), "Процедура А()\n  Б();\n    " + second)
            directives = "#Если Сервер Тогда\n #Область А\nА();\n#КонецОбласти\n#Иначе\nБ();\n#КонецЕсли"
            self.draft(page, directives)
            page.keyboard.press(FORMAT)
            answer()
            self.assertEqual(page.evaluate(TEXT), directives.replace("А();", "    А();").replace("Б();", "  Б();"))

    def test_keys_and_menu(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#ideSettings")
            expect(page.locator('[data-binding="formatBlock"]')).to_have_text("Alt+Shift+F")
            for command, key in (("formatBlock", "Control+Alt+KeyJ"), ("togglePipe", "Control+Alt+KeyU")):
                page.click(f'[data-binding="{command}"]')
                page.keyboard.press(key)
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.draft(page, "  А\n|Б\nВ\nГ")
            self.select(page, 1, 4)
            page.keyboard.press("Control+Alt+KeyU")
            self.assertEqual(page.evaluate(TEXT), "  |А\n|Б\n|В\nГ")
            page.keyboard.press("Control+Alt+KeyU")
            self.assertEqual(page.evaluate(TEXT), "  А\nБ\nВ\nГ")
            page.keyboard.press("Control+Alt+KeyJ")
            self.assertEqual(page.evaluate(TEXT), "А\nБ\nВ\nГ")
            page.keyboard.press("Shift+F10")
            menu = page.locator(".monaco-menu .action-menu-item")
            expect(menu.filter(has_text="Форматировать")).to_have_text("ФорматироватьCtrl+Alt+J")
            expect(menu.filter(has_text="Добавить/убрать перенос")).to_have_text("Добавить/убрать перенос строкиCtrl+Alt+U")
            page.keyboard.press("Escape")
            self.select(page, 2, 2)
            page.keyboard.press("Control+Alt+KeyU")
            self.assertEqual(page.evaluate(TEXT), "А\n|Б\nВ\nГ")
            page.keyboard.press("ControlOrMeta+Z")
            page.evaluate("editor.updateOptions({readOnly: true, domReadOnly: true})")
            self.select(page, 2, 2)
            page.keyboard.press("Control+Alt+KeyU")
            self.assertEqual(page.evaluate(TEXT), "А\nБ\nВ\nГ")

    def test_tabs_in_external_project(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение",
              "<CommonModule>Проверка</CommonModule>", "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        write(addon, "CommonModules/Проверка.xml", descriptor("CommonModule", "Проверка", ""))
        path = "CommonModules/Проверка/Ext/Module.bsl"
        write(addon, path, MODULE.replace("  ", "\t"))
        with self.session() as page:
            page.evaluate("""async path => {
                await projects.post({op: "project", path, kind: "extension", label: "Дополнение", owner: "main"});
                $("wsRefresh").click();
            }""", str(addon))
            key = page.wait_for_function("projects.nodes.find(n => n.project.label === 'Дополнение')?.workspaceId")
            open_module(page, f"@{key.json_value()}/{path}")
            self.draft(page, "\tЕсли А Тогда")
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate(TEXT), "\tЕсли А Тогда\n\t\t")
            self.draft(page, "Попытка\nА();\nКонецПопытки;\n")
            self.select(page, 1, 4)
            page.keyboard.press(FORMAT)
            page.click("#save")
            page.wait_for_function("!active.dirty && !active.saving")
            self.assertEqual((addon / path).read_text("utf-8-sig"), "Попытка\n\tА();\nКонецПопытки;\n")
            self.assertFalse((addon / ".metadata").exists())

    def test_long_module(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.draft(page, "If A Then\nB();\nElse\nC();\nEndIf;\n" * 4000)
            self.select(page, 1, 20001)
            elapsed = page.evaluate("""async () => {
                const start = performance.now();
                await editor.getAction("one-c.formatBlock").run();
                return performance.now() - start;
            }""")
            self.assertEqual(page.evaluate("editor.getModel().getLineContent(19999)"), "  C();")
            print("Format 20000 lines, ms:", elapsed)
            self.assertLess(elapsed, 500)
