"""The query builder reads and writes queries with the CDT 41 core and loses neither meaning nor comments."""

import re
import unittest

from test_module_panel import COMMON, MANAGER, ROOT, Browser, expect, open_module, write
from clean_dump import CATALOG
from test_questions import supported

WEB = ROOT / "ide/packages/desktop/one-c/web"
TABLES = ["Справочник.Книги", "Справочник.Полки", "Документ.Выдача", "РегистрНакопления.Остатки", "РегистрСведений.Цены"]
# Every text is written for this test.
QUERIES = {
    "comments": """// Список книг
ВЫБРАТЬ // только нужное
    К.Ссылка КАК Книга, // сама книга
    // название для печати
    К.Наименование КАК Название
ИЗ
    Справочник.Книги КАК К // основная таблица
ГДЕ
    К.Код <> "//не комментарий;" // строка
    // последнее условие
    И НЕ К.ПометкаУдаления
// конец""",
    "batch": """ВЫБРАТЬ К.Ссылка КАК Книга, К.Полка КАК Полка ПОМЕСТИТЬ Отбор
ИЗ Справочник.Книги КАК К ИНДЕКСИРОВАТЬ ПО Книга // для соединения
; // после разделителя

////////////////////////////////////////////////////////////////////////////////
// Второй запрос
ВЫБРАТЬ О.Книга КАК Книга ИЗ Отбор КАК О
;

УНИЧТОЖИТЬ Отбор
; // хвост""",
    "nested": """ВЫБРАТЬ В.Полка КАК Полка, В.Всего КАК Всего
ИЗ (ВЫБРАТЬ К.Полка КАК Полка, СУММА(К.Страниц) КАК Всего // внутри
    ИЗ Справочник.Книги КАК К СГРУППИРОВАТЬ ПО К.Полка) КАК В
ГДЕ В.Полка В (ВЫБРАТЬ П.Ссылка ИЗ Справочник.Полки КАК П ГДЕ П.Код > 5)""",
    "union": """ВЫБРАТЬ К.Код КАК Код, 1 КАК Вид ИЗ Справочник.Книги КАК К
ОБЪЕДИНИТЬ ВСЕ
// полки
ВЫБРАТЬ П.Код, 2 ИЗ Справочник.Полки КАК П
ОБЪЕДИНИТЬ
ВЫБРАТЬ "", 3
УПОРЯДОЧИТЬ ПО Вид УБЫВ, Код ВОЗР
ИТОГИ КОЛИЧЕСТВО(Код) ПО ОБЩИЕ, Вид""",
    "virtual": """ВЫБРАТЬ О.КоличествоОстаток КАК Осталось, Ц.Цена КАК Цена
ИЗ РегистрНакопления.Остатки.Остатки(&НаДату, Книга В (&Книги)) КАК О
ЛЕВОЕ СОЕДИНЕНИЕ РегистрСведений.Цены.СрезПоследних(, Вид = &Вид) КАК Ц // действующие
ПО О.Книга = Ц.Книга И (Ц.Цена > 0 ИЛИ Ц.Цена ЕСТЬ NULL)""",
    "joins": """ВЫБРАТЬ К.Код КАК Код
ИЗ Справочник.Полки КАК П, Справочник.Книги КАК К
ПРАВОЕ СОЕДИНЕНИЕ Документ.Выдача КАК Д ПО К.Ссылка = Д.Книга
ПОЛНОЕ СОЕДИНЕНИЕ Справочник.Полки КАК Е ПО Е.Ссылка = К.Полка""",
    "sets": """ВЫБРАТЬ К.Полка КАК Полка, К.Автор КАК Автор, КОЛИЧЕСТВО(РАЗЛИЧНЫЕ К.Ссылка) КАК Книг ИЗ Справочник.Книги КАК К
СГРУППИРОВАТЬ ПО ГРУППИРУЮЩИМ НАБОРАМ ((К.Полка, К.Автор), (К.Полка), ()) ИМЕЮЩИЕ КОЛИЧЕСТВО(РАЗЛИЧНЫЕ К.Ссылка) > 1""",
    "append": "ВЫБРАТЬ К.Код КАК Код ДОБАВИТЬ Отбор ИЗ Справочник.Книги КАК К",
    "indexes": """ВЫБРАТЬ К.Код КАК Код, К.Полка КАК Полка ПОМЕСТИТЬ Отбор ИЗ Справочник.Книги КАК К
ИНДЕКСИРОВАТЬ ПО НАБОРАМ ((Код) УНИКАЛЬНО, (Полка, Код))""",
    "unique": "ВЫБРАТЬ К.Код КАК Код ПОМЕСТИТЬ Отбор ИЗ Справочник.Книги КАК К ИНДЕКСИРОВАТЬ ПО Код УНИКАЛЬНО",
    "builder": """ВЫБРАТЬ К.Код КАК Код {ВЫБРАТЬ Код, К.Полка.* КАК Полка} ИЗ Справочник.Книги КАК К
{ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Полки КАК П ПО К.Полка = П.Ссылка} {ГДЕ К.Код, П.Код}
УПОРЯДОЧИТЬ ПО Код {УПОРЯДОЧИТЬ ПО Код} {ИТОГИ ПО Код}""",
    "expressions": """ВЫБРАТЬ РАЗРЕШЕННЫЕ РАЗЛИЧНЫЕ ПЕРВЫЕ 10
ВЫБОР К.Вид КОГДА 1 ТОГДА "а" ИНАЧЕ ЕСТЬNULL(К.Имя, "нет;") КОНЕЦ КАК Имя, ВЫРАЗИТЬ(К.Код КАК СТРОКА(5)) КАК Код,
(К.А + К.Б) * -2 КАК Число, К.Дата МЕЖДУ ДАТАВРЕМЯ(2026, 1, 1) И &Конец КАК Верно ИЗ Справочник.Книги КАК К
ГДЕ (К.А = 1 ИЛИ К.Б = 2) И К.Имя ПОДОБНО "%а" СПЕЦСИМВОЛ "~" И К.Полка В ИЕРАРХИИ (&Полки) И К.Вид ССЫЛКА Справочник.Полки
УПОРЯДОЧИТЬ ПО Имя ИЕРАРХИЯ УБЫВ АВТОУПОРЯДОЧИВАНИЕ ДЛЯ ИЗМЕНЕНИЯ Справочник.Книги""",
    "implicit": "ВЫБРАТЬ * ИЗ Справочник.Книги",
    "lines": """ВЫБРАТЬ В.Имя + "а
;

    б // не комментарий" КАК Имя
ИЗ (ВЫБРАТЬ "Первая\r\n  вторая" КАК Имя) КАК В
ГДЕ В.Имя В (ВЫБРАТЬ П.Имя ИЗ Справочник.Полки КАК П ГДЕ П.Имя = "x
Y")""",
    "lock": """ВЫБРАТЬ Д.Код КАК Код ИЗ Документ.Выдача КАК Д ДЛЯ ИЗМЕНЕНИЯ Документ.Выдача
ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ 1 ДЛЯ ИЗМЕНЕНИЯ УПОРЯДОЧИТЬ ПО Код""",
    "order": "ВЫБРАТЬ К.Дата КАК Дата, К.Код ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО К.Дата, Код ВОЗР",
    "blanks": "ВЫБРАТЬ\u00a0.5 КАК\u00a0Половина",
}
# Text, edit of the first query, expected lines and expected notice.
EDITS = [
    ('ВЫБРАТЬ К.Код // код\n+ "а\nб" КАК Т ИЗ Справочник.Книги КАК К', "q.fields.push({expr: '1', alias: 'Нов'})",
     'К.Код // код\n    + "а\nб" КАК Т,\n    1 КАК Нов', ""),
    ("ВЫБРАТЬ К.А КАК А // сумма\nИЗ Справочник.Книги КАК К ГДЕ К.Имя = &Имя // отбор", "q.fields.push({expr: 'К.Н', alias: 'Нов'})",
     "К.А КАК А, // сумма\n    К.Н КАК Нов\n", ""),
    ("ВЫБРАТЬ К.Б КАК Б ИЗ Справочник.Книги КАК К // книги", "q.where = 'К.Б = 1 // мой'",
     "КАК К // книги\nГДЕ\n    К.Б = 1 // мой", ""),
    ("ВЫБРАТЬ К.Б КАК Б ИЗ Справочник.Книги КАК К", "q.fields[0].expr = 'К.В // мой'", "К.В // мой\n    КАК Б\n", ""),
    ("ВЫБРАТЬ К.А КАК А ИЗ Справочник.Книги КАК К ГДЕ К.Д <= &Кон // по дату\n//И К.Х = 1\nУПОРЯДОЧИТЬ ПО А",
     "q.where = 'К.Д < &Кон2'", "К.Д < &Кон2 // по дату\n\n//И К.Х = 1\nУПОРЯДОЧИТЬ ПО", ""),
    ("ВЫБРАТЬ К.А КАК А ИЗ Справочник.Книги КАК К ГДЕ К.Д = &Кон // дата", "q.where = 'К.Д = НАЧАЛОПЕРИОДА(&К, ДЕНЬ)'",
     "НАЧАЛОПЕРИОДА(&К, ДЕНЬ) // дата", "// дата"),
    ("ВЫБРАТЬ К.А КАК А, // первое\nК.Б КАК Б // второе\nИЗ Справочник.Книги КАК К", "q.fields.shift()",
     "// первое\nВЫБРАТЬ\n    К.Б КАК Б // второе\n", "// первое"),
    ("ВЫБРАТЬ NULL, // первое\nNULL // второе", "q.fields.shift()", "NULL", "// первое; // второе"),
    ("ВЫБРАТЬ К.А КАК А, // первое\nК.Б КАК Б // второе\nИЗ Справочник.Книги КАК К", "q.fields.reverse()", "К.Б КАК Б", "// "),
    ("ВЫБРАТЬ К.Дата ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО Дата", "q.fields[0].alias = 'День'", "УПОРЯДОЧИТЬ ПО\n    День", ""),
    ("ВЫБРАТЬ К.Дата КАК Дата ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО К.Дата", "q.fields[0].alias = 'День'",
     "УПОРЯДОЧИТЬ ПО\n    К.Дата", ""),
    ("ВЫБРАТЬ К.А КАК А ИЗ Справочник.Книги КАК К СГРУППИРОВАТЬ ПО А", "q.fields[0].alias = 'Б'", "СГРУППИРОВАТЬ ПО\n    К.А", ""),
    ("ВЫБРАТЬ К.А КАК А ИЗ Справочник.Книги КАК К СГРУППИРОВАТЬ ПО А", "q.fields[0].expr = 'К.Б'", "СГРУППИРОВАТЬ ПО\n    К.Б", ""),
    ("ВЫБРАТЬ К.А КАК А ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО А ДЛЯ ИЗМЕНЕНИЯ", "q.distinct = true",
     "КАК К\nДЛЯ ИЗМЕНЕНИЯ\n\nУПОРЯДОЧИТЬ ПО\n    А", ""),
    ("ВЫБРАТЬ К.А КАК А ПОМЕСТИТЬ Т ИЗ Справочник.Книги КАК К ИНДЕКСИРОВАТЬ ПО А УПОРЯДОЧИТЬ ПО А", "q.distinct = true",
     "УПОРЯДОЧИТЬ ПО\n    А\n\nИНДЕКСИРОВАТЬ ПО\n    А", ""),
]
# Text and its end as the builder writes it, in one line.
BOOKS = "ВЫБРАТЬ К.А КАК А ИЗ Справочник.Книги КАК К"
WRITTEN = {
    BOOKS + " ГДЕ К.А ИЛИ К.Б И (К.В ИЛИ К.Г И (К.Д ИЛИ К.Е И К.Ж))": "ГДЕ К.А ИЛИ К.Б И (К.В ИЛИ К.Г И (К.Д ИЛИ К.Е И К.Ж))",
    BOOKS + " СГРУППИРОВАТЬ ПО К.А, к.а": "КАК К СГРУППИРОВАТЬ ПО К.А",
    BOOKS + " СГРУППИРОВАТЬ ПО А": "КАК К СГРУППИРОВАТЬ ПО А",
    "ВЫБРАТЬ К.А КАК А {ГДЕ К.Б} ИЗ Справочник.Книги КАК К": "КАК А ИЗ Справочник.Книги КАК К {ГДЕ К.Б}",
    BOOKS + " {ГДЕ К.Б} ГДЕ К.В = 1": "КАК К ГДЕ К.В = 1 {ГДЕ К.Б}",
    "ВЫБРАТЬ К.А КАК А ПОМЕСТИТЬ Т {ВЫБРАТЬ А} ИЗ Справочник.Книги КАК К": "КАК А ПОМЕСТИТЬ Т {ВЫБРАТЬ А} ИЗ Справочник.Книги КАК К",
    "ВЫБРАТЬ К.А КАК А ДОБАВИТЬ Т {ВЫБРАТЬ А} ИЗ Справочник.Книги КАК К": "КАК А ДОБАВИТЬ Т {ВЫБРАТЬ А} ИЗ Справочник.Книги КАК К",
    BOOKS + " ГДЕ (К.А = К.Б) = К.В И (К.Г > 1) В (&Д)": "ГДЕ (К.А = К.Б) = К.В И (К.Г > 1) В(&Д)",
    "ВЫБРАТЬ (К.А = К.Б) = К.В КАК А ИЗ Справочник.Книги КАК К": "ВЫБРАТЬ (К.А = К.Б) = К.В КАК А ИЗ Справочник.Книги КАК К",
}
# A text the builder cannot show and a part of the reason.
TEXT_ONLY = {
    "ВЫБРАТЬ К.Код\nИЗ Справочник.Книги КАК К\nГДЕ (К.Код = 1": "строка 3, колонка 5",
    "ВЫБРАТЬ 1;\n\nВЫБРАТЬ К.Код ИЗ ГДЕ": "строка 3, колонка 18",
    'ВЫБРАТЬ "без конца': "Не закрыта строка",
    "ВЫБРАТЬ К.Код ИЗ Справочник.Нет КАК К": "Таблица не найдена: Справочник.Нет",
    "ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К %Отбор%": "Подстановки",
    "ВЫБРАТЬ ПЕРВЫЕ &Сколько К.Код ИЗ Справочник.Книги КАК К": "задано параметром",
    "ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К УПОРЯДОЧИТЬ ПО К.Имя": "порядка нет среди выбранных: К.Имя",
    "ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Полки КАК П "
    "ЛЕВОЕ СОЕДИНЕНИЕ Документ.Выдача КАК Д ПО П.А = Д.А ПО К.А = П.А": "Соединения внутри соединений",
    BOOKS + " {ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Полки КАК П ПО К.А = П.А ЛЕВОЕ СОЕДИНЕНИЕ Документ.Выдача КАК Д ПО К.А = Д.А}":
        "Несколько соединений в одних скобках",
    BOOKS + " {ГДЕ К.А} {ГДЕ К.Б}": "Раздел построителя",
    # The stack of the browser ends before the text does.
    "ВЫБРАТЬ " + "(" * 20000: "Конструктор не смог обработать запрос",
    "// только комментарий": "нет запроса",
    "ВЫБРАТЬ К.Код КАК Код ИЗ Справочник.Книги КАК К {ГДЕ К.Код // код\n}": "Комментарий внутри {…}",
    "ВЫБРАТЬ 1 КАК А ДЛЯ ИЗМЕНЕНИЯ УПОРЯДОЧИТЬ ПО А ДЛЯ ИЗМЕНЕНИЯ": "Синтаксическая ошибка",
}
EDIT = """([text, edit]) => { const batch = queryModel.read(text, inventory); new Function('q', edit)(batch[0][0]);
    return [queryModel.encode(batch), batch[0].notice]; }"""
