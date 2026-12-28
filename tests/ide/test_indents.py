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
            # Isolate the newline command. The next test keeps the user's suggestion settings.
            page.evaluate("editor.updateOptions({quickSuggestions: false})")
            for code in ("Если А Тогда // Б", "ИначеЕсли Б Тогда", "Иначе", "Пока А Цикл", "Попытка",
                         "Исключение", "Процедура А()", "Функция Б()", "if A then", "else",
                         "elsif B then", "For Each A In B Do", "try", "Except", "Procedure A()", "Function B()",
                         "А(); Если Б Тогда", "Если А\n      И Б Тогда", "While A\n    And B\n    Do"):
                with self.subTest(code):
                    self.draft(page, "  " + code)
                    page.keyboard.press("Enter")
                    self.assertEqual(page.evaluate(TEXT), "  " + code + "\n    ")
                    self.assertEqual(page.evaluate("editor.getPosition().column"), 5)
            for code in ('А = "Тогда";', "Если А Тогда Б(); КонецЕсли;", "// Тогда", "А.Цикл", '|КонецЕсли";',
                         "#Область В", "#Region A", "#Если Сервер Тогда", "#Иначе", "#КонецЕсли"):
                with self.subTest(code):
                    self.draft(page, "  " + code)
                    page.keyboard.press("Enter")
                    self.assertEqual(page.evaluate(TEXT), "  " + code + "\n  ")
            for code in ('  Текст = "Имя ""А""', '  |ГДЕ А = ""Б""'):
                self.draft(page, code + ' конец";')
                page.evaluate("column => editor.setPosition({lineNumber: 1, column})", len(code) + 1)
                page.keyboard.press("Enter")
                self.assertEqual(page.evaluate(TEXT), code + '\n  | конец";')
                self.assertEqual(page.evaluate("editor.getPosition().column"), 4)

    def keyword_analyzer(self, held=None, requests=None):
        def analyzer(route):
            data = route.request.post_data_json
            action = data["action"]
            if action == "status":
                return route.fulfill(json=dict(state="ready"))
            if action == "completion":
                if requests is not None:
                    requests.append(data["text"])
                if held is not None and data["text"] == "Если Истина т":
                    return held.append(route)
                return route.fulfill(json=dict(result=[dict(label="Тогда", kind=14, insertTextFormat=2)]))
            route.fulfill(json={})
        return "**/api/bsl", analyzer

    def keyword_hint(self, page):
        open_module(page, COMMON)
        expect(page.locator("#bslStatus")).to_have_attribute("data-state", "ready")
        return page.locator("#editor .suggest-widget.visible .monaco-list-row.focused .label-name")

    def test_enter_with_analyzer_keyword(self):
        with self.session(route=self.keyword_analyzer()) as page:
            hint = self.keyword_hint(page)
            for word, end in (("тогда", ""), ("Тогда", "\n  ")):
                self.draft(page, "Если Истина ")
                page.keyboard.type(word)
                expect(hint).to_have_text("Тогда")
                page.keyboard.press("Enter")
                self.assertEqual(page.evaluate(TEXT), "Если Истина Тогда" + end)

    def test_keyword_typed_before_analyzer_reply(self):
        held, requests = [], []
        with self.session(route=self.keyword_analyzer(held, requests)) as page:
            hint = self.keyword_hint(page)
            self.draft(page, "Если Истина ")
            with page.expect_request(lambda r: r.url.endswith("/api/bsl") and
                                     r.post_data_json.get("action") == "completion"):
                page.keyboard.type("т")
            page.keyboard.type("огда")
            self.assertEqual(page.evaluate(TEXT), "Если Истина тогда")
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))
            self.assertEqual(len(held), 1)
            held[0].fulfill(json=dict(result=[dict(label="ТогдаСтарое", kind=14)]))
            expect(hint).to_have_text("Тогда")
            self.assertEqual(requests, ["Если Истина т", "Если Истина тогда"])
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate(TEXT), "Если Истина Тогда")

    def test_enter_with_suggestions(self):
        with self.session() as page:
            open_module(page, COMMON)
            popup = page.locator("#editor .suggest-widget.visible")
            self.draft(page, "  Если А\n      И Б\n      И В\n      И Г ")
            page.keyboard.type("Тог")
            page.keyboard.press("Control+Space")
            expect(popup.locator(".monaco-list-row.focused")).to_contain_text("Тогда")
            page.keyboard.press("Enter")
            condition = "  Если А\n      И Б\n      И В\n      И Г Тогда"
            self.assertEqual(page.evaluate(TEXT), condition)
            expect(popup).to_have_count(0)
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate(TEXT), condition + "\n    ")
            self.draft(page, "Если Истина ")
            page.keyboard.type("Тогда")
            expect(popup.locator(".monaco-list-row.focused .label-name")).to_have_text("Тогда")
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate(TEXT), "Если Истина Тогда\n  ")
            self.draft(page, "  Пока А ")
            page.keyboard.type("Цикл")
            page.keyboard.press("Control+Space")
            expect(popup).to_be_visible()
            page.keyboard.press("Escape")
            expect(popup).to_have_count(0)
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate(TEXT), "  Пока А Цикл\n    ")

    def test_align(self):
        with self.session() as page:
            open_module(page, COMMON)
            for start, end in (("Если А Тогда", "Иначе"), ("Если А Тогда", "ИначеЕсли"),
                               ("Если А Тогда\nЕсли Б Тогда В(); КонецЕсли;", "КонецЕсли"),
                               ("Пока А Цикл", "КонецЦикла"), ("Попытка", "Исключение"),
                               ("Попытка", "КонецПопытки"), ("Процедура А()", "КонецПроцедуры"),
                               ("Функция Б()", "КонецФункции"), ("If A Then", "eLsIf"), ("If A Then", "Else"),
                               ("If A Then", "EndIf"), ("While A Do", "EndDo"), ("Try", "Except"),
                               ("Try", "EndTry"), ("Procedure A()", "EndProcedure"), ("Function A()", "EndFunction")):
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
            for start, word in (("#Область А", "#КонецОбласти"), ("#If A Then", "#Else"),
                                ("Если А Тогда", "ИначеОбработка")):
                self.draft(page, start + "\n  ")
                page.keyboard.type(word)
                self.assertEqual(page.evaluate(TEXT), start + "\n  " + word)
            self.draft(page, "Если А Тогда\n    ")
            page.evaluate('text => editor.trigger("keyboard", "paste", {text, pasteOnNewLine: false})',
                          "Иначе\n      Б();\n    КонецЕсли")
            self.assertEqual(page.evaluate(TEXT), "Если А Тогда\n    Иначе\n      Б();\n    КонецЕсли")
            self.draft(page, "Если А Тогда\n    Ветка")
            page.evaluate("""() => {
                editor.getAction("editor.action.startFindReplaceAction").run();
            }""")
            expect(page.locator("#editor .find-widget.visible")).to_be_visible()
            page.evaluate("""editor.executeEdits("replace", [
                {range: new monaco.Range(2, 5, 2, 10), text: "Иначе"}
            ])""")
            self.assertEqual(page.evaluate(TEXT), "Если А Тогда\n    Иначе")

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
            expected = """Процедура А()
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
            first = "Процедура А()\nЕсли А Тогда\nКонецПроцедуры\n"
            second = "Function B()\nTry\nA();\nEndFunction\n"
            self.draft(page, first + second)
            self.select(page, 2, 2)
            page.keyboard.press(FORMAT)
            expect(page.locator(".question")).to_have_count(0)
            corrected = first.replace("Если", "  Если")
            self.assertEqual(page.evaluate(TEXT), corrected + "Function B()\n  Try\n    A();\nEndFunction\n")
            self.draft(page, "Процедура А()\nБ();\n    " + second)
            self.select(page, 2, 2)
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), "Процедура А()\n  Б();\nFunction B()\n  Try\n    A();\nEndFunction\n")
            directives = "#Если Сервер Тогда\n #Область А\nА();\n#КонецОбласти\n#Иначе\nБ();\n#КонецЕсли"
            self.draft(page, directives)
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), directives)
            self.draft(page, "Процедура А()\nЕсли А Тогда\nЕсли Б Тогда\nКонецЕсли; КонецЕсли;\n"
                             "  &НаКлиенте\nПроцедура Б()\nКонецПроцедуры\n")
            self.select(page, 1, 8)
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), "Процедура А()\n  Если А Тогда\n    Если Б Тогда\n"
                             "  КонецЕсли; КонецЕсли;\n&НаКлиенте\nПроцедура Б()\nКонецПроцедуры\n")

    def test_controlled_changes(self):
        with self.session() as page:
            open_module(page, COMMON)
            source = """процедура А()
