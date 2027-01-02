"""Method borders and byte-exact edits on synthetic BSL modules."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "ide/packages/desktop/one-c")
)
from form_commands import handler_source
from module_methods import Module, edit, line_breaks

BOM = b"\xef\xbb\xbf"
# Every tricky construction stands next to the edited methods. Endings are mixed on purpose.
PARTS = [
    "// Заголовок модуля\r\n\r\n#Область ОписаниеПеременных\n&НаКлиенте\r\nПерем А, Б Экспорт;\r\n#КонецОбласти\r\n\r\n",
    "#Область ПрограммныйИнтерфейс\r\n\r\n",
    "// Первый метод.\r\n//\r\n",
    '&НаКлиенте\r\n// между директивой и методом\r\n&Вместо("Первый")\r\n'
    'Асинх Процедура Расш_Первый(Знач А = "КонецПроцедуры )",\r\n\tБ = Неопределено) Экспорт\r\n'
    "\t// КонецПроцедуры\r\n"
    '\tТекст = "ВЫБРАТЬ ""КонецПроцедуры""\r\n\t// комментарий "внутри строки\r\n\r\n'
    '\t|\tПроцедура Ложная() // не комментарий\r\n\t|КонецПроцедуры";\r\n'
    "\t#Если Сервер Тогда\r\n\tА.Процедура = 1; А.КонецПроцедуры();\r\n\t#Иначе\r\n\tА = '20200101';\r\n\t#КонецЕсли\r\n"
    "\t#Область Внутри\r\n\t#КонецОбласти\r\nКонецПроцедуры // Расш_Первый()",
    "\r\n\r\n",
    "Function Second(Val X) Export Return X; EndFunction",
    "\n\n#Если Сервер Тогда\r\n",
    "Функция Третья()\n\tВозврат 3;\nКонецФункции;",
    "\n#КонецЕсли\r\n\r\n#КонецОбласти\r\n\r\n#Область Пустая\r\n#КонецОбласти\r\n\r\n",
    '// Тело модуля\r\nА = "Процедура Х()";\nБ = 1;  \r\n\t',
]
TEXT = "".join(PARTS)
RAW = BOM + TEXT.encode()


def change(text, action, name, source=None, **place):
    values = dict(action=action, name=name, **place)
    if source is not None:
        values["source"] = source
    raw = text if isinstance(text, bytes) else text.encode()
    result, lines = edit(raw, values)
    return result.decode(), (lines["startLine"], lines["endLine"])


def shown(text, lines):
    """The same line numbers as in read_module_source."""
    return re.split(r"\r\n|\r|\n", text)[lines[0] - 1 : lines[1]]


class ModuleMethods(unittest.TestCase):
    def test_borders(self):
        module = Module(TEXT)
        self.assertEqual(
            [m.name for m in module.methods], ["Расш_Первый", "Second", "Третья"]
        )
        spans = ["".join(TEXT[slice(*module.lines(m))]) for m in module.methods]
        self.assertEqual(spans, [PARTS[3], PARTS[5], PARTS[7]])
        self.assertEqual(module.methods[0].annotations, ["&НаКлиенте", "&Вместо"])
        self.assertEqual(
            [r.name for r in module.regions],
            ["ОписаниеПеременных", "ПрограммныйИнтерфейс", "Пустая"],
        )

    def test_lone_cr_ends_a_line(self):
        # #649: a lone CR counts as a line break, as in find_usages and find_definition.
        text = (
            "\r&НаКлиенте\rПроцедура Первая()\r\nКонецПроцедуры\n\r\n"
            "Процедура Вторая()\rКонецПроцедуры\r\n"
        )
        self.assertEqual(line_breaks(text), 7)
        for cut in range(len(text) + 1):
            self.assertEqual(line_breaks(text, 0, cut) + line_breaks(text, cut), 7)
        source = "Процедура Вторая()\r\n\tВозврат;\r\nКонецПроцедуры"
        result, lines = change(text, "replace", "Вторая", source)
        self.assertEqual(lines, (6, 8))
        self.assertEqual(shown(result, lines), source.split("\r\n"))

    def test_replace_keeps_other_bytes(self):
        new = '&НаКлиенте\n&После("Первый")\nПроцедура Расш_Первый()\n\tА = 1;\nКонецПроцедуры'
        own = "// Свой комментарий\n" + new
        for source, kept in ((new, PARTS[2]), ("\n" + own + "\n\n", "")):
            with self.subTest(source=source):
                result, lines = change(RAW, "replace", "расш_первый", source)
                expected = "".join(PARTS[:2]) + kept
                text = source.strip().replace("\n", "\r\n")
                self.assertEqual(result, "\ufeff" + expected + text + "".join(PARTS[4:]))
                self.assertEqual(shown(result, lines), text.split("\r\n"))
        # A method keeps its own line ending even in a mixed file.
        result, _ = change(
            RAW, "replace", "Третья", "Функция Третья()\r\nКонецФункции"
        )
        self.assertEqual(
            result.encode(),
            RAW.replace(PARTS[7].encode(), "Функция Третья()\nКонецФункции".encode()),
        )

    def test_add(self):
        new = "// Новый.\nПроцедура Новая()\nКонецПроцедуры"
        text = new.replace("\n", "\r\n")
        result, lines = change(RAW, "add", "Новая", new, after="Расш_Первый")
        self.assertEqual(
            result,
            "\ufeff" + "".join(PARTS[:4]) + "\r\n\r\n" + text + "".join(PARTS[4:]),
        )
        self.assertEqual(shown(result, lines), text.split("\r\n"))
        # Removing the added method restores the module.
        self.assertEqual(change(result.encode(), "delete", "Новая")[0].encode(), RAW)
        for tail in ("\n", "\n\nПроцедура Б()\nКонецПроцедуры", "\r\nА = 1;"):
            old = "Процедура А()\nКонецПроцедуры\r\n" + tail
            added, _ = change(old, "add", "Новая", new, after="А")
            self.assertEqual(change(added, "delete", "Новая")[0], old)

        result, lines = change(RAW, "add", "Новая", new, region="пустая")
        self.assertIn(
            f"#Область Пустая\r\n\r\n{text}\r\n\r\n#КонецОбласти\r\n\r\n// Тело", result
        )
        self.assertEqual(shown(result, lines), text.split("\r\n"))
        result, lines = change(RAW, "add", "Новая", new)
        self.assertIn(f"#КонецЕсли\r\n\r\n{text}\r\n\r\n#КонецОбласти", result)
        self.assertEqual(shown(result, lines), text.split("\r\n"))
        for place, message in (
            (dict(region="ОписаниеПеременных", after="Second"), "одно место"),
            (dict(region="Внутри"), "не найдена"),
            (dict(after="Нет"), "не найден"),
        ):
            with self.subTest(place=place), self.assertRaisesRegex(ValueError, message):
                change(RAW, "add", "Новая", new, **place)

    def test_default_place(self):
        new = "Процедура Б()\nКонецПроцедуры"
        old = new.replace("Б", "А")
        for text, expected in (
            ("", new.replace("\n", "\r\n") + "\r\n"),
            (old, old + "\n\n" + new),
            ("#Если Сервер Тогда\n#КонецЕсли", f"#Если Сервер Тогда\n\n{new}\n\n#КонецЕсли"),
            ("А = 1;\n", new + "\n\nА = 1;\n"),
            ("Перем А;\n\n// Тело\nА = 1;", f"Перем А;\n\n{new}\n\n// Тело\nА = 1;"),
            (
                "Перем А;\n#Область Тело\nА = 1;\n#КонецОбласти",
                f"Перем А;\n\n{new}\n\n#Область Тело\nА = 1;\n#КонецОбласти",
            ),
            ("// Только текст\r", "// Только текст\r\r" + new.replace("\n", "\r") + "\r"),
            # The usual guard of an object module: the body is in its other branch.
            (
                f"#If Server Then\n{old}\n#Else\nRaise 1;\n#EndIf\n",
                f"#If Server Then\n{old}\n\n{new}\n\n#Else\nRaise 1;\n#EndIf\n",
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(change(text, "add", "Б", new)[0], expected)
        for text, place, message in (
            ("А = 1;\n#Область Х\n#КонецОбласти", dict(region="Х"), "до кода тела"),
            ("#Область Х\n#КонецОбласти\nПерем А;", dict(region="Х"), "после объявлений"),
            ("#Область Х\n#КонецОбласти\n" * 2, dict(region="Х"), "несколько раз"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, message):
                change(text, "add", "Б", new, **place)

    def test_conditional_last_method(self):
        first = "Процедура А()\nКонецПроцедуры\n"
        last = "#Если Клиент Тогда\nПроцедура Б()\nКонецПроцедуры\n#КонецЕсли"
        new = "Процедура В()\nКонецПроцедуры"
        for before, after in (
            (first + last, "А = 1;"),
            (last, "А = 1;"),
            ("#If Server Then\n" + first + last, "#Else\nRaise 1;\n#EndIf"),
            ("", "#Если Клиент Тогда\nА = 1;\n#КонецЕсли"),
        ):
            text = (before + "\n" if before else "") + after
            prefix = before + "\n\n" if before else ""
            with self.subTest(handler=True, text=text):
                result = handler_source(text.encode(), "В", True, "НаКлиенте", "")
                self.assertEqual(result.decode(), prefix + "&НаКлиенте\nПроцедура В()\n\t\nКонецПроцедуры\n\n" + after)
            with self.subTest(handler=False, text=text):
                self.assertEqual(change(text, "add", "В", new)[0], prefix + new + "\n\n" + after)

    def test_form_handler_before_module_body(self):
        head = "Перем Порог;\r\nПроцедура А()\r\nКонецПроцедуры"
        body = "// Начальные значения\r\nПорог = 10;"
        raw = BOM + (head + "\r\n\r\n" + body).encode()
        result = handler_source(raw, "Печать", True, "НаКлиенте", "Команда", "server")
        self.assertTrue(result.startswith(BOM + head.encode()))
        self.assertIn("Процедура Печать(Команда)", result.decode())
        self.assertIn("Процедура ПечатьНаСервере()", result.decode())
        self.assertTrue(result.endswith(("\r\n\r\n" + body).encode()))

        raw = "Порог = 10;\n".encode()
        result = handler_source(raw, "ПриОткрытии", True, "НаКлиенте", "Отказ")
        self.assertTrue(result.startswith("&НаКлиенте\nПроцедура ПриОткрытии(Отказ)".encode()))
        self.assertTrue(result.endswith(b"\n\n" + raw))

    def test_form_handler_appended_without_body_or_known_borders(self):
        for text in ("Процедура А()\nКонецПроцедуры\n// Конец", "Процедура А()\n"):
            result = handler_source(text.encode(), "Печать", True, "НаКлиенте", "Команда")
            self.assertTrue(result.startswith((text + "\n\n&НаКлиенте\n").encode()))

    def test_delete(self):
        result, lines = change(RAW, "delete", "Расш_Первый")
        self.assertEqual(result, "\ufeff" + "".join(PARTS[:2] + PARTS[5:]))
        self.assertEqual("\r\n".join(shown(TEXT, lines)), PARTS[2] + PARTS[3])
        result, _ = change(RAW, "delete", "Третья")
        self.assertEqual(result.encode(), RAW.replace((PARTS[7] + "\n").encode(), b""))

    def test_branches_of_a_string(self):
        text = (
            '&ИзменениеИКонтроль("А")\nПроцедура Р_А()\n\tТ = "ВЫБРАТЬ\n#Удаление\n\t|1";\n'
            '#КонецУдаления\n#Вставка\n\t|2";\n#КонецВставки\nКонецПроцедуры\n'
            'Процедура Б()\n\tТ = "А\n#Если Сервер Тогда\n\t|1";\n#Иначе\n\t|2";\n#КонецЕсли\nКонецПроцедуры\n'
        )
        self.assertEqual([m.name for m in Module(text).methods], ["Р_А", "Б"])
        self.assertEqual(
            change(text, "delete", "Б")[0], text[: text.index("Процедура Б")]
        )

    def test_repeated_name(self):
        text = (
            "#Если Сервер Тогда\nПроцедура А()\nКонецПроцедуры\n#Иначе\n"
            "Процедура а()\nКонецПроцедуры\n#КонецЕсли\n"
        )
        source = "Процедура А()\nКонецПроцедуры"
        for action, args in (("replace", [source]), ("delete", [])):
            with (
                self.subTest(action=action),
                self.assertRaisesRegex(ValueError, "несколько раз, строки 2, 5"),
            ):
                change(text, action, "А", *args)
        with self.assertRaisesRegex(ValueError, "уже есть"):
            change(text, "add", "А", source)

    def test_doubtful_source(self):
        good = "Процедура А()\nКонецПроцедуры"
        text = "&НаКлиенте\n" + good
        for source, message in (
            (None, "полный текст"),
            (" \n", "полный текст"),
            (good, "не хватает директив.*&НаКлиенте"),
            (text.replace("А()", "Б()"), 'объявлен метод "Б"'),
            (text + "\n" + good.replace("А", "Б"), "ровно один метод, найдено: 2"),
            ("А = 1;", "ровно один метод, найдено: 0"),
            (text + "\nА = 1;", "вне метода"),
            (text + "\n// хвост", "вне метода"),
            ("Перем А;\n" + text, "вне метода"),
            ("#Область Х\n" + text + "\n#КонецОбласти", "вне метода"),
            ("Процедура А()\n", "строка 1: у метода .* нет окончания"),
            ("Процедура А()\nКонецФункции", "не соответствует виду"),
            ('Процедура А()\nТ = "1;\nКонецПроцедуры', "не закрыта строка"),
            ("Процедура А()\n#Если Сервер Тогда\nКонецПроцедуры", "пересекает границу|не закрыт блок"),
            ("Процедура А(\nКонецПроцедуры", 'не найден символ "\\)"'),
            ("Процедура (А)\nКонецПроцедуры", "неполный заголовок"),
        ):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, message):
                change(text, "replace", "А", source)

    def test_module_without_reliable_borders(self):
        good = "Процедура А()\nКонецПроцедуры\n"
        for text, message in (
            (good + "Процедура Б()\n", "строка 3: у метода"),
            ("Процедура Б()\n" + good, "строка 1: у метода"),
            (good + "КонецПроцедуры", "строка 3: окончание метода без начала"),
            (good + "&НаКлиенте\n", "нет метода"),
            ("&НаКлиенте\n#Область Х\n" + good + "#КонецОбласти", "нет метода"),
            ("#Если Сервер Тогда\nПроцедура А()\n#КонецЕсли\nКонецПроцедуры", "пересекает"),
            (good + "#КонецЕсли", "без начала"),
            (good + "#Область Х", "не закрыт блок"),
            (good + "\t|текст", "без её начала"),
            ("Процедура А() КонецПроцедуры Процедура Б() КонецПроцедуры", "другой код"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, message):
                change(text, "delete", "А")
        with self.assertRaisesRegex(ValueError, "не найден"):
            change(good, "delete", "Б")

    def test_bad_request(self):
        for values in (
            None,
            {},
            dict(action="move", name="А"),
            dict(action="delete", name=1),
            dict(action="delete", name="А", source="x"),
            dict(action="delete", name="А", after="Б"),
            dict(action="delete", name="А", extra=1),
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                edit(b"", values)


if __name__ == "__main__":
    unittest.main()
