"""The query text is laid out without a change of its words, and the check reports only certain mistakes."""

import re
import unittest

from test_module_panel import COMMON, Browser, expect, open_module, write
from test_query_core import QUERIES, TEXT_ONLY, WEB, WRITTEN, comments, literals
from clean_dump import CATALOG

# Every text is written for this test.
SOURCE = """ВЫБРАТЬ РАЗРЕШЕННЫЕ ПЕРВЫЕ 10 К.Код КАК Код, // код
ВЫБОР КОГДА К.А = 1 И К.Б МЕЖДУ 1 И 2 ТОГДА -1 ИНАЧЕ 2 КОНЕЦ КАК Вид, Т.Сумма * -1, КОЛИЧЕСТВО( * ) ИЗ Справочник.Книги КАК К
{ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Полки КАК Т ПО К.Полка=Т.Ссылка И Т.А = 2} ГДЕ (К.А = 1 ИЛИ К.Б = 2)
// отбор
И К.Полка В (ВЫБРАТЬ П.Ссылка ИЗ Справочник.Полки КАК П) {ГДЕ К.Код} СГРУППИРОВАТЬ ПО К.Код ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ 1, "а
  б" УПОРЯДОЧИТЬ ПО Код УБЫВ ИТОГИ ПО ОБЩИЕ;УНИЧТОЖИТЬ  Т // конец"""