# Both forms of a comment in every gap between the words of a query.
GAPS = """text => {
  const words = BslQueryBuilderCore.tokenizeSdbl(text), result = [];
  for (const at of [...words.map(t => t.offset), text.length]) for (const comment of [' // один\\n', '\\n// один\\n// два\\n']) {
    const source = text.slice(0, at) + comment + text.slice(at), batch = queryModel.read(source, inventory);
    for (const s of batch) s.initial = null;
    result.push([source, queryModel.encode(batch), batch.map(s => s.notice).join('')]);
  }
  return result;
}"""
OPEN = "text => { window.batch = queryModel.read(text, inventory); return queryModel.encode(batch); }"
REWRITE = "() => { for (const s of batch) s.initial = null; return [queryModel.encode(batch), batch.map(s => s.notice).join('')]; }"
MEANING = """text => queryModel.read(text, inventory).map(s =>
  JSON.stringify(BslQueryBuilderCore.semanticAst(s.opened.queries)).replace(/\\\\n|\\s/g, '').replace(/"direction":"Asc",/g, ''))"""


def comments(text):
    return re.findall(r"//.*", re.sub(r'"[^"]*"', "", text))


def literals(text):
    return re.findall(r'"[^"]*"', text)


def neighbours(text):
    """The words around the comments, without commas and brackets."""
    before, after = re.split(r"//.*(?:\s*//.*)?", re.sub(r'"[^"]*"', '""', text))
    word = r'""|[\w.&]+|[^\w\s,()]'
    return re.findall(word, before)[-1:], re.findall(word, after)[:1]


