"""Own rules of module_rules.py and the filter of the analyzer: what is reported, what is not and what it costs."""

import json
import re
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

IDE = Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c"
sys.path.insert(0, str(IDE))
import module_rules
from metadata import Dump
from module_slots import filter_diagnostics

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


class CompileErrors(unittest.TestCase):
    def test_loop_header_replaced_in_extension(self):
        for opening, closing in (("Удаление", "КонецУдаления"), ("Вставка", "КонецВставки"),
                                 ("Delete", "EndDelete"), ("INSERT", "EndInsert")):
            with self.subTest(opening):
                text = method("Прервать;", "#" + opening, "Пока Условие Цикл", "#" + closing,
                              "Продолжить;", "А = 1", "Б = 2;") + "\n" + method("// #Вставка", "Прервать;")
                items = [dict(code="MisplacedLoopControl", severity=2, range=dict(end=dict(line=i, character=8)))
                         for i in (1, 5, 11)]
                items.append(dict(code="SemicolonPresence", severity=3, range=dict(end=dict(line=6, character=5))))
                module_rules.compile_errors(text, items)
                self.assertEqual([d["severity"] for d in items], [2, 2, 1, 1])

    def test_only_unconditional_statements(self):
        text = ("#Region Code\n#Если Клиент Тогда\nА = 1\nБ = 2;\n#Else\nBreak;\n#EndIf\n"
                "#Удаление\nА = 1\nБ = 2;\n#КонецУдаления\nА = 1\nБ = 2;\n#EndRegion")
        items = [dict(code="SemicolonPresence", severity=3, range=dict(end=dict(line=line, character=5)))
                 for line in (2, 8, 11)]
        items.append(dict(code="MisplacedLoopControl", severity=2, range=dict(end=dict(line=5, character=6))))
        module_rules.compile_errors(text, items)
        self.assertEqual([d["severity"] for d in items], [3, 3, 1, 2])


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
            "comment between the words": method("Запрос = Новый // запрос", "// по датам", "Запрос;", TEXT, SET, RUN),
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
            "one method with Await": method(*(line for n in range(2500) for line in lines(n)), "Ждать();"),
        }.items():
            with self.subTest(title):
                started = time.monotonic()
                found = len(module_rules.check(text))
                seconds = time.monotonic() - started
                print(f"{title}: {text.count(chr(10))} lines, {seconds:.2f} s")
                self.assertEqual(found, text.count("Новый Запрос"))
                self.assertLess(seconds, 10)

    def test_long_line(self):
        """One line with 100 thousand parameters. Counting each column from its start takes minutes."""
        text = method(f'Запрос = Новый Запрос("ВЫБРАТЬ {", ".join(f"&П{n}" for n in range(100000))}");', RUN)
        started = time.monotonic()
        items = module_rules.check(text)
        seconds = time.monotonic() - started
        print(f"one line: {len(text)} characters, {seconds:.2f} s")
        self.assertEqual(len(items), 100000)
        self.assertEqual(items[-1]["range"]["end"], dict(line=1, character=text.split("\n")[1].index('")')))
        self.assertLess(seconds, 10)

    def test_line_of_slashes(self):
        """Such a comment must not be read in many ways."""
        started = time.monotonic()
        self.assertEqual(names(method("Новый " + "/" * 5000, "Структура;", *["Асинх " + "/" * 5000] * 10, "Ждать();")), [])
        self.assertLess(time.monotonic() - started, 5)

    def test_reads_only_methods_with_a_query(self):
        """A module of 40 thousand lines with one query in the middle."""
        plain = [method(*["А = Б + 1;"] * 18, name=f"Метод{n}") for n in range(2000)]
        plain[1000] = method(CREATE, TEXT, SET, RUN)
        text = "Перем Общая;\n" + "\n".join(plain)
        with patch.object(module_rules, "Module", wraps=module_rules.Module) as read:
            started = time.monotonic()
            items = module_rules.check(text)
            print(f"one query: {text.count(chr(10))} lines, {time.monotonic() - started:.3f} s")
        self.assertEqual([call.args for call in read.call_args_list], [(plain[1000],)])
        # The variables, 1000 methods of 20 lines, the header and the creation stand before.
        self.assertEqual([item["range"]["start"] for item in items], [dict(line=20003, character=28)])

    def test_borders(self):
        body = method(CREATE, TEXT, SET, RUN)
        self.cases(["Б"], {
            "directive on the same line": "&НаСервере " + body,
            "indent": "\t" + body.replace("\n", "\n\t"),
            "comment about the variable": "// Перем Запрос;\n" + body,
            "variable of another method": method("Перем Запрос;") + "\n" + body,
            "border in a string": method('А = "', '|КонецПроцедуры";') + "\n" + body,
            "border in a comment": "// Процедура\n//КонецПроцедуры\n" + body,
        })
        self.cases([], {
            "missing end": "Процедура А()\n" + body,
            "missing beginning": body + "\nКонецПроцедуры",
            "method on one line": "Процедура А() КонецПроцедуры\n" + body,
            "two headers": "#Если Сервер Тогда\nПроцедура А()\n#Иначе\n" + body.replace(
                "\n", "\n#КонецЕсли\n", 1),
            "other kind of end": body.replace("КонецПроцедуры", "КонецФункции"),
        })

    def test_analyzer_has_no_such_rules(self):
        release = json.loads((IDE / "bsl_analyzer.json").read_text("utf-8"))["version"]
        title, *codes = Path(__file__).with_name("analyzer_rules.txt").read_text("utf-8").splitlines()
        self.assertIn(f" {release}:", title, "Refresh the list of rules after an update of the analyzer")
        self.assertGreater(len(codes), 200)
        self.assertFalse(set(module_rules.CODES) & set(codes))
        shown = (IDE / "web/problemRules.js").read_text("utf-8")
        for code in module_rules.CODES:
            self.assertRegex(shown, rf"\b{code}\b")