RESULT = """ВЫБРАТЬ РАЗРЕШЕННЫЕ ПЕРВЫЕ 10
    К.Код КАК Код, // код
    ВЫБОР
        КОГДА К.А = 1
                И К.Б МЕЖДУ 1 И 2
            ТОГДА -1
        ИНАЧЕ 2
    КОНЕЦ КАК Вид,
    Т.Сумма * -1,
    КОЛИЧЕСТВО(*)
ИЗ
    Справочник.Книги КАК К
        {ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Полки КАК Т
        ПО К.Полка = Т.Ссылка
            И Т.А = 2}
ГДЕ
    (К.А = 1
            ИЛИ К.Б = 2)
    // отбор
    И К.Полка В
            (ВЫБРАТЬ
                П.Ссылка
            ИЗ
                Справочник.Полки КАК П)
{ГДЕ
    К.Код}

СГРУППИРОВАТЬ ПО
    К.Код

ОБЪЕДИНИТЬ ВСЕ

ВЫБРАТЬ
    1,
    "а
  б"

УПОРЯДОЧИТЬ ПО
    Код УБЫВ
ИТОГИ ПО
    ОБЩИЕ
;

УНИЧТОЖИТЬ Т // конец"""
# Names made by the code of a module keep their parts together, and separate words stay separate.
PARTS = "ВЫБРАТЬ Т.%1 КАК Поле%1 , &Поля ИЗ Документ.%2 КАК Т %3 ГДЕ Т.А=&Б%1"
# A text, the place of the mistake, a part of the message and the correction.
MISTAKES = [
    ("ВЫБРАТЬ К.Нзвание ИЗ Справочник.Книги КАК К", "Нзвание", "Поле не найдено", "Название"),
    ("ВЫБРАТЬ К.Ничего ИЗ Справочник.Книги КАК К", "Ничего", "Поле не найдено", None),
    ("ВЫБРАТЬ К.Koд ИЗ Справочник.Книги КАК К", "Koд", "Поле не найдено", "Код"),
    ("ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К ГДЕ Нечто = 1", "Нечто", "Поле не найдено", None),
    ("ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К ГДЕ П.Код = 1", "П", "Нет таблицы с псевдонимом", None),
    ("ВЫБРАТЬ Книг.Код ИЗ Справочник.Книги КАК Книги", "Книг", "Нет таблицы с псевдонимом", "Книги"),
    ("ВЫБРАТЬ К.Код ИЗ Справочник.Книга КАК К", "Книга", "Таблица не найдена", "Книги"),
    ("ВЫБРАТЬ К.Код ИЗ Спавочник.Книги КАК К", "Спавочник", "Таблица не найдена", "Справочник"),
    ("ВЫБРАТЬ К.Город ИЗ Справочник.Книги.Тираж КАК К", "Тираж", "Таблица не найдена", "Тиражи"),
    ("ВЫБРАТЬ К.Тиражи.(Горд) ИЗ Справочник.Книги КАК К", "Горд", "Поле не найдено", "Город"),
    ("ВЫБРАТЬ А.Нету ИЗ Справочник.Книги.Тиражи КАК А", "Нету", "Поле не найдено", None),
    ("ВЫБРАТЬ ЗНАЧЕНИЕ(Перечисление.Виды.Проз) КАК А", "Проз", "Нет в метаданных", "Проза"),
    ("ВЫБРАТЬ К.Ссылка ССЫЛКА Справочник.Кнги ИЗ Справочник.Книги КАК К", "Кнги", "Нет в метаданных", "Книги"),
    ("ВЫБРАТЬ К.Код КАК Код ПОМЕСТИТЬ Т ИЗ Справочник.Книги КАК К; ВЫБРАТЬ Т.Название ИЗ Т КАК Т", "Название ИЗ Т", "Поле не найдено", None),
    ("ВЫБРАТЬ В.Б ИЗ (ВЫБРАТЬ 1 КАК А) КАК В", "Б ИЗ", "Поле не найдено", None),
    ("ВЫБРАТЬ К.Имя КАК Код1, К.Код КАК Код2 ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Код3", "Код3", "Поле не найдено", None),
    ("ВЫБРАТЬ К.Имя КАК Город ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Горд", "Горд", "Поле не найдено", "ПО Город"),
    ("ВЫБРАТЬ К.Имя КАК Город ИЗ Справочник.Книги КАК К СГРУППИРОВАТЬ ПО Горд", "Горд", "Поле не найдено", None),
    ("ВЫБРАТЬ К.Полка.Имя КАК Имя ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Имя1", "Имя1", "Поле не найдено", "ПО Имя"),
    ("ВЫБРАТЬ К.Полка.Город КАК А ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Горд", "Горд", "Поле не найдено", None),
    ("ВЫБРАТЬ К.Полка.Имя ИЗ Справочник.Книги КАК К ГДЕ ПолкаИмя = 1", "ПолкаИмя", "Поле не найдено", None),
    ("ВЫБРАТЬ К.Имя ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Поле1", "Поле1", "Поле не найдено", None),
    ("ВЫБРАТЬ 1 КАК А, 2 КАК Б ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ 1", "ВЫБРАТЬ 1", "в первом запросе 2, в этом 1", None),
    ("ВЫБРАТЬ 1 КАК А, 2 КАК а", "а", 'Псевдоним поля "а" повторяется', None),
    ("ВЫБРАТЬ 1 ИЗ Справочник.Книги КАК К, Справочник.Полки КАК К", "К", 'Псевдоним таблицы "К" повторяется', None),
    ("ВЫБРАТЬ К.Код, ИЗ Справочник.Книги КАК К", "ИЗ", "Ожидается выражение", "Код ИЗ"),
    ("ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К ГДЕ К.Код != 1", "!=", "пишут", "Код <> 1"),
    ("ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К ГДЕ К.Код == 1", "= 1", "Ожидается выражение", "Код = 1"),
    ("ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К СГРУПИРОВАТЬ ПО К.Код", "СГРУПИРОВАТЬ", "Синтаксическая ошибка", "К СГРУППИРОВАТЬ ПО"),
    ("ВЫБРАТЬ 1 КАК А\nВЫБРАТЬ 2 КАК Б", "ВЫБРАТЬ 2", "Между запросами", "А;\nВЫБРАТЬ"),
    ("ВЫБРАТЬ (1 + 2)) КАК А", ") КАК", "Лишняя закрывающая скобка", "2) КАК"),
    ("ВЫБРАТЬ (1 + 2 КАК А", "КАК", "скобка открыта в строке 1", None),
    ("ВЫБРАТЬ (1 + 2", "(", "Не закрыта скобка", None),
    ('ВЫБРАТЬ 1; ВЫБРАТЬ "без конца', '"без', "Не закрыта строка", None),
    ("ВЫБРАТЬ 1 + ; ВЫБРАТЬ 2 +", " ;", "Ожидается выражение", None),
]
# The platform accepts these texts, or a part of them is not known here.
CORRECT = [
    *QUERIES.values(), *WRITTEN,
    "ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО К.Название",
    "ВЫБРАТЬ К.Полка.Код.Что, К.Область, К.Представление, К.Тиражи.(Город) ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Город",
    "ВЫБРАТЬ НАЧАЛОПЕРИОДА(Код, МЕСЯЦ), ВЫРАЗИТЬ(Код КАК СТРОКА(5)) ИЗ Справочник.Книги КАК К ГДЕ Справочник.Книги.Код = 1",
    "ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К ГДЕ 1 В (ВЫБРАТЬ 1 ИЗ Справочник.Полки КАК П ГДЕ П.Ссылка = К.Полка И Название = 1)",
    "ВЫБРАТЬ О.КоличествоОстаток, О.Книга ИЗ РегистрНакопления.Остатки.Остатки(, Книга.Код = 1) КАК О",
    "ВЫБРАТЬ Т.Любое ИЗ ИзМенеджера КАК Т ЛЕВОЕ СОЕДИНЕНИЕ &Таблица КАК Б ПО Т.А = Б.Любое",
    "ВЫБРАТЬ * ПОМЕСТИТЬ Т ИЗ Справочник.Книги КАК К; ВЫБРАТЬ Т.Любое ИЗ Т КАК Т",
    "ВЫБРАТЬ 1 КАК А ПОМЕСТИТЬ Т ИНДЕКСИРОВАТЬ ПО 1",
    "ВЫБРАТЬ ВЫРАЗИТЬ(К.Полка КАК Справочник.Полки).Код ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Код",
    "ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К ВНУТРЕНЕЕ СОЕДИНЕНИЕ Справочник.Полки КАК П ПО К.Полка = П.Ссылка",
    "ВЫБРАТЬ К.Код, &Поля ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Чужое",
    "ВЫБРАТЬ А ИЗ (ВЫБРАТЬ 1 КАК А)",
    "ВЫБРАТЬ А ИЗ (ВЫБРАТЬ 1 КАК А), (ВЫБРАТЬ 2 КАК Б) ГДЕ 1 В (ВЫБРАТЬ В ИЗ (ВЫБРАТЬ 1 КАК В))",
    "ВЫБРАТЬ К.Имя, К.Полка.Имя ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Имя1",
    "ВЫБРАТЬ К.Полка.Имя, КОЛИЧЕСТВО(*) ИЗ Справочник.Книги КАК К СГРУППИРОВАТЬ ПО К.Полка.Имя УПОРЯДОЧИТЬ ПО Поле1 ИТОГИ ПО ПолкаИмя",
    "ВЫБРАТЬ К.Полка.Имя ИЗ Справочник.Книги КАК К ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО ПолкаИмя",
    "ВЫБРАТЬ Т.Любое ИЗ БизнесПроцесс.Заявка.Точки КАК Т",
    "ВЫБРАТЬ %1 ПЕРВЫЕ 1 К.Нету ИЗ Справочник.Книги КАК К %2",
]
# The texts of TEXT_ONLY that are mistakes, the others only cannot be shown by the builder.
BROKEN = {text for text, reason in TEXT_ONLY.items() if re.search("колонка|Не закрыта|Синтаксическая", reason)}
MODEL = """() => {
  const group = (type, names, more) => ({type, kind: 'group', children: names.map(label => ({label, kind: type, ...more}))});
  const books = group('Attribute', 'Название Автор Полка Страниц Вид Имя А Б В Г Д Е Ж Н Х Цена Дата'.split(' '));
  const shelves = group('Attribute', ['А', 'Имя']);
  const table = (name, kind, ...children) => ({name, node: {kind, label: name.split('.')[1], children}});
  window.inventory = [
    table('Справочник.Книги', 'Catalog', books, group('TabularSection', ['Тиражи'], {children: [group('Attribute', ['Город'])]})),
    table('Справочник.Полки', 'Catalog', shelves),
    table('Документ.Выдача', 'Document', group('Attribute', ['Книга', 'А'])),
    table('БизнесПроцесс.Заявка', 'BusinessProcess', group('Attribute', ['А'])),
    table('Перечисление.Виды', 'Enum', group('EnumValue', ['Проза', 'Стихи'])),
    table('РегистрНакопления.Остатки', 'AccumulationRegister', group('Dimension', ['Книга']), group('Resource', ['Количество'])),
    table('РегистрСведений.Цены', 'InformationRegister', group('Dimension', ['Книга', 'Вид']), group('Resource', ['Цена'])),
  ];
  window.bslContext = {expandMetadata: async node => node.children};
  window.find = (text, complete = true) => queryCheck.check(text, {inventory, complete, common: ['Область']})
    .then(({findings}) => findings.map(f => ({...f, fixed: f.fix && queryCheck.edit(text, f.fix)})));
}"""