class QueryCore(Browser):
    def model(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        for name in ("dcs/query-core.js", "queryModel.js"):
            page.add_script_tag(path=WEB / name)
        page.evaluate("names => { window.inventory = names.map(name => ({name, fields: []})); }", TABLES)
        return page

    def test_parse_write_parse(self):
        page = self.model()
        for name, text in QUERIES.items():
            with self.subTest(name):
                self.assertEqual(page.evaluate(OPEN, text), text)
                written, notice = page.evaluate(REWRITE)
                self.assertEqual(notice, "")
                self.assertEqual(page.evaluate(MEANING, written), page.evaluate(MEANING, text), written)
                self.assertEqual(comments(written), comments(text), written)
                self.assertEqual(literals(written), literals(text), written)
                page.evaluate(OPEN, written)
                self.assertEqual(page.evaluate(REWRITE)[0], written)

    def test_comment_in_any_place(self):
        page = self.model()
        for name in ("nested", "union", "virtual", "joins", "lines", "lock", "order"):
            text = re.sub(r"^// .*\n| // (?!не).*", "", QUERIES[name], flags=re.M)
            meaning = page.evaluate(MEANING, text)
            for source, written, notice in page.evaluate(GAPS, text):
                with self.subTest(name, source=source):
                    self.assertEqual(notice, "")
                    self.assertEqual(comments(written), comments(source), written)
                    self.assertEqual(literals(written), literals(text), written)
                    self.assertEqual(neighbours(written), neighbours(source), written)
                    self.assertEqual(page.evaluate(MEANING, written), meaning, written)

    def test_edits(self):
        page = self.model()
        for text, edit, expected, reason in EDITS:
            with self.subTest(text, edit=edit):
                written, notice = page.evaluate(EDIT, [text, edit])
                self.assertIn(expected, written)
                self.assertEqual(literals(written), literals(text))
                self.assertLessEqual(set(comments(text)), set(comments(written)), written)
                self.assertEqual(len(comments(written)), len(comments(text)) + edit.count("//"))
                self.assertIn(reason, notice)
                self.assertEqual(bool(notice), bool(reason), notice)

    def test_joins_and_new_clauses_are_written_as_read(self):
        page = self.model()
        page.evaluate(OPEN, QUERIES["joins"])
        joins = page.evaluate(REWRITE)[0]
        self.assertRegex(joins, r"Полки КАК П,\s+Справочник.Книги КАК К\s+ПРАВОЕ СОЕДИНЕНИЕ Документ.Выдача")
        for name, part in {"append": "ДОБАВИТЬ Отбор", "unique": "Код УНИКАЛЬНО", "indexes": "НАБОРАМ ((Код) УНИКАЛЬНО, (Полка, Код))",
                           "sets": "НАБОРАМ((К.Полка, К.Автор), (К.Полка), ())"}.items():
            page.evaluate(OPEN, QUERIES[name])
            self.assertIn(part, page.evaluate(REWRITE)[0])

    def test_changed_query_keeps_its_parts(self):
        page = self.model()
        for text, expected in WRITTEN.items():
            with self.subTest(text):
                self.assertEqual(page.evaluate(OPEN, text), text)
                written, notice = page.evaluate(REWRITE)
                self.assertTrue(" ".join(written.split()).endswith(expected), written)
                self.assertEqual(notice, "")

    def test_reason_is_reported(self):
        page = self.model()
        for text, reason in TEXT_ONLY.items():
            with self.subTest(text):
                error = page.evaluate("""text => { try { queryModel.read(text, inventory); return ''; }
                    catch (err) { return err.message; } }""", text)
                self.assertIn(reason, error)
                self.assertIsNone(page.evaluate("text => queryModel.decode(text, inventory)", text))

    def test_edit_keeps_other_queries_and_comments(self):
        page = self.model()
        text = QUERIES["batch"]
        page.evaluate(OPEN, text)
        edited = page.evaluate("() => { batch[1][0].fields[0].alias = 'Том'; return queryModel.encode(batch); }")
        self.assertEqual(edited.split(";")[0], text.split(";")[0])
        self.assertEqual(comments(edited), comments(text))
        self.assertIn("О.Книга КАК Том", edited)
        # A comment of a removed field stays in the query, and a moved query does not swallow the separator.
        page.evaluate(OPEN, QUERIES["comments"] + "\n;\nВЫБРАТЬ 1 КАК Один // один")
        edited = page.evaluate("() => { batch[0][0].fields.shift(); batch.reverse(); return queryModel.encode(batch); }")
        self.assertCountEqual(comments(edited), comments(QUERIES["comments"]) + ["// один"])
        self.assertEqual(len(page.evaluate(MEANING, edited)), 2, edited)

    def test_unfinished_expression_shows_reason_and_keeps_comments(self):
        page = self.model()
        page.evaluate(OPEN, QUERIES["comments"])
        text, notice = page.evaluate("() => { batch[0][0].where = 'К.Код ='; return [queryModel.encode(batch), batch[0].notice]; }")
        self.assertIn("Ожидается выражение", notice)
        self.assertCountEqual(comments(text), comments(QUERIES["comments"]))

    def test_wizard_drafts_cannot_change_a_protected_module(self):
        supported(self.root)
        catalog = (self.root / f"Catalogs/{CATALOG}.xml").read_text("utf-8-sig")
        uid = re.search(r'uuid="([^"]+)"', catalog)[1]
        rules = self.root / "Ext/ParentConfigurations.bin"
        rules.write_bytes(rules.read_bytes().replace(f"1,0,{uid},{uid},".encode(), f"0,0,{uid},{uid},".encode()))
        editable, protected = COMMON, MANAGER
        source = 'Текст = "ВЫБРАТЬ 1 КАК Число";\nФорматЧисла = "ЧДЦ=1";\n'
        for path in (editable, protected):
            write(self.root, path, source)
        original = (self.root / protected).read_bytes()

        with self.session() as page:
            open_module(page, protected)
            page.wait_for_function("active.support === 0 && editor.getRawOptions().readOnly")
            model = page.evaluate("editor.getValue()")
            wizards = (
                ("query", "q", 1, "ВЫБРАТЬ 1 КАК Число", "ВЫБРАТЬ 2 КАК Число"),
                ("format", "f", 2, "ЧДЦ=1", "ЧДЦ=2"),
            )

            def open_wizard(name, shortcut, line):
                page.evaluate("lineNumber => { editor.setPosition({lineNumber, column: 19}); editor.focus(); }", line)
                page.keyboard.press(f"ControlOrMeta+Alt+{shortcut}")
                expect(page.locator(f"#{name}Dialog")).to_be_visible()
                if name == "query":
                    expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
                    page.click("#queryPreview")

            for name, shortcut, line, initial, draft in wizards:
                open_wizard(name, shortcut, line)
                text = page.locator(f"#{name}Text")
                expect(text).to_have_value(initial)
                expect(page.locator(f"#{name}Apply")).to_be_hidden()
                text.fill(draft)
                text.press("Control+Enter")
                expect(page.locator(f"#{name}Dialog")).to_be_visible()
                expect(text).to_have_value(draft)
                page.locator(f"#{name}Cancel").click()
                expect(page.locator(f"#{name}Dialog")).to_be_hidden()
                self.assertEqual(page.evaluate("editor.getValue()"), model)
                self.assertFalse(page.evaluate("active.dirty"))
            self.assertEqual((self.root / protected).read_bytes(), original)

            open_module(page, editable)
            page.wait_for_function("!editor.getRawOptions().readOnly")
            for name, shortcut, line, initial, draft in wizards:
                open_wizard(name, shortcut, line)
                page.locator(f"#{name}Text").fill(draft)
                apply = page.locator(f"#{name}Apply")
                expect(apply).to_be_visible()
                apply.click()
                expect(page.locator(f"#{name}Dialog")).to_be_hidden()
                self.assertIn(draft, page.evaluate("editor.getValue()"))

    def test_module_comments_between_query_lines(self):
        comments = '\t// | "пропуск\n    // ещё ""'
        query = f'ВЫБРАТЬ\n{comments}\n\t|""a//b"" КАК Имя\n\t|// пояснение'
        write(self.root, COMMON, f'Текст = "{query}";\nДругой = "ВЫБРАТЬ 2";\n')
        with self.session() as page:
            open_module(page, COMMON)
            before = page.evaluate("editor.getValue()").replace("\r\n", "\n")
            text = page.locator("#queryText")

            def open_at(line):
                page.evaluate("lineNumber => { editor.setPosition({lineNumber, column: 12}); editor.focus(); }", line)
                page.keyboard.press("ControlOrMeta+Alt+q")
                expect(page.locator("#queryDialog")).to_be_visible()
                expect(page.locator("#queryApply")).to_be_enabled()

            open_at(4)
            expected = 'ВЫБРАТЬ\n"a//b" КАК Имя\n// пояснение'
            expect(text).to_have_value(expected)
            page.click("#queryPreview")
            text.fill(expected.replace("Имя", "Код"))
            page.click("#queryApply")
            self.assertEqual(page.evaluate("editor.getValue()").replace("\r\n", "\n"), before.replace("Имя", "Код"))
            open_at(6)
            expect(text).to_have_value("ВЫБРАТЬ 2")
            page.click("#queryCancel")
            open_at(1)
            page.click("#queryPreview")
            text.fill("ВЫБРАТЬ 3")
            page.click("#queryApply")
            self.assertIn(f'\n{comments}\n\t"ВЫБРАТЬ 3";', page.evaluate("editor.getValue()").replace("\r\n", "\n"))

    def test_dialog(self):
        query = f"ВЫБРАТЬ\n\t|\tТ.Ссылка КАК Ссылка // ссылка\n\t|ИЗ\n\t|\tСправочник.{CATALOG} КАК Т\n\t|ГДЕ\n\t|\tТ.Ссылка В (&А)"
        write(self.root, COMMON, f'Процедура Проверка()\n\tТекст = "{query}";\nКонецПроцедуры\n')
        with self.session() as page:
            open_module(page, COMMON)
            before = page.evaluate("editor.getValue()")

            def open_query():
                page.evaluate("editor.setPosition({lineNumber: 2, column: 16}); editor.focus()")
                page.keyboard.press("ControlOrMeta+Alt+q")  # Monaco takes Cmd instead of Ctrl on macOS.
                expect(page.locator("#queryDialog")).to_be_visible()
                # The fields of the previous opening stay on the page until the tables are read.
                expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()

            text, message = page.locator("#queryText"), page.locator("#queryMessage")
            open_query()
            expect(page.locator("#querySelected .expr")).to_have_value("Т.Ссылка")
            page.click("#queryPreview")
            source = text.input_value()
            text.fill(f"ВЫБРАТЬ Т. ИЗ Справочник.{CATALOG} КАК Т // подсказки")
            text.evaluate("e => e.setSelectionRange(10, 10)")
            text.press("Control+Space")
            expect(page.locator("#queryHints").get_by_role("option", name="Ссылка", exact=True)).to_be_visible()
            page.keyboard.press("Escape")
            broken = source + "\n\tИ (Т.Ссылка = &А // скобка"
            text.fill(broken)
            page.click("#queryParse")
            expect(message).to_have_text(re.compile(r"Исходный текст не изменён\. Не закрыта скобка.*строка 7, колонка 4"))
            expect(text).to_have_value(broken)
            page.click("#queryCancel")
            self.assertEqual(page.evaluate("editor.getValue()"), before)

            open_query()
            # The event of the closing comes when the dialog is open again.
            page.evaluate("""() => new Promise(done => {
                queryDialog.addEventListener('close', () => setTimeout(done), {once: true});
                queryCancel.click();
                editor.getAction('one-c.query').run();
            })""")
            expect(page.locator("#queryWorkspace:not([inert])")).to_be_visible()
            page.locator("#querySelected .expr").focus()
            page.locator("#querySelected .alias").fill("Объект")
            expect(text).to_have_value(re.compile(r"Т\.Ссылка КАК Объект // ссылка\n"))
            page.click("#queryApply")
            self.assertIn("КАК Объект // ссылка", page.evaluate("editor.getValue()"))

            # The core writes the condition without a space before the bracket, and it is still a field and a value.
            self.assertIn("Т.Ссылка В(&А)", page.evaluate("editor.getValue()"))
            open_query()
            page.click("#queryWhereTab")
            expect(page.locator('#queryDialog .predicate select[aria-label="Сравнение"]:visible')).to_have_value("В")


if __name__ == "__main__":
    unittest.main()
