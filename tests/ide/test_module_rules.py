"""Own rules of module_rules.py: what they report, where they stay silent and what they cost."""

import json
import re
import sys
import time
import unittest
from pathlib import Path

IDE = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(IDE))
import module_rules

# One parameter without a value. Every case of silence changes one thing in it.
CREATE = "Запрос = Новый Запрос;"
TEXT = 'Запрос.Текст = "ВЫБРАТЬ &А, &Б";'
SET = 'Запрос.УстановитьПараметр("А", 1);'
RUN = "Результат = Запрос.Выполнить();"


def method(*lines, name="Проверка"):
    return "\n".join([f"Процедура {name}(Условие)", *lines, "КонецПроцедуры"])


def names(text):
    return [re.search('"(.+?)"', item["message"])[1] for item in module_rules.check(text)]


def query(text, *lines):
    """The names reported for this text of a query, written as in a module."""
    return names(method(CREATE, f'Запрос.Текст = "{text}";', *lines, RUN))


class QueryParameterNotSet(unittest.TestCase):
    def cases(self, expected, cases):
        for title, text in cases.items():
            with self.subTest(title):
                self.assertEqual(names(text), expected)

    def test_reported(self):
        self.cases(["Б"], {
            "property": method(CREATE, TEXT, SET, RUN),
            "constructor": method('Запрос = Новый Запрос("ВЫБРАТЬ &А, &Б");', SET, RUN),
            "empty brackets": method("Запрос = Новый Запрос();", TEXT, SET, RUN),
            "batch": method(CREATE, TEXT, SET, "Пакет = Запрос.ВыполнитьПакет();"),
            "chain": method(CREATE, TEXT, SET, "Возврат Запрос.Выполнить().Выгрузить();"),
            "English": method('Query = New Query;', 'Query.Text = "SELECT &А, &Б";',
                              'Query.SetParameter("А", 1);', "Result = Query.Execute();"),
            "English batch": method('Query = New Query("SELECT &А, &Б");',
                                    'Query.SetParameter("А", 1);', "Result = Query.ExecuteBatch();"),
            "other case": method(CREATE, TEXT, 'ЗАПРОС.установитьпараметр("а", 1);', RUN),
            "temporary tables": method(CREATE, "Запрос.МенеджерВременныхТаблиц = Новый МенеджерВременныхТаблиц;",
                                       TEXT, SET, RUN),
            "branch around everything": method("Если Условие Тогда", CREATE, TEXT, SET, RUN, "КонецЕсли;"),
            "loop over the result": method(CREATE, TEXT, SET, "Выборка = Запрос.Выполнить().Выбрать();",
                                           "Пока Выборка.Следующий() Цикл", "Сообщить(1);", "КонецЦикла;"),
            "region": method("#Область Чтение", CREATE, TEXT, SET, RUN, "#КонецОбласти"),
            "directive around the method": "#Если Сервер Тогда\n" + method(CREATE, TEXT, SET, RUN) + "\n#КонецЕсли",
            "property of the same name": method(CREATE, TEXT, SET, "Условие.Запрос = 1;", RUN),
        })

    def test_methods_are_separate(self):
        other = method(CREATE, TEXT, SET, 'Запрос.УстановитьПараметр("Б", 1);', RUN, name="Другая")
        self.assertEqual(names(method(CREATE, TEXT, SET, RUN) + "\n" + other), ["Б"])
        self.assertEqual(names(other), [])

    def test_two_queries_in_one_method(self):
        second = [line.replace("Запрос.", "Второй.").replace("Запрос =", "Второй =") for line in (CREATE, TEXT, RUN)]
        self.assertEqual(names(method(CREATE, TEXT, SET, *second, RUN)), ["Б", "А", "Б"])

    def test_text_of_the_query(self):
        self.assertEqual(query("ВЫБРАТЬ 1"), [])
        self.assertEqual(query("ВЫБРАТЬ &П, &п, &П"), ["П"])
        self.assertEqual(query("ВЫБРАТЬ ВЫРАЗИТЬ(&П КАК СТРОКА(10))"), ["П"])
        self.assertEqual(query("ВЫБРАТЬ &А ПОМЕСТИТЬ Т;\n|ВЫБРАТЬ &Б ИЗ Т;\n|УНИЧТОЖИТЬ Т"), ["А", "Б"])
        self.assertEqual(query('ВЫБРАТЬ ""&Нет"", ""// "", &Да, """", ""a""""&Нет""'), ["Да"])
        self.assertEqual(query('ВЫБРАТЬ 1 // &Нет ""\n|, &Да // &Нет'), ["Да"])
        self.assertEqual(query("ВЫБРАТЬ\n// &Нет в модуле\n\n\t|\t&Да"), ["Да"])

    def test_silent_about_the_text(self):
        self.assertEqual(query("ВЫБРАТЬ &П {ГДЕ Т.А = &Б}"), [])
        self.assertEqual(query('ВЫБРАТЬ &П, ""не закрыта'), [])

    def test_silent(self):
        body = (CREATE, TEXT, SET)
        self.cases([], {
            "set in another branch": method(*body, "Если Условие Тогда", 'Запрос.УстановитьПараметр("Б", 1);',
                                            "КонецЕсли;", RUN),
            "set after a comment": method(*body, 'Запрос.УстановитьПараметр( // имя', '"Б", 1);', RUN),
            "passed to a call": method(*body, "Заполнить(Запрос);", RUN),
            "passed in a structure": method(*body, 'Набор = Новый Структура("Запрос", Запрос);', RUN),
            "assigned": method(*body, "Другой = Запрос;", RUN),
            "returned": method(*body, RUN, "Возврат Запрос;"),
            "taken from outside": method("Запрос = Условие.Запрос;", TEXT, SET, RUN),
            "parameter of the method": method(*body, RUN).replace("(Условие)", "(Запрос)"),
            "variable of the module": "Перем Запрос;\n" + method(*body, RUN),
            "not executed": method(*body),
            "text not visible": method(CREATE, "Запрос.Текст = ТекстЗапроса();", SET, RUN),
            "text not visible in the constructor": method("Запрос = Новый Запрос(ТекстЗапроса());", SET, RUN),
            "text of parts": method(CREATE, 'Запрос.Текст = "ВЫБРАТЬ &Б" + Условие;', RUN),
            "constructor of parts": method('Запрос = Новый Запрос("ВЫБРАТЬ &Б" + Условие);', RUN),
            "two strings side by side": method(CREATE, 'Запрос.Текст = "ВЫБРАТЬ &Б"\n", 1";', RUN),
            "text changed": method(*body, 'Запрос.Текст = СтрЗаменить(Запрос.Текст, "&Б", "1");', RUN),
            "text compared": method(CREATE, 'Если Запрос.Текст = "&Б" Тогда', "КонецЕсли;", RUN),
            "comparison assigned": method(CREATE, 'Равно = Запрос.Текст = "&Б";', RUN),
            "second text": method(*body, RUN, 'Запрос.Текст = "ВЫБРАТЬ &Б";', RUN),
            "text and constructor": method('Запрос = Новый Запрос("ВЫБРАТЬ &Б");', TEXT, SET, RUN),
            "created twice": method(*body, RUN, CREATE, RUN),
            "name not visible": method(*body, "Запрос.УстановитьПараметр(Условие, 1);", RUN),
            "name of parts": method(*body, 'Запрос.УстановитьПараметр("Б" + Условие, 1);', RUN),
            "collection of parameters": method(*body, 'Запрос.Параметры.Вставить("Б", 1);', RUN),
            "unknown member": method(*body, "Запрос.НайтиПараметры();", RUN),
            "loop": method("Для Н = 1 По 2 Цикл", *body, RUN, "КонецЦикла;"),
            "part in a loop": method(*body, "Пока Условие Цикл", RUN, "КонецЦикла;"),
            "directive around a part": method(CREATE, TEXT, "#Если Сервер Тогда", SET, "#КонецЕсли", RUN),
            "directive in the text": method(CREATE, 'Запрос.Текст = "ВЫБРАТЬ', "#Если Сервер Тогда", "|&Б",
                                            "#КонецЕсли", '|";', RUN),
            "deleted by an extension": method(CREATE, TEXT, SET, "#Удаление", RUN, "#КонецУдаления"),
            "code from a string": method(*body, "Выполнить(Условие);", RUN),
            "expression from a string": method(*body, "Значение = Вычислить(Условие);", RUN),
            "commented out": method(*("// " + line for line in (*body, RUN))),
            "in a string": method('Код = "' + CREATE + '";', RUN),
            "other type": method("Запрос = Новый ПостроительЗапроса;", TEXT, RUN),
            "body of the module": "\n".join((*body, RUN)),
            "broken structure": method(*body, RUN) + "\nПроцедура Лишняя(",
        })

    def test_position(self):
        # The emoji takes two UTF-16 units. A tab is one character.
        text = method(CREATE, "Запрос.Текст =", '\t"ВЫБРАТЬ ""😀"", &Первый,', "\t|\t&Второй\";", RUN)
        for eol in ("\n", "\r\n", "\r"):
            with self.subTest(repr(eol)):
                items = module_rules.check(text.replace("\n", eol))
                self.assertEqual([item["range"] for item in items], [
                    dict(start=dict(line=3, character=18), end=dict(line=3, character=25)),
                    dict(start=dict(line=4, character=3), end=dict(line=4, character=10))])
                self.assertEqual({(item["severity"], item["code"]) for item in items}, {(2, "QueryParameterNotSet")})

    def test_long_module(self):
        """About 20 thousand lines, first as many methods, then as one method. A quadratic pass takes minutes."""
        def lines(number):
            return [line.replace("Запрос.", f"Запрос{number}.").replace("Запрос =", f"Запрос{number} =")
                    for line in (CREATE, TEXT, SET, RUN)] + ["А = Б + 1;"] * 4

        for title, text in {
            "methods": "\n".join(method(*lines(n), name=f"Метод{n}") for n in range(2000)),
            "one method": method(*(line for n in range(2500) for line in lines(n))),
        }.items():
            with self.subTest(title):
                started = time.monotonic()
                found = len(module_rules.check(text))
                seconds = time.monotonic() - started
                print(f"{title}: {text.count(chr(10))} lines, {seconds:.2f} s")
                self.assertEqual(found, text.count("Новый Запрос"))
                self.assertLess(seconds, 10)

    def test_analyzer_has_no_such_rules(self):
        release = json.loads((IDE / "bsl_analyzer.json").read_text("utf-8"))["version"]
        title, *codes = Path(__file__).with_name("analyzer_rules.txt").read_text("utf-8").splitlines()
        self.assertIn(f" {release}:", title, "Refresh the list of rules after an update of the analyzer")
        self.assertGreater(len(codes), 200)
        self.assertFalse(set(module_rules.CODES) & set(codes))
        shown = (IDE / "web/problemRules.js").read_text("utf-8")
        for code in module_rules.CODES:
            self.assertRegex(shown, rf"\b{code}\b")


if __name__ == "__main__":
    unittest.main()