class AwaitOutsideAsync(unittest.TestCase):
    def places(self, text):
        items = module_rules.check(text)
        self.assertLessEqual({(item["severity"], item["code"]) for item in items}, {(1, "AwaitOutsideAsync")})
        for item in items:
            start, end = item["range"]["start"], item["range"]["end"]
            self.assertEqual((end["line"], end["character"] - start["character"]), (start["line"], 5))
        return [(item["range"]["start"]["line"], item["range"]["start"]["character"]) for item in items]

    def test_reported(self):
        for title, line, column in (
            ("statement", "Ждать ПаузаАсинх(1);", 0),
            ("value", "Ответ = Ждать ВопросАсинх(1);", 8),
            ("condition", "Если Ждать ВопросАсинх(1) Тогда КонецЕсли;", 5),
            ("argument", "Сообщить(Ждать Обещание);", 9),
            ("new object", "Ждать Новый Обещание(1);", 0),
            ("other case", "ЖДАТЬ Обещание;", 0),
            ("English", "Await Promise;", 0),
            ("after a string", 'А = "😀"; Ждать Обещание;', 10),
            ("comment between", "Ждать // пауза\n Обещание;", 0),
        ):
            with self.subTest(title):
                self.assertEqual(self.places(method(line)), [(1, column)])
        body = "Ждать Обещание;"
        self.assertEqual(self.places(f"Функция Ф()\n{body}\nКонецФункции"), [(1, 0)])
        self.assertEqual(self.places(f"Procedure F()\n{body}\nEndProcedure"), [(1, 0)])
        self.assertEqual(self.places(f"&НаКлиенте\n{method(body)}"), [(2, 0)])
        self.assertEqual(self.places(method("#Если Клиент Тогда", body, "#КонецЕсли")), [(2, 0)])
        for eol in ("\r\n", "\r"):
            self.assertEqual(self.places(method("А = 1;", "\t" + body, body).replace("\n", eol)), [(2, 1), (3, 0)])

    def test_methods_are_separate(self):
        ordinary = method("Ждать Обещание;")
        self.assertEqual(self.places(f"Асинх {ordinary}\n{ordinary}\nАсинх {ordinary}"), [(4, 0)])

    def test_silent(self):
        body = "Ждать Обещание;"
        for title, text in {
            "async": "Асинх " + method(body),
            "comment after async": "Асинх // пауза\n// ещё\n" + method(body),
            "async function": f"&НаКлиенте\nАСИНХ Функция Ф()\n{body}\nКонецФункции",
            "English async": f"Async Procedure F()\n{body}\nEndProcedure",
            "body of the module": body,
            "body after a method": method("А = 1;") + "\n" + body,
            "assigned variable": method("Ждать = 1;", "А = Ждать;", "Ждать.Поле = 1;", "А = Ждать + 1;"),
            "variable before a keyword": method("Если Ждать И Ждать Или Ждать Тогда КонецЕсли;", "Пока Ждать Цикл",
                                                "КонецЦикла;", "Для Каждого Ждать Из Условие Цикл КонецЦикла;",
                                                "Для А = Ждать По 5 Цикл Б = Ждать КонецЦикла;"),
            "variable at the end": method("Возврат Ждать"),
            "declared": "Перем Ждать Экспорт;\n" + method("Перем Ждать;"),
            "parameter": method("А = 1;").replace("(Условие)", "(Ждать, Await = 1)"),
            "call or operator": method("Ждать(5);", "Ждать (Обещание);"),
            "method of that name": method("А = 1;", name="Ждать"),
            "property": method("Условие.Ждать = 1;", "Условие.Ждать(5);", "Если Условие.Ждать Тогда КонецЕсли;"),
            "part of a name": method("ЖдатьОтвет Обещание;"),
            "string": method('А = "Ждать Обещание', '|Ждать Обещание";'),
            "comment": method("// " + body),
            "region": method("#Область Ждать", "#КонецОбласти"),
            "deleted by an extension": method("#Удаление", body, "#КонецУдаления"),
            "broken structure": method(body) + "\nПроцедура Лишняя(",
        }.items():
            with self.subTest(title):
                self.assertEqual(self.places(text), [])

    def test_both_rules(self):
        items = module_rules.check(method(CREATE, TEXT, SET, RUN, "Ждать Обещание;"))
        self.assertEqual([item["code"] for item in items], ["QueryParameterNotSet", "AwaitOutsideAsync"])