class QueryCheck(Browser):
    def model(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        for name in ("dcs/query-core.js", "queryModel.js", "queryMetadata.js", "queryCheck.js"):
            page.add_script_tag(path=WEB / name)
        page.evaluate(MODEL)
        return page

    def test_layout_moves_only_blanks(self):
        page = self.model()

        def words(text):
            return re.findall(r'//.*|"[^"]*"|\w+|[^\s\w]', text)

        self.assertEqual(page.evaluate("queryCheck.layout", SOURCE), RESULT)
        for text in [*QUERIES.values(), *WRITTEN, SOURCE, PARTS, "", "// один\n\n// два"]:
            with self.subTest(text):
                result = page.evaluate("text => queryCheck.layout(text)", text)
                self.assertEqual(words(result), words(text))
                self.assertEqual(comments(result), comments(text))
                self.assertEqual(literals(result), literals(text))
                self.assertEqual(page.evaluate("text => queryCheck.layout(text)", result), result)
        self.assertEqual(page.evaluate("text => queryCheck.layout(text)", PARTS),
                         "ВЫБРАТЬ\n    Т.%1 КАК Поле%1,\n    &Поля\nИЗ\n    Документ.%2 КАК Т %3\nГДЕ\n    Т.А = &Б%1")

    def test_layout_refuses_a_broken_text(self):
        page = self.model()
        for text in ("ВЫБРАТЬ (1", 'ВЫБРАТЬ "а'):
            error = page.evaluate("text => { try { return queryCheck.layout(text); } catch (err) { return err.message; } }", text)
            self.assertIn("Сначала исправьте ошибку. Не закрыта", error)

    def test_mistakes(self):
        page = self.model()
        for text, place, message, fix in MISTAKES:
            with self.subTest(text):
                found = page.evaluate("text => find(text)", text)
                item = next((x for x in found if message in x["message"]), None)
                self.assertIsNotNone(item, found)
                self.assertTrue(text[item["at"]:].startswith(place), text[item["at"]:])
                self.assertEqual(bool(item.get("fixed")), bool(fix), item)
                if fix:
                    self.assertIn(fix, re.sub(" +", " ", item["fixed"]))
                    self.assertEqual(page.evaluate("text => find(text)", item["fixed"]), [])

    def test_places_in_a_batch(self):
        page = self.model()
        # Every query of the batch is read alone, the places belong to the whole text.
        first = "ВЫБРАТЬ К.Нзвание // нет\nИЗ Справочник.Книги КАК К\n;\n"
        for text, message in ((first + "  ВЫБРАТЬ К.Koд\nИЗ Справочник.Книги КАК К ГДЕ К.Код != 1", None),
                              (first + "  ВЫБРАТЬ (1 + 2 КАК А", "скобка открыта в строке 4, колонке 11"),
                              (first + "  ВЫБРАТЬ\n(1 + 2 КАК А", "скобка открыта в строке 5, колонке 1)")):
            for end in ("\n", "\r\n"):
                source = text.replace("\n", end)
                with self.subTest(source):
                    found = page.evaluate("text => find(text)", source)
                    self.assertEqual([source[x["at"]:x["at"] + x["length"]] for x in found],
                                     ["Нзвание", "КАК"] if message else ["Нзвание", "Koд", "!="])
                    self.assertIn(message or "", found[1]["message"])
                    # One correction after another, until nothing is left.
                    for left in range(len(found) - 1, 0 if message else -1, -1):
                        found = page.evaluate("text => find(text)", found[0]["fixed"])
                        self.assertEqual(len(found), left)
                    if not message:
                        laid = page.evaluate("text => queryCheck.layout(text)", source)
                        self.assertEqual(laid, page.evaluate("text => queryCheck.layout(text)", text))
                        self.assertNotIn("\r", laid)

    def test_large_batch(self):
        # The time grows with the length of the text: up to 2 seconds on a busy machine.
        # When it grew faster, each part took more than 10 seconds even on a free one.
        layout, check, found = self.model().evaluate("""async () => {
            const text = Array(2000).fill('ВЫБРАТЬ К.Код КАК Код, К.Нету ИЗ Справочник.Книги КАК К ГДЕ К.Код = 1').join(';\\n');
            const from = performance.now();
            queryCheck.layout(text);
            const middle = performance.now(), found = await find(text);
            return [middle - from, performance.now() - middle, found.length];
        }""")
        self.assertEqual(found, 2000)
        self.assertLess(layout, 5000)
        self.assertLess(check, 5000)

    def test_correct_texts_have_no_findings(self):
        page = self.model()
        for text in CORRECT:
            with self.subTest(text):
                self.assertEqual(page.evaluate("text => find(text)", text), [])

    def test_metadata_is_checked_only_when_complete(self):
        page = self.model()
        text = "ВЫБРАТЬ К.Нету ИЗ Справочник.Нет КАК К ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Книги КАК Б ПО Б.Нету = 1"
        self.assertEqual(len(page.evaluate("text => find(text)", text)), 2)
        self.assertEqual(page.evaluate("text => find(text, false)", text), [])
        for refused in TEXT_ONLY:
            with self.subTest(refused):
                found = page.evaluate("text => find(text, false)", refused)
                self.assertEqual(bool(found), refused in BROKEN, found)

    def test_dialog(self):
        lines = "".join(f"\n\t|\t// {n}" for n in range(60))
        query = (f"ВЫБРАТЬ Т.Ссылка КАК Ссылка, // ссылка\n\t|Т.НаименованиПолное КАК Имя ИЗ Справочник.{CATALOG} КАК Т{lines}"
                 "\n\t|ГДЕ Т.КомментарийЯзык1 = 1 И Т.Чужое = 2")
        write(self.root, COMMON, f'Процедура Проверка()\n\tТекст = "{query}";\nКонецПроцедуры\n')
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("editor.setPosition({lineNumber: 2, column: 16}); editor.focus()")
            page.keyboard.press("ControlOrMeta+Alt+q")  # Monaco takes Cmd instead of Ctrl on macOS.
            expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
            text, message = page.locator("#queryText"), page.locator("#queryMessage")
            rows, revert = page.locator("#queryFindings .qfinding"), page.locator("#queryRevert")
            source = text.input_value()

            page.click("#queryVerify")
            expect(message).to_have_text("Найдено ошибок: 2.")
            expect(text).to_have_value(source)
            rows.nth(1).get_by_role("button", name="Строка 63. Поле не найдено").click()
            self.assertEqual(text.evaluate("e => [e.value.slice(e.selectionStart, e.selectionEnd), document.activeElement === e, e.scrollTop > 0]"),
                             ["Чужое", True, True])
            # The user sees both lines before the correction.
            expect(rows.first.locator("del")).to_contain_text("Т.НаименованиПолное КАК Имя")
            expect(rows.first.locator("ins")).to_contain_text("Т.НаименованиеПолное КАК Имя")
            rows.first.get_by_role("button", name="Исправить").click()
            fixed = source.replace("НаименованиПолное", "НаименованиеПолное")
            expect(text).to_have_value(fixed)
            expect(message).to_have_text("Найдено ошибок: 1.")
            expect(page.locator("#queryHints")).to_have_count(0)

            page.click("#queryFormat")
            expect(message).to_have_text('Изменены только пробелы и переносы строк. Для возврата к полям нажмите "Разобрать текст".')
            laid = text.input_value()
            self.assertIn("ВЫБРАТЬ\n    Т.Ссылка КАК Ссылка, // ссылка\n    Т.НаименованиеПолное КАК Имя\nИЗ", laid)
            self.assertEqual(comments(laid), comments(source))
            self.assertEqual(rows.count() and rows.first.is_visible(), False)
            page.click("#queryFormat")
            expect(message).to_have_text("Отступы уже расставлены.")
            text.press("ControlOrMeta+z")
            expect(text).to_have_value(fixed)
            text.press("ControlOrMeta+z")
            expect(text).to_have_value(source)
            page.click("#queryFormat")
            revert.click()
            expect(text).to_have_value(source)
            expect(revert).to_be_hidden()

            # The suggestions still open while typing.
            text.evaluate("e => { e.focus(); e.setSelectionRange(e.value.length, e.value.length); }")
            text.press_sequentially(" И Т.Наим")
            expect(page.locator("#queryHints").get_by_role("option", name="НаименованиеПолное", exact=True)).to_be_visible()
            page.keyboard.press("Escape")
            # The field scrolls to the caret after the letter. The list stays, and leaves together with the caret.
            text.evaluate("e => e.scrollTop = 0")
            page.wait_for_timeout(100)
            text.press_sequentially("е")
            page.wait_for_function("document.querySelector('#queryText').scrollTop > 0")
            page.wait_for_timeout(300)
            expect(page.locator("#queryHints")).to_be_visible()
            text.evaluate("e => e.scrollTop = 0")
            expect(page.locator("#queryHints")).to_have_count(0)
            text.fill("ВЫБРАТЬ (1")
            page.click("#queryFormat")
            expect(message).to_have_text(re.compile(r"^Текст не изменён\. Сначала исправьте ошибку\. Не закрыта скобка"))
            expect(text).to_have_value("ВЫБРАТЬ (1")
            text.fill("ВЫБРАТЬ " + ", ".join(f"Т.Чужое{n}" for n in range(101)) + f" ИЗ Справочник.{CATALOG} КАК Т")
            page.click("#queryVerify")
            expect(message).to_have_text("Найдено ошибок: 101. Показаны первые 100.")
            expect(rows).to_have_count(100)

            # Another opening starts from the module, nothing of the last one comes back.
            page.click("#queryFormat")
            page.click("#queryVerify")
            page.click("#queryCancel")
            expect(page.locator("#queryDialog")).to_be_hidden()
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+Alt+q")
            expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
            expect(text).to_have_value(source)
            expect(page.locator("#queryFindings")).to_be_hidden()
            expect(revert).to_be_hidden()
            text.press("ControlOrMeta+z")
            expect(text).to_have_value(source)
            page.click("#queryFormat")
            page.click("#queryParse")
            expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
            page.click("#queryApply")
            self.assertIn("\t|    Т.Ссылка КАК Ссылка, // ссылка", page.evaluate("editor.getValue()"))


if __name__ == "__main__":
    unittest.main()