А(1,2);
конецпроцедуры
  &ИзменениеИКонтроль("Тест")
&НаСервере
  функция Тест()
Б(1,2);
 #Удаление
В(1,2);
 #КонецУдаления
 #Вставка // новая логика
Г(1,2);
 #КонецВставки
// #Вставка
Возврат 0;
конецфункции
&ChangeAndValidate("Test")
Procedure Test()
Old(1,2);
#Insert
Added(1,2);
#EndInsert
#Insert
Incomplete(1,2);
EndProcedure
процедура Б()
Д(1,2);
конецпроцедуры"""
            for custom in (False, True):
                page.evaluate("""async custom => {
                    const prefs = await projects.post({op:"read", revision:projects.revision}, "bsl-settings");
                    projects.forPath(active.path).project.bslFormatting = custom
                        ? {...prefs.defaults.formatting, mode:"custom", spaces:true, tabSize:2} : null;
                }""", custom)
                self.draft(page, source)
                self.select(page, 7, 7)
                page.keyboard.press(FORMAT)
                expected = source
                for name in ["А", "Г", "Added", "Д"]:
                    expected = expected.replace(name + "(1,2);", "  " + name + ("(1, 2);" if custom else "(1,2);"))
                if custom:
                    expected = expected.replace("процедура ", "Процедура ").replace("конецпроцедуры", "КонецПроцедуры")
                self.assertEqual(page.evaluate(TEXT), expected)
                page.keyboard.press("ControlOrMeta+Z")
                self.assertEqual(page.evaluate(TEXT), source)
                self.select(page, 7, 11)
                page.keyboard.press(FORMAT)
                self.assertEqual(page.evaluate(TEXT), source)
                page.evaluate("active.support = 0")
                self.select(page, 1, 4)
                page.keyboard.press(FORMAT)
                self.assertEqual(page.evaluate(TEXT), source)
                page.evaluate("active.support = 2")

    def test_common_module(self):
        with self.session() as page:
            open_module(page, COMMON)
            module = """#Если Сервер Или ТолстыйКлиентОбычноеПриложение Тогда
 #Область ПрограммныйИнтерфейс
