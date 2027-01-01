"""Refactor an editable BSL draft without touching project files."""
from test_module_panel import Browser, write, expect, open_module, COMMON

BASE = """&НаСервере
Процедура Рассчитать(Количество, Цена)
    Сумма = Количество * Цена;
    Сообщить(Сумма);
КонецПроцедуры
"""


class ExtractBSL(Browser):
    def open(self, page, code=BASE):
        write(self.root, COMMON, code)
        open_module(page, COMMON)
        page.evaluate("""() => {
            window.extract = (op, from = 3, to = from) => {
                editor.setSelection(new monaco.Range(from, 1, to, editor.getModel().getLineMaxColumn(to)));
                return editor.getAction("one-c.extract." + op).run();
            };
        }""")
        return page.evaluate("editor.getValue()")

    def test_extract_method_preview_conflict_and_undo(self):
        with self.session() as page:
            before = self.open(page)
            page.evaluate("extract('method')")
            page.fill("#extractName", "раССчитать")
            expect(page.locator("#wsApply")).to_be_disabled()
            expect(page.locator("#wsError")).to_contain_text("уже используется")
            page.fill("#extractName", "Если")
            expect(page.locator("#wsApply")).to_be_disabled()
            page.fill("#extractName", "РассчитатьСумму")
            expect(page.locator("#extractDiff .removed")).to_contain_text("Количество * Цена")
            page.check("#extractExport")
            expect(page.locator("#extractDiff")).to_contain_text("Знач Цена) Экспорт")
            page.uncheck("#extractExport")
            self.assertEqual(page.evaluate("editor.getValue()"), before)
            page.click("#wsApply")
            expected = BASE.replace("Количество * Цена;", "РассчитатьСумму(Количество, Цена);")
            expected += "\n&НаСервере\nФункция РассчитатьСумму(Знач Количество, Знач Цена)\n"
            expected += "    Возврат Количество * Цена;\nКонецФункции\n"
            self.assertEqual(page.evaluate("editor.getValue()").replace("\r\n", "\n").expandtabs(4), expected)
            page.evaluate("editor.getModel().undo()")
            self.assertEqual(page.evaluate("editor.getValue()"), before)
            self.assertFalse(page.evaluate("active.dirty"))

    def test_extract_variable_and_cancel(self):
        with self.session() as page:
            before = self.open(page)
            page.evaluate("extract('method')")
            page.click("#wsCancel")
            self.assertEqual(page.evaluate("editor.getValue()"), before)
            page.evaluate("""() => {
                const range = editor.getModel().findMatches("Количество * Цена", false, false, false, null, false)[0].range;
                editor.setSelection(range);
                return editor.getAction("one-c.extract.variable").run();
            }""")
            page.fill("#extractName", "Стоимость")
            page.click("#wsApply")
            code = page.evaluate("editor.getValue()").replace("\r\n", "\n")
            self.assertEqual(code, BASE.replace("Сумма = Количество * Цена;",
                                               "Стоимость = Количество * Цена;\n    Сумма = Стоимость;"))
            page.evaluate("editor.getModel().undo()")
            self.assertEqual(page.evaluate("editor.getValue()"), before)

    def test_reject_control_flow_unknown_input_and_multiple_outputs(self):
        code = BASE.replace("    Сообщить", """    Налог = Сумма * 0.2;
    Цена2 = Источник.Цена;
    Итог = Неизвестная * 2;
    Возврат;
    Сообщить""")
        with self.session() as page:
            before = self.open(page, code)
            for start, end, reason in [(3, 4, "несколько значений"), (5, 5, "арифметические выражения"),
                                       (6, 6, "Неизвестная"), (7, 7, "границу блока")]:
                page.evaluate("([a,b]) => extract('method', a, b)", [start, end])
                expect(page.locator("#wsDialog")).to_be_hidden()
                expect(page.locator("#status")).to_contain_text(reason)
                self.assertEqual(page.evaluate("editor.getValue()"), before)

    def test_intermediate_read_on_next_iteration(self):
        code = """Процедура Расчёт(А)
    Для К = 1 По 3 Цикл
        Если К = 1 Тогда В = 0; КонецЕсли; Сообщить(В);
        В = А + К;
        И = В * 2;
    КонецЦикла;
КонецПроцедуры"""
        with self.session() as page:
            before = self.open(page, code)
            page.evaluate("extract('method', 4, 5)")
            expect(page.locator("#wsDialog")).to_be_hidden()
            expect(page.locator("#status")).to_contain_text("несколько значений")
            self.assertEqual(page.evaluate("editor.getValue()"), before)
            page.evaluate("""editor.setValue(editor.getValue().replace(/Если К.*;/, 'Сообщить("В"); // В'))""")
            page.evaluate("extract('method', 4, 5)")
            expect(page.locator("#wsDialog")).to_be_visible()
            page.click("#wsCancel")

    def test_intermediate_in_function_and_changed_draft(self):
        code = BASE.replace("    Сумма = Количество * Цена;",
                            "    Стоимость = Количество * Цена;\n    Сумма = Стоимость - 10;")
        with self.session() as page:
            self.open(page, code)
            page.evaluate("extract('method', 3, 4)")
            page.fill("#extractName", "СуммаСоСкидкой")
            page.click("#wsApply")
            result = page.evaluate("editor.getValue()")
            self.assertIn("Сумма = СуммаСоСкидкой(Количество, Цена);", result)
            self.assertIn("Стоимость = Количество * Цена;", result)
            self.assertIn("Возврат Стоимость - 10;", result)
            page.evaluate("editor.getModel().undo()")
            page.evaluate("extract('method', 3, 4)")
            page.evaluate("editor.setValue('// refresh')")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("Модуль изменился")
            self.assertEqual(page.evaluate("editor.getValue()"), "// refresh")