class BuiltinMethodConflict(unittest.TestCase):
    form = "CommonForms/Проверка/Ext/Form/Module.bsl"

    def test_chart_names(self):
        for path, allowed in (
            ("ChartsOfAccounts/А/Ext/ObjectModule.bsl", "ПолучитьМакет"),
            ("ChartsOfAccounts/А/Ext/ObjectModule.bsl", "GetTemplate"),
            ("ChartsOfCalculationTypes/А/Ext/ManagerModule.bsl", "GetNewCalculationTypeForm"),
        ):
            with self.subTest(name=allowed):
                self.assertEqual(module_rules.check(method(name=allowed), path), [])
        for path, name in (
            ("ChartsOfAccounts/А/Ext/ManagerModule.bsl", "GetTemplate"),
            ("ChartsOfCalculationTypes/А/Ext/ManagerModule.bsl", "ПолучитьФормуНовогоВидаРасчета"),
        ):
            self.assertEqual(len(module_rules.check(method(name=name), path)), 1)

    def test_characteristic_compatibility(self):
        path = "ChartsOfCharacteristicTypes/А/Ext/ObjectModule.bsl"
        dump = Dump(self.enterContext(TemporaryDirectory()))
        with self.subTest(mode="unknown"):
            self.assertEqual(module_rules.check(method(name="FullDescr"), path, dump), [])
        for mode, conflict in (
            ("Version8_2_16", False), ("Version8_3_9", False), ("Version8_3_10", False),
            ("Version8_3_14", False), ("Version8_3_16", False), ("Version8_3_17", True),
            ("Version8_3_27", True), ("Version8_5_1", True), ("DontUse", True),
            ("Unknown8_3_17", False),
        ):
            dump.path("Configuration.xml").write_text(
                f"<MetaDataObject><Configuration><Properties><CompatibilityMode>{mode}</CompatibilityMode>"
                "</Properties></Configuration></MetaDataObject>", encoding="utf8")
            for name in ("ПолноеНаименование", "FullDescr", "Write"):
                with self.subTest(mode=mode, name=name):
                    items = module_rules.check(method(name=name), path, dump)
                    self.assertEqual([item["code"] for item in items],
                                     ["BuiltinMethodConflict"] if conflict or name == "Write" else [])

    def test_idle_handlers_without_form_context(self):
        for directive in ("НаКлиентеНаСервереБезКонтекста", "AtClientAtServerNoContext"):
            for name in ("ПодключитьОбработчикОжидания", "AttachIdleHandler",
                         "ОтключитьОбработчикОжидания", "DetachIdleHandler"):
                with self.subTest(directive=directive, name=name):
                    source = f"&НаСервереБезКонтекста\n{method(name=name)}\n&{directive} {method(name=name)}"
                    items = module_rules.check(source, self.form)
                    self.assertEqual([(d["code"], d["range"]["start"]["line"]) for d in items],
                                     [("BuiltinMethodConflict", 3)])

    def test_idle_handler_generation(self):
        from form_commands import handler_source
        with self.assertRaisesRegex(ValueError, "AttachIdleHandler"):
            handler_source(None, "AttachIdleHandler", True, "НаКлиентеНаСервереБезКонтекста", "")

    def test_context(self):
        for path, reserved, allowed in (
            (self.form, "оТкРыТь", "ПриОткрытии"),
            ("Documents/А/Forms/Б/Ext/Form/Module.bsl", "Close", "НайтиПоНомеру"),
            ("Catalogs/А/Ext/ManagerModule.bsl", "СоздатьЭлемент", "СоздатьДокумент"),
            ("Documents/А/Ext/ObjectModule.bsl", "Write", "НайтиПоНомеру"),
            ("InformationRegisters/А/Ext/RecordSetModule.bsl", "Прочитать", "Открыть"),
            ("Constants/А/Ext/ValueManagerModule.bsl", "Записать", "Закрыть"),
        ):
            with self.subTest(path):
                source = f"Async Function {reserved}()\r\nEndFunction\r\n" + method(name=allowed)
                item, = module_rules.check(source, path)
                self.assertEqual((item["code"], item["severity"]), ("BuiltinMethodConflict", 1))
                self.assertEqual(item["range"], dict(start=dict(line=0, character=15),
                                                     end=dict(line=0, character=15 + len(reserved))))
                self.assertIn(reserved, item["message"])

    def test_same_line_directive(self):
        source = "&AtServerNoContext Procedure Open()\nEndProcedure\n&НаКлиенте Процедура Закрыть()"
        item, = module_rules.check(source, self.form)
        self.assertEqual(item["range"]["start"], dict(line=2, character=21))

    def test_ignore_text_deletions_and_no_context(self):
        for prefix in ("&НаСервереБезКонтекста", "&AtClientAtServerNoContext", "&AtServerNoContext"):
            source = (f'{prefix}\n// comment\nProcedure Open()\nEndProcedure\n'
                      '#Удаление\nПроцедура Закрыть()\nКонецПроцедуры\n#КонецУдаления\n'
                      '// Процедура Открыть()\nА = "Procedure Open()\n|Процедура Закрыть()";\n'
                      'Открыть();\n&НаКлиенте\nПроцедура // comment\n  Открыть(Команда)')
            item, = module_rules.check(source, self.form)
            self.assertEqual(item["range"]["start"], dict(line=14, character=2))
            self.assertEqual(module_rules.check(source, "CommonModules/А/Ext/Module.bsl"), [])