&НаСервере
Процедура Проверить() Экспорт
#Если Сервер Тогда
  Если Доступно Тогда
#Иначе
  Если Готово Тогда
#КонецЕсли
    ВыполнитьПроверку();
  КонецЕсли;
  Завершить();
КонецПроцедуры
 #КонецОбласти
#Область СлужебныеПроцедуры
Процедура Завершить()
  Возврат;
КонецПроцедуры
#КонецОбласти
#КонецЕсли
"""
            self.draft(page, module.replace("  ", "").replace("&НаСервере", "  &НаСервере"))
            self.select(page, 1, len(module.splitlines()) + 1)
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), module)
            self.draft(page, module.replace("  Возврат;", "Возврат;"))
            self.select(page, 17, 17)
            page.keyboard.press(FORMAT)
            expect(page.locator(".question")).to_have_count(0)
            self.assertEqual(page.evaluate(TEXT), module)

    def test_wrapped_statements(self):
        with self.session() as page:
            open_module(page, COMMON)
            condition = "Если А\n      И Б\n      И В\n      И Г Тогда\n"
            query = '''Запрос.Текст =
    "ВЫБРАТЬ
    |  Т.Код,
    |  Т.Имя
    |ИЗ
    |  Данные КАК Т
    |ГДЕ
    |  Т.Активен
    |УПОРЯДОЧИТЬ ПО
    |  Т.Код,
    |  Т.Имя";
'''
            call = 'Параметры = Новый Структура("А,Б",\n         1,\n         2);\n'
            total = "Сумма = А\n    + Б;\n"

            def shift(text, spaces):
                return "".join(" " * spaces + row for row in text.splitlines(True))

            def module(a, b, c, d):
                return ("Процедура Проба()\n" + shift(condition, a) + shift(query, b) + shift(call, c)
                        + shift(total, d) + "  КонецЕсли;\nКонецПроцедуры\n")

            self.draft(page, module(6, 0, 8, 0))
            self.select(page, 1, len(module(6, 0, 8, 0).splitlines()) + 1)
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), module(2, 4, 4, 4))
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), module(2, 4, 4, 4))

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
            page.evaluate("editor.updateOptions({quickSuggestions: false})")
            self.draft(page, "\tЕсли А Тогда")
            page.keyboard.press("Enter")
            self.assertEqual(page.evaluate(TEXT), "\tЕсли А Тогда\n\t\t")
            self.draft(page, "Пока А\n  Цикл\n\t\tТекст =\n\t\t\t\"Имя\n\t\t\t|Код\";\nКонецЦикла;\n")
            self.select(page, 4, 6)
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT).splitlines()[3:5], ['\t\t\t"Имя', '\t\t\t|Код";'])
            self.select(page, 1, 7)
            page.keyboard.press(FORMAT)
            self.assertEqual(page.evaluate(TEXT), 'Пока А\n  Цикл\n\tТекст =\n\t\t"Имя\n\t\t|Код";\nКонецЦикла;\n')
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
            # 50 to 80 ms on a free machine, over half a second on a busy one of CI.
            self.assertLess(elapsed, 5000)
