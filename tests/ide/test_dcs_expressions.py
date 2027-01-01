"""One checker for persisted report templates and the in-place expression editor."""
import unittest

from test_module_panel import Browser, descriptor, expect, write
from test_dcs_defaults import FILE, schema
from test_object_problems import STALE, menu
from dcs_expressions import check, draft


def calculations():
    base = schema().replace("Товар", "Выручка").replace("Остатки", "Затраты")
    base = base.replace("<query>", "<autoFillFields>false</autoFillFields><query>")
    first, other = base.split("<name>Затраты</name>")
    base = first + "<name>Затраты</name>" + other.replace("Выручка", "Себестоимость")
    fields = [("СуммаТест", "Выручка - Себестоимость"),
              ("ОшибкаСинтаксиса", "Выручка + )"), ("ОшибкаИмени", "НетТакогоПоля + 1")]
    calculated = "".join(f"<calculatedField><dataPath>{path}</dataPath><expression>{text}</expression></calculatedField>"
                         for path, text in fields)
    return base.replace("<parameter>", calculated + "<parameter>")


class ExpressionCheck(unittest.TestCase):
    def test_empty_expression_and_comment(self):
        self.assertIsNone(check("", None))
        self.assertIsNone(check("  \t\n", set()))
        self.assertEqual(check("// комментарий", None)["code"], "dcs-partial")

    def test_supported_subset(self):
        names = {"выручка", "себестоимость"}
        for expression in ("Выручка - СЕБЕСТОИМОСТЬ", "Окр((Выручка - Себестоимость) * 2, 1)",
                           'Функция("Скобки ( и кавычка """, &Значение)', "Не (Выручка = -1) И Истина"):
            with self.subTest(expression=expression):
                self.assertIsNone(check(expression, names))
        for expression, fragment in (("Выручка + )", ")"), ("(Выручка", "("), ('"Цена', '"'), ("Выручка * ", "*")):
            result = check(expression, names)
            self.assertEqual(result["code"], "dcs-syntax")
            self.assertEqual(expression[result["start"]:result["start"] + result["length"]], fragment)
        self.assertEqual(check("Выбор Когда Истина Тогда 1 Конец", names)["code"], "dcs-partial")
        self.assertEqual(check("НетТакогоПоля + 1", names)["code"], "dcs-name")

    def test_incomplete_schema(self):
        disabled = "<autoFillFields>false</autoFillFields>"
        source = calculations().replace("</query>", ", 3 КАК Скидка</query>", 1)
        for setting in ("", "<autoFillFields>true</autoFillFields>", disabled):
            with self.subTest(setting=setting):
                mixed = source.replace(disabled, setting, 1)
                self.assertIsNone(draft(dict(schema=mixed, expression="Выручка - Себестоимость"))["finding"])
                result = draft(dict(schema=mixed, expression="Скидка * 2"))["finding"]
                self.assertEqual(result["code"], "dcs-name" if setting == disabled else "dcs-partial")
        body = {"schema": calculations().replace("DataSetQuery", "DataSetObject"), "expression": "ЧтоУгодно + 1"}
        self.assertEqual(draft(body)["finding"]["code"], "dcs-partial")
        body["expression"] = "ЧтоУгодно + )"
        self.assertEqual(draft(body)["finding"]["code"], "dcs-syntax")
        with self.assertRaises(ValueError):
            draft(dict(body, schema="<!DOCTYPE x><x/>"))


class ReportProblems(Browser):
    def test_check_navigate_correct_and_check_again(self):
        report = "Reports/Продажи.xml"
        template = "Reports/Продажи/Templates/Схема.xml"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Демо", "<Report>Продажи</Report>"))
        write(self.root, report, descriptor("Report", "Продажи", "<Template>Схема</Template>"))
        write(self.root, template, descriptor("Template", "Схема",
              properties="<TemplateType>DataCompositionSchema</TemplateType>"))
        original = calculations()
        write(self.root, FILE, original)
        with self.session() as page:
            menu(page, report)
            entries = page.locator("#problemList .problemEntry")
            expect(entries).to_have_count(2)
            syntax = entries.filter(has_text="ОшибкаСинтаксиса")
            expect(syntax).to_contain_text("Позиция 11")
            expect(entries.filter(has_text="ОшибкаИмени")).to_contain_text("НетТакогоПоля")
            syntax.dblclick()
            frame = page.frame_locator("#dcs iframe")
            text = frame.locator(".dcs-cell-editor")
            expect(text).to_have_value("Выручка + )")
            selected = "e => e.value.slice(e.selectionStart, e.selectionEnd)"
            self.assertEqual(text.evaluate(selected), ")")
            button = frame.get_by_role("button", name="Проверить выражение")
            button.click()
            message = frame.get_by_role("status")
            expect(message).to_contain_text("Схема → Вычисляемые поля → ОшибкаСинтаксиса")
            expect(message).to_contain_text("ожидается операнд")
            self.assertFalse(page.evaluate("active.dirty"))
            text.fill("Выручка + 1")
            button.click()
            expect(message).to_contain_text("ошибок нет")
            text.press("Enter")
            page.evaluate("saveActive()")
            menu(page, report)
            expect(entries).to_have_count(1)
            entries.first.click()
            expect(text).to_have_value("НетТакогоПоля + 1")
            self.assertEqual(text.evaluate(selected), "НетТакогоПоля")
            text.fill("Себестоимость + 1")
            text.press("Enter")
            page.evaluate("saveActive()")
            menu(page, report)
            expect(page.locator("#objectProgress")).to_contain_text("ошибок нет")
            expect(entries).to_have_count(0)
            self.assertEqual((self.root / FILE).read_text("utf-8-sig"),
                             original.replace("Выручка + )", "Выручка + 1").replace("НетТакогоПоля", "Себестоимость"))

            # Deliver the save notification after the check even on a fast reader.
            page.evaluate("""path => {
                const changed = objectCheck.changed;
                objectCheck.changed = (paths, ...args) => {
                    changed(paths, ...args);
                    if (paths.has(path)) window.schemaObserved = true;
                };
            }""", FILE)

            def delayed_event(route):
                response = route.fetch()
                data = response.json()
                data.update(paths=[FILE], roots=[], reset=False)
                route.fulfill(response=response, json=data)

            with self.polled(page, "**/api/source-changes?*", delayed_event):
                page.wait_for_function("() => window.schemaObserved")
                expect(entries).to_have_count(0)
                write(self.root, FILE, original)
                expect(entries).to_have_count(1)
                expect(entries).to_contain_text(STALE)