class ThisObject(unittest.TestCase):
    def left(self, name, rel="CommonModules/Общий/Ext/Module.bsl", code="UnresolvedName", form="Имя '{}' не определено"):
        place = dict(line=0, character=0)
        item = dict(code=code, message=form.format(name), range=dict(start=place, end=place), severity=1)
        return filter_diagnostics(rel, "", [item], None) == [item]

    def test_allowed_in_a_common_module(self):
        for name in ("ЭтотОбъект", "этотобъект", "ThisObject", "THISOBJECT"):
            for form in ("Имя '{}' не определено", "Name '{}' is not defined"):
                self.assertFalse(self.left(name, form=form), name)

    def test_everything_else_stays(self):
        for name in ("ЭтотОбьект", "ЭтотОбъектт", "МойЭтотОбъект", "ЭтаФорма"):
            self.assertTrue(self.left(name), name)
        self.assertTrue(self.left("ЭтотОбъект", "CommonForms/Общая/Ext/Form/Module.bsl"))
        self.assertTrue(self.left("ЭтотОбъект", "Catalogs/Товары/Ext/ManagerModule.bsl"))
        self.assertTrue(self.left("ЭтотОбъект", code="UnresolvedBareCall"))


class FormDataObjectMethod(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.dump = Dump(self.root)
        self.form = "Documents/Заказ/Forms/Карточка/Ext/Form"
        self.owner = "Documents/Заказ/Ext/ObjectModule.bsl"
        self.write(self.owner, "Функция НайтиДубли() Экспорт\nВозврат Истина;\nКонецФункции")
        self.markup("DocumentObject.Заказ")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8-sig")

    def markup(self, kind, name="Данные"):
        self.write(self.form + ".xml", f'<Form><Attributes><Attribute name="{name}">'
                   f'<Type><Type>cfg:{kind}</Type></Type><MainAttribute>true</MainAttribute>'
                   '</Attribute></Attributes></Form>')

    def check(self, *lines, **options):
        return module_rules.check(method(*lines), self.form + "/Module.bsl", self.dump, **options)

    def test_export_and_type(self):
        call = 'Сообщить("😀"); Результат = Данные.НайтиДубли();'
        item, = self.check(call)
        self.assertEqual((item["code"], item["severity"]), ("FormDataObjectMethod", 1))
        self.assertEqual(item["range"]["start"], {"line": 1, "character": call.index("Найти") + 1})
        self.assertIn("РеквизитФормыВЗначение", item["message"])
        self.assertEqual(self.check(call, disabled={"FormDataObjectMethod"}), [])
        self.assertEqual(self.check(call, existing=[dict(item, code="UnresolvedMethodCall")]), [])
        self.markup("DocumentRef.Заказ")
        self.assertEqual(self.check(call), [])
        self.markup("DocumentObject.Другой")
        self.assertEqual(self.check(call), [])
        self.markup("DocumentObject.Заказ")
        self.write(self.owner, "Функция НайтиДубли()\nВозврат Истина;\nКонецФункции")
        self.assertEqual(self.check(call), [])

    def test_silence(self):
        for line in ['// Данные.НайтиДубли()', 'Строка = "Данные.НайтиДубли()";', "Данные.НайтиДубли;",
                     "Объект.Данные.НайтиДубли();", "Данные.Несуществующий();", "Данные.Свойство();",
                     'Данные = РеквизитФормыВЗначение("Данные"); Данные.НайтиДубли();']:
            with self.subTest(line=line):
                self.assertEqual(self.check(line), [])
        for code in ["&НаСервереБезКонтекста\n" + method("Данные.НайтиДубли();"),
                     method("Данные.НайтиДубли();").replace("(Условие)", "(Данные)")]:
            self.assertEqual(module_rules.check(code, self.form + "/Module.bsl", self.dump), [])
        self.write(self.form + ".xml", "<broken>")
        self.assertEqual(self.check("Данные.НайтиДубли();"), [])

    def test_report_and_data_processor(self):
        for kind in ("Report", "DataProcessor"):
            with self.subTest(kind=kind):
                root = kind + "s/Проба"
                self.form = root + "/Forms/Основная/Ext/Form"
                self.markup(kind + "Object.Проба", "Объект")
                self.write(root + "/Ext/ObjectModule.bsl", "Процедура Чтение() Экспорт\nКонецПроцедуры")
                hit, = self.check("Объект.Чтение();")
                self.assertEqual(hit["code"], "FormDataObjectMethod")

    def test_catalog_cache_and_skip_unrelated(self):
        self.form = "Catalogs/Товары/Forms/Item/Ext/Form"
        self.markup("CatalogObject.Товары", "Item")
        self.write("Catalogs/Товары/Ext/ObjectModule.bsl", "Procedure DoSomething() Export\nEndProcedure")
        hit, = self.check("item.DOSomething();")
        self.assertEqual(hit["code"], "FormDataObjectMethod")
        with patch("metadata.xml", side_effect=AssertionError), patch("bsl_dependencies.interface", side_effect=AssertionError):
            self.assertEqual(self.check("item.DOSomething();"), [hit])
        with patch.object(self.dump, "path", side_effect=AssertionError):
            self.assertEqual(module_rules.check(method("item.DOSomething();"), self.owner, self.dump), [])


if __name__ == "__main__":
    unittest.main()
