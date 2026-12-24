"""The diagram of a query batch links every temporary table to the query that has made it."""

import re
import unittest

from test_module_panel import COMMON, Browser, expect, open_module, write
from test_query_core import WEB
from clean_dump import CATALOG

A = "ВЫБРАТЬ К.Код КАК Код ПОМЕСТИТЬ А ИЗ Справочник.Книги КАК К"
READ = "ВЫБРАТЬ Т.Код КАК Код ИЗ А КАК Т"
DROP = "УНИЧТОЖИТЬ А"
# Queries of a batch, links as "from>to" (a name is a table from outside, a sign after it is not a read) and errors.
CASES = {
    "created before": ([A, READ, READ], ["1>2", "1>3"], []),
    "case of letters": ([A, READ.replace("ИЗ А", "ИЗ а")], ["1>2"], []),
    "read before it is created": ([READ, A], ["А>1"], []),
    "outside": ([READ, READ], ["А>1", "А>2"], []),
    "destroyed and created again": ([A, READ, DROP, A, READ], ["1>2", "1>3-", "4>5"], []),
    "read after it is destroyed": ([A, DROP, READ], ["1>2-"], ["3: Таблица А уже уничтожена в запросе 2."]),
    "destroyed twice": ([A, DROP, DROP], ["1>2-"], ["3: Таблица А уже уничтожена в запросе 2."]),
    "destroyed from outside": ([DROP, A, READ], ["А>1-", "2>3"], []),
    "created twice": ([A, READ, A, READ], ["1>2", "3>4"], ["3: Таблица уже создана в запросе 1 и не уничтожена."]),
    "created from the table of the same name": ([A, DROP, "ВЫБРАТЬ 1 КАК Код ПОМЕСТИТЬ А ИЗ А КАК Т"], ["1>2-"],
                                                ["3: Таблица А уже уничтожена в запросе 2."]),
    "added": ([A, "ВЫБРАТЬ 1 КАК Код ДОБАВИТЬ А ИЗ Справочник.Полки КАК П", READ], ["1>2+", "2>3"], []),
    "union, nested query, condition and parameter": (
        [A, A.replace("ПОМЕСТИТЬ А", "ПОМЕСТИТЬ Б"), A.replace("ПОМЕСТИТЬ А", "ПОМЕСТИТЬ В"), A.replace("ПОМЕСТИТЬ А", "ПОМЕСТИТЬ Г"),
         "ВЫБРАТЬ 1 ИЗ (ВЫБРАТЬ Т.Код КАК Код ИЗ А КАК Т) КАК Т ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ 2 ИЗ Справочник.Полки КАК П "
         "ЛЕВОЕ СОЕДИНЕНИЕ Б КАК Б ПО П.Код = Б.Код ГДЕ П.Код В (ВЫБРАТЬ Т.Код ИЗ В КАК Т)",
         "ВЫБРАТЬ 1 ИЗ РегистрНакопления.Остатки.Остатки(, Книга В (ВЫБРАТЬ Т.Код ИЗ Г КАК Т)) КАК О"],
        ["1>5", "2>5", "3>5", "4>6"], []),
    "builder": ([A, "ВЫБРАТЬ К.Код ИЗ Справочник.Книги КАК К {ГДЕ К.Код В (ВЫБРАТЬ Т.Код ИЗ А КАК Т) КАК Отбор}"], ["1>2"], []),
    "not temporary": (["ВЫБРАТЬ 1 ПОМЕСТИТЬ Книги", "ВЫБРАТЬ 1 ИЗ &Книги КАК П, Константы КАК К, Справочник.Книги КАК С"], [], []),
    # These texts have no tree.
    "names with substitutions": (
        [A.replace("ПОМЕСТИТЬ А", "ПОМЕСТИТЬ А%1"), READ.replace("ИЗ А", "ИЗ А%1") + " %2", READ + " %2", "УНИЧТОЖИТЬ А%1", "ВЫБРАТЬ 1 ИЗ #Б КАК Т"],
        ["1>2", "1>4-", "А>3"], []),
    "list of tables with a substitution": (
        [A, A.replace("ПОМЕСТИТЬ А", "ПОМЕСТИТЬ Б"),
         "ВЫБРАТЬ 1 ИЗ Справочник.%1 КАК П, А КАК А, ЛЕВОЕ СОЕДИНЕНИЕ (ВЫБРАТЬ СУММА(Т.Код, 1) ИЗ Б КАК Т) КАК Б ПО ИСТИНА ГДЕ Ф(А, В)"],
        ["1>3", "2>3"], []),
    "names equal to keywords": (
        [A, "ВЫБРАТЬ К.Соединение, К.Из КАК Соединение, К.Код КАК Поместить, %1 КАК Х ПОМЕСТИТЬ Б ИЗ А КАК К ГДЕ К.Уничтожить = 1 И К.Поместить = 2 "
            "УПОРЯДОЧИТЬ ПО К.Из, К.Б",
         "ВЫБРАТЬ %1 ИЗ Б КАК Соединение ГДЕ Соединение.Код = 1", "ВЫБРАТЬ %1 ПОМЕСТИТЬ Итоги ИЗ А КАК А", "ВЫБРАТЬ %1 ИЗ Итоги КАК Т ИТОГИ ПО ОБЩИЕ"],
        ["1>2", "2>3", "1>4", "4>5"], []),
    "comment next to a name, literals": (
        [A, "ВЫБРАТЬ %1 ИЗ А//комментарий\n КАК К", 'ВЫБРАТЬ %1, "ИЗ Б, В" // ИЗ Г\n ИЗ А// ИЗ Г'], ["1>2", "1>3"], []),
    "names with a substitution": (
        ["ВЫБРАТЬ 1 КАК Код ПОМЕСТИТЬ А%1 ИЗ %2Б КАК Б", "ВЫБРАТЬ 1 ИЗ А%1 КАК А, #Из КАК Б", "УНИЧТОЖИТЬ А%1"], ["1>2", "1>3-"], []),
    "a name is not typed": (
        [A, "ВЫБРАТЬ 1 КАК Код ПОМЕСТИТЬ  ИЗ А КАК К", "ВЫБРАТЬ 1 КАК Код ПОМЕСТИТЬ \nИЗ А ИНДЕКСИРОВАТЬ ПО Код", "УНИЧТОЖИТЬ ", "УНИЧТОЖИТЬ",
         "ВЫБРАТЬ 1 ИЗ ГДЕ ИСТИНА", "ВЫБРАТЬ 1 ИЗ А КАК А ЛЕВОЕ СОЕДИНЕНИЕ ПО ИСТИНА"], ["1>2", "1>3", "1>7"], []),
    "English words": (
        ["SELECT 1 AS Code INTO A", "SELECT 2 AS Code ADD A", "SELECT %1 ADD A FROM B AS B", "SELECT A.Code FROM A AS A", "DROP A"],
        ["1>2+", "2>3+", "B>3", "3>4", "3>5-"], []),
}
# The fields of a query and their sources: name <= sources of every branch.
FIELDS = {
    "union, join, no name": (
        """ВЫБРАТЬ В.Имя КАК Название, К.Полка.Код, 1 + К.Год КАК Год, "нет" ИЗ Справочник.Книги КАК К
            ЛЕВОЕ СОЕДИНЕНИЕ (ВЫБРАТЬ П.Имя КАК Имя ИЗ Справочник.Полки КАК П ОБЪЕДИНИТЬ ВЫБРАТЬ Т.Подпись ИЗ Отбор КАК Т) КАК В ПО ИСТИНА
            ОБЪЕДИНИТЬ ВСЕ ВЫБРАТЬ Имя, "", 0, "" ИЗ Документ.Выдача""",
        ["Название <= Справочник.Полки.Имя Отбор.Подпись Документ.Выдача.Имя", "ПолкаКод <= Справочник.Книги.Полка.Код",
         "Год <= Справочник.Книги.Год", "Поле4 <= "]),
    "part of a date": (
        "ВЫБРАТЬ НАЧАЛОПЕРИОДА(К.Дата, МЕСЯЦ) КАК А, КОНЕЦПЕРИОДА(К.Дата, ГОД) КАК Б, РАЗНОСТЬДАТ(К.А, К.Б, ДЕНЬ) КАК В, "
        "ДОБАВИТЬКДАТЕ(К.А, МЕСЯЦ, К.Б) КАК Г, МЕСЯЦ(К.Месяц) КАК Д, DATEADD(К.А, DAY, 1) КАК Е ИЗ Т КАК К",
        ["А <= Т.Дата", "Б <= Т.Дата", "В <= Т.А Т.Б", "Г <= Т.А Т.Б", "Д <= Т.Месяц", "Е <= Т.А"]),
    "values and types": (
        "ВЫБРАТЬ ВЫБОР КОГДА К.Вид = ЗНАЧЕНИЕ(Перечисление.Виды.Приход) ТОГДА К.А ИНАЧЕ -К.Б КОНЕЦ КАК А, К.А ССЫЛКА Документ.Х КАК Б, "
        "ТИПЗНАЧЕНИЯ(К.А) = ТИП(СТРОКА) КАК В, ТИП(Справочник.В) КАК Г, ВЫРАЗИТЬ(К.А КАК ЧИСЛО(10, 2)) КАК Д, "
        "ВЫРАЗИТЬ(К.А КАК Документ.Х).Дата КАК Е, НЕОПРЕДЕЛЕНО КАК Ж, &П КАК З, &П.Код КАК Л, КОЛИЧЕСТВО(*) КАК К ИЗ Т КАК К",
        ["А <= Т.Вид Т.А Т.Б", "Б <= Т.А", "В <= Т.А", "Г <= ", "Д <= Т.А", "Е <= Т.А.Дата", "Ж <= ", "З <= ", "Л <= ", "К <= "]),
    "every kind of expression": (
        'ВЫБРАТЬ К.А МЕЖДУ К.Б И К.В КАК А, К.А ПОДОБНО К.Б СПЕЦСИМВОЛ "~" КАК Б, К.А В (К.Б, 1) КАК В, К.А В (ВЫБРАТЬ С.Х ИЗ С КАК С) КАК Г, '
        "(К.А, К.Б) В (ВЫБРАТЬ С.Х, С.У ИЗ С КАК С) КАК Д, НЕ К.А ЕСТЬ NULL КАК Е, СУММА(РАЗЛИЧНЫЕ К.А) КАК Ж, ЕСТЬNULL(К.А, К.Б) КАК З, "
        "ВЫБОР К.А КОГДА К.Б ТОГДА К.В КОНЕЦ КАК Л ИЗ Т КАК К",
        ["А <= Т.А Т.Б Т.В", "Б <= Т.А Т.Б", "В <= Т.А Т.Б", "Г <= Т.А", "Д <= Т.А Т.Б", "Е <= Т.А", "Ж <= Т.А", "З <= Т.А Т.Б", "Л <= Т.А Т.Б Т.В"]),
    "nested table": (
        "ВЫБРАТЬ К.Товары.(Код КАК Код, Товары.Цена.Имя, Х.Имя, 1), Х.Код, ПУСТАЯТАБЛИЦА.(А, Б) КАК П ИЗ Документ.К КАК К, Документ.Л КАК Х",
        ["Товары <= Документ.К.Товары.Код Документ.К.Товары.Цена.Имя", "Код <= Документ.Л.Код", "П <= "]),
    "nested table of a nested query": (
        "ВЫБРАТЬ В.Товары.Б.Имя КАК А, В.Товары.(Б) КАК Б, В.Состав.Код КАК В ИЗ "
        "(ВЫБРАТЬ К.Товары.(А, Х КАК Б) КАК Товары, К.Состав КАК Состав ИЗ Документ.К КАК К) КАК В",
        ["А <= Документ.К.Товары.Х.Имя", "Б <= Документ.К.Товары.Х", "В <= Документ.К.Состав.Код"]),
    "the rest of a name": (
        "ВЫБРАТЬ В.Х.Имя КАК А, В.Поле2 КАК Б, В.У.Имя КАК В, В.Нет КАК Г ИЗ (ВЫБРАТЬ С.Код КАК Х, 1 + С.Б, ВЫРАЗИТЬ(С.В КАК Справочник.Б) КАК У "
        "ИЗ Справочник.С КАК С) КАК В",
        ["А <= Справочник.С.Код.Имя", "Б <= Справочник.С.Б", "В <= Справочник.С.В.Имя", "Г <= "]),
    "names the platform gives": (
        "ВЫБРАТЬ В.ДоговорКод КАК А, В.Дата КАК Б, В.Номер КАК В, В.Имя КАК Г ИЗ "
        "(ВЫБРАТЬ С.Договор.Код, С.Ссылка.Дата, С.Номер КАК Номер, С.Договор.Номер, С.А.Имя, С.Б.Имя ИЗ Документ.С КАК С) КАК В",
        ["А <= Документ.С.Договор.Код", "Б <= Документ.С.Ссылка.Дата", "В <= Документ.С.Номер", "Г <= "]),
    "names of totals and parameters": (
        "ВЫБРАТЬ В.Сумма КАК А, В.Склад КАК Б, В.Поле3 КАК В, В.ЭтапПредставление КАК Г ИЗ "
        "(ВЫБРАТЬ СУММА(Т.Сумма), &Склад, КОЛИЧЕСТВО(*), ПРЕДСТАВЛЕНИЕ(Т.Этап) ИЗ Т КАК Т) КАК В",
        ["А <= Т.Сумма", "Б <= ", "В <= ", "Г <= Т.Этап"]),
    "own names": (
        "ВЫБРАТЬ Ссылка.Дата, Договор.Код, Ссылка.Договор.Код, Ссылка, МАКСИМУМ(Сумма), &Склад, КОЛИЧЕСТВО(*) ИЗ Документ.С КАК С",
        ["Дата <= Документ.С.Ссылка.Дата", "ДоговорКод <= Документ.С.Договор.Код", "ДоговорКод <= Документ.С.Ссылка.Договор.Код",
         "Ссылка <= Документ.С.Ссылка", "Сумма <= Документ.С.Сумма", "Склад <= ", "Поле7 <= "]),
    "full name of a table": (
        "ВЫБРАТЬ Справочник.Книги.Код, Документ.Номер КАК Номер, Полки.Код КАК Код ИЗ Справочник.Книги, Справочник.Полки",
        ["Код <= Справочник.Книги.Код", "Номер <= ", "Код <= Справочник.Полки.Код"]),
    "union after all fields": (
        "ВЫБРАТЬ В.Б КАК Б ИЗ (ВЫБРАТЬ *, К.Б КАК Б ИЗ Т КАК К ОБЪЕДИНИТЬ ВЫБРАТЬ Х.А, Х.Б, Х.В ИЗ Р КАК Х) КАК В", ["Б <= Т.Б"]),
}
LINKS = """text => {
  const list = queryBatch.read(text), {blocks, outside, links} = queryBatch.model(list);
  return [links.map(l => (outside[l.from - list.length] ?? l.from + 1) + '>' + (l.to + 1) + {read: '', drop: '-', append: '+'}[l.kind]).sort(),
    blocks.flatMap(b => b.notes.map(n => b.index + 1 + ': ' + n))];
}"""
# Overlaps in rows, links between other rows than neighbours, and crossings.
PLAN = """text => {
  const from = performance.now(), {spots, lines} = queryBatch.layout(queryBatch.model(queryBatch.read(text)));
  const time = performance.now() - from, half = key => key.includes(':') ? 0.5 : 7.5, all = [...spots];
  const overlaps = all.filter(([a, p], i) => all.some(([b, q], j) => j < i && p.row === q.row && Math.abs(p.x - q.x) < half(a) + half(b)));
  const at = key => spots.get(key), far = lines.filter(l => at(l.to).row !== at(l.from).row + 1);
  const crossings = lines.filter((a, i) => lines.some((b, j) => j < i && at(a.from).row === at(b.from).row
    && (at(a.from).x - at(b.from).x) * (at(a.to).x - at(b.to).x) < 0));
  return {time, overlaps: overlaps.length, far: far.length, crossings: crossings.length, blocks: all.filter(([key]) => !key.includes(':')).length, rows: all.filter(([key]) => !key.includes(':')).sort(([a], [b]) => a - b).map(([, p]) => p.row)};
}"""


def batch(size, source=f"Справочник.{CATALOG}"):
    """Three tables from the source, then every query reads two earlier ones. The last one destroys a table."""
    queries = []
    for n in range(1, size + 1):
        if n <= 3:
            queries.append(f"ВЫБРАТЬ\n    Т.Ссылка КАК Ссылка,\n    Т.Код КАК Код\nПОМЕСТИТЬ Таблица{n}\nИЗ\n    {source} КАК Т")
        elif n == size - 1:
            queries.append(f"ВЫБРАТЬ\n    Т.Код КАК Код\nИЗ\n    Таблица{n - 1} КАК Т")
        elif n == size:
            queries.append("УНИЧТОЖИТЬ Таблица1")
        else:
            queries.append(f"ВЫБРАТЬ\n    А.Ссылка КАК Ссылка,\n    ЕСТЬNULL(Б.Код, 0) КАК Код\nПОМЕСТИТЬ Таблица{n}\nИЗ\n    Таблица{1 if n % 5 == 0 else n - 2 - n % 2} КАК А\n"
                           f"        ЛЕВОЕ СОЕДИНЕНИЕ Таблица{n - 1} КАК Б\n        ПО А.Ссылка = Б.Ссылка")
    return "\n;\n\n".join(queries)


class QueryBatch(Browser):
    def model(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        for name in ("dcs/query-core.js", "queryModel.js", "queryBatch.js"):
            page.add_script_tag(path=WEB / name)
        return page

    def test_links_follow_the_life_of_a_table(self):
        page = self.model()
        for name, (queries, links, notes) in CASES.items():
            with self.subTest(name):
                self.assertEqual(page.evaluate(LINKS, ";\n".join(queries)), [sorted(links), notes])

    def test_layout(self):
        page = self.model()
        chain = [A] + [f"ВЫБРАТЬ 1 ПОМЕСТИТЬ Т{n} ИЗ {'А' if n < 3 else f'Т{n - 2}'} КАК Т" for n in range(1, 13)]
        for text, blocks, crossings in ((";".join(chain), 13, 0), (batch(5), 5, 0), (batch(30), 30, None), (batch(200), 200, None),
                                        (";".join([READ.replace("ИЗ А", "ИЗ Справочник.Книги")] * 30), 30, 0)):
            with self.subTest(blocks=blocks):
                plan = page.evaluate(PLAN, text)
                self.assertEqual((plan["blocks"], plan["overlaps"], plan["far"]), (blocks, 0, 0))
                self.assertLess(plan["time"], 2000)
                if crossings is not None:
                    self.assertEqual(plan["crossings"], crossings)

    def test_rows_follow_the_life_of_a_table(self):
        # The query after the destroyed table and the next table of the same name stand below it.
        self.assertEqual(self.model().evaluate(PLAN, ";".join([A, READ, DROP, READ, A]))["rows"], [0, 1, 2, 3, 3])
        # A table stands right above its first reader.
        late = [A, "ВЫБРАТЬ 1 ПОМЕСТИТЬ Б", "ВЫБРАТЬ 1 ПОМЕСТИТЬ В ИЗ Б КАК Б", "ВЫБРАТЬ 1 ИЗ А КАК А, В КАК В"]
        self.assertEqual(self.model().evaluate(PLAN, ";".join(late))["rows"], [1, 0, 1, 2])

    def test_field_sources(self):
        page = self.model()
        for name, (text, fields) in FIELDS.items():
            with self.subTest(name):
                self.assertEqual(page.evaluate("""text => queryBatch.fields(queryBatch.read(text)[0].tree)
                    .map(f => f.name + ' <= ' + f.parts.flatMap(p => p.from.map(o => o.table + '.' + o.field)).join(' '))""", text), fields)

    def test_words_and_tree_give_the_same_tables(self):
        # The same query is read from its tree and from its words.
        same = """text => queryBatch.read(text).filter(q => q.tree).map(q => [q, {tree: null, text: q.text}].map(
            x => queryBatch.model([x]).blocks.map(b => [b.kind, b.name, [...b.tables].sort()].join())[0])).filter(([a, b]) => a !== b)"""
        page = self.model()
        for name, text in [(name, ";".join(case[0])) for name, case in CASES.items()] + [(name, case[0]) for name, case in FIELDS.items()]:
            with self.subTest(name):
                self.assertEqual(page.evaluate(same, text), [])

    def builder(self, page, query):
        write(self.root, COMMON, 'Процедура Проверка()\n\tТекст = "' + query.replace("\n", "\n\t|") + '";\nКонецПроцедуры\n')
        open_module(page, COMMON)
        page.evaluate("editor.setPosition({lineNumber: 2, column: 16}); editor.focus()")
        page.keyboard.press("ControlOrMeta+Alt+q")  # Monaco takes Cmd instead of Ctrl on macOS.

    def test_page(self):
        with self.session() as page:
            self.builder(page, batch(30))
            tab, main = page.get_by_role("button", name="Пакет запросов"), page.locator("#queryBatch .qblock > button")
            tab.click()
            expect(main).to_have_count(30)
            expect(main.nth(3)).to_have_accessible_name(
                "Запрос 4. Создание таблицы Таблица4. Источники: Таблица2 (запрос 2), Таблица3 (запрос 3). Используется в запросах 5, 6, 7.")
            # The current query is the one place for Tab, the arrows go along the rows.
            self.assertEqual(page.locator("#queryBatch .qblock > button[tabindex='0']").count(), 1)
            main.first.focus()
            seen = set()
            for _ in range(30):
                place = page.evaluate("document.activeElement.getAttribute('aria-label')")
                if place in seen:
                    break
                seen.add(place)
                page.keyboard.press("ArrowDown")
            self.assertGreater(len(seen), 5)
            page.keyboard.press("End")
            expect(main.last).to_be_focused()
            expect(main.last).to_be_in_viewport()
            page.keyboard.press("Home")
            expect(main.first).to_be_focused()
            self.assertGreater(page.locator("#queryBatch path.near").count(), 0)
            page.keyboard.press("Tab")
            expect(page.get_by_role("button", name="Поля и их источники, запрос 1", exact=True)).to_be_focused()

            # A field leads to the query that has made it.
            page.get_by_role("button", name="Поля и их источники, запрос 4", exact=True).click()
            panel = page.locator("#queryBatch .qmapFields")
            expect(panel.locator("code")).to_have_text("ЕСТЬNULL(Б.Код, 0)")
            panel.get_by_role("button", name="Таблица3.Код · запрос 3").click()
            expect(panel.locator(".qbar")).to_have_text("Поля: Таблица3")
            expect(panel.locator(".chosen")).to_contain_text(f"Справочник.{CATALOG}.Код")
            expect(panel.locator(".chosen")).to_be_focused()
            panel.get_by_role("button", name="Закрыть список полей").click()
            expect(panel).to_be_hidden()

            main.nth(3).click()
            expect(page.locator("#querySourcesTab")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#querySourcesTab")).to_be_focused()
            expect(page.locator("#queryRail .chosen")).to_have_text("Таблица4")
            tab.click()
            expect(page.locator("#queryBatch .qblock.chosen b")).to_have_text("Таблица4")
            main.last.press("Enter")
            expect(page.locator("#queryTabs [data-page='extra']")).to_have_attribute("aria-pressed", "true")

            # The diagram follows a change of the batch.
            tab.click()
            page.evaluate("() => { const {draw} = queryBatch; window.drawn = 0; queryBatch.draw = (...args) => { drawn++; draw(...args); }; }")
            page.click("#queryBatchAdd")
            expect(main).to_have_count(31)
            expect(page.locator("#queryBatch .qblock.chosen > button")).to_have_accessible_name("Запрос 31. Выборка.")
            page.locator("#queryBatch .qpanel").get_by_role("button", name="Выше").click()
            page.locator("#queryBatch .qpanel").get_by_role("button", name="Ниже").click()
            expect(page.locator("#queryBatch .qblock.chosen > button")).to_have_accessible_name("Запрос 31. Выборка.")
            self.assertEqual(page.evaluate("drawn"), 3)
            page.locator("#queryBatch .qpanel").get_by_role("button", name="Таблица3", exact=True).click()
            page.locator("#queryBatch .qpanel").get_by_role("button", name="Убрать").click()
            expect(page.locator("#queryBatch .outside b")).to_have_text("Таблица3")

    def test_mistake_in_an_expression_leaves_words(self):
        with self.session() as page:
            self.builder(page, batch(5))
            page.locator("#queryWorkspace:not([inert]) #querySelected input").first.fill("Т.Ссылка +")
            page.get_by_role("button", name="Пакет запросов").click()
            expect(page.locator("#queryBatch .qblock").first).to_contain_text("Только текст")
            expect(page.locator("#queryBatch .qblock > button").first).to_have_accessible_name(re.compile("Таблица уничтожается в запросе 5"))

    def test_text_mode(self):
        with self.session() as page:
            text = batch(5).replace("ВЫБРАТЬ", "ВЫБРАТЬ ПЕРВЫЕ &Сколько", 1).replace("Таблица1\nИЗ", "Таблица1\nИЗ %1,", 1)
            self.builder(page, text)
            expect(page.locator("#queryParse")).to_be_visible()
            page.click("#queryScheme")
            dialog = page.locator("#querySchemeDialog")
            main = dialog.locator(".qblock > button")
            expect(main).to_have_count(5)
            expect(dialog.locator(".qblock").first).to_contain_text("Только текст")
            expect(main.first).to_have_accessible_name(re.compile("Таблица уничтожается в запросе 5"))
            main.nth(3).click()
            expect(dialog).to_be_hidden()
            field = page.locator("#queryText")
            expect(field).to_be_focused()
            self.assertEqual(field.evaluate("e => e.value.slice(e.selectionStart, e.selectionEnd)"), text.split("\n;\n\n")[3])

            page.click("#queryScheme")
            expect(dialog.locator(".qblock.chosen b")).to_have_text("Запрос 4")
            expect(main.nth(3)).to_be_focused()
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            expect(page.locator("#queryDialog")).to_be_visible()
            field.fill('ВЫБРАТЬ "')
            page.click("#queryScheme")
            expect(page.locator("#queryMessage")).to_contain_text("Схему не построить.")
            field.fill(";".join(["ВЫБРАТЬ 1"] * 201))
            page.click("#queryScheme")
            expect(dialog).to_contain_text("Запросов в пакете: 201. Схема показывает не больше 200.")


if __name__ == "__main__":
    unittest.main()
