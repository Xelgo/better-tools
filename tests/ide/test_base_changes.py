"""The diagram of pending changes: rows, pages and the window. Projects are synthetic and 1C never starts."""

import json
import re
import threading
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import test_base_status as status
import test_restructure as forecast
import app
import base_changes
import language
import check_forms
from base_changes import MAX_PAGE, PAGE, ChangeList
from check_forms import descriptor as metadata, expect, sync_playwright
from storage import root_key, source_version, workspace_scope
from test_restructure import ADOPTED, CATALOG, STRING, member

KINDS = ("added", "changed", "deleted")
REBUILT = re.compile(r"^Изменения пересчитаны, список обновлён в \d+:\d\d:\d\d\.$")


def write(*args):
    status.patiently(check_forms.write, *args)


class RowsTest(unittest.TestCase):
    setUp = forecast.ForecastTest.setUp
    forecast = forecast.ForecastTest.forecast

    def list(self, old, new, **options):
        result = self.forecast(old, new, **options)[0]
        saved, current = result.saved.files, result.current
        return ChangeList(status.changed_objects(saved, current), saved, current, result, options.get("extension", False))

    def rows(self, changes, kind="Catalogs", owner=""):
        page = changes.page(kind, owner, 0, MAX_PAGE)
        self.assertEqual(page["total"], len(page["rows"]))
        return [(row["title"], row["change"], [mark["text"] for mark in row["marks"]]) for row in page["rows"]]

    def test_one_forecast_for_two_languages(self):
        original = metadata("Catalog", "Товары", member("Attribute", "Артикул", STRING % 10))
        sides = {CATALOG: original}, {CATALOG: original.replace(">10<", ">20<")}
        changes = self.list(*sides)
        result = self.forecast(*sides)[0]
        group = dict(reasons=result.reasons, kinds=changes.kinds)
        reader = status.BaseStatus.__new__(status.BaseStatus)
        reader.workspace = unittest.mock.Mock(state={"apps": [{"id": "app"}]})
        reader.wake, reader.revision, reader.calculating = threading.Lock(), 1, set()
        reader.results = {"app": {"groups": [group]}}
        with language.using("en"):
            self.assertEqual(self.list(*sides).version, changes.version)
            summary = reader.view()["bases"][0]["groups"][0]
            self.assertEqual(summary["kinds"][0]["title"], "Catalogs")
            self.assertEqual(summary["reasons"][0]["object"], "Catalog Товары")
            title, _, marks = self.rows(changes, owner=CATALOG)[0]
            self.assertEqual(title, "Attribute Артикул")
            self.assertEqual(marks, ["type changed attribute Артикул"])
            self.assertEqual(summary["reasons"][0]["text"], marks[0])
        self.assertEqual(self.rows(changes, owner=CATALOG)[0][2], ["изменён тип реквизита Артикул"])
        self.assertEqual(group["kinds"][0]["title"], "Справочники")

    def test_parts_of_an_object(self):
        section = member("TabularSection", "Состав", children=member("Attribute", "Цена", STRING % 5))
        text = metadata("Catalog", "Товары", member("Attribute", "Артикул", STRING % 10) + section
                        + member("Attribute", "Лишний"), "<CodeLength>9</CodeLength>")
        extra = text[text.rindex("<Attribute uuid"):text.rindex("</Attribute>") + len("</Attribute>")]
        new = (text.replace(extra, member("Attribute", "Вес")).replace(">10<", ">20<").replace(">5<", ">7<")
               .replace("<CodeLength>9<", "<CodeLength>11<"))
        files = {"Catalogs/Товары/Forms/Прежняя.xml": "1", "Catalogs/Товары/Forms/Прежняя/Ext/Form.xml": "1",
                 "Catalogs/Товары/Forms/Карточка.xml": "1", "Catalogs/Товары/Forms/Карточка/Ext/Form.xml": "1",
                 "Catalogs/Товары/Ext/Predefined.xml": "1"}
        edited = {**{path: "1" for path in list(files)[2:3]}, "Catalogs/Товары/Forms/Карточка/Ext/Form.xml": "2",
                  "Catalogs/Товары/Forms/Карточка/Ext/Form/Module.bsl": "1", "Catalogs/Товары/Ext/Predefined.xml": "2",
                  "Catalogs/Товары/Templates/Печать.xml": "1", "Catalogs/Товары/Templates/Печать/Ext/Template.xml": "1",
                  "Catalogs/Товары/Commands/Открыть/Ext/CommandModule.bsl": "1", "Catalogs/Товары/Ext/ObjectModule.bsl": "1",
                  "Catalogs/Товары/Ext/Picture.bin": "1"}
        changes = self.list({CATALOG: text, **files}, {CATALOG: new, **edited})
        rows = self.rows(changes, owner=CATALOG)
        self.assertCountEqual(rows, [
            ("Описание объекта", "changed", ['изменено свойство "Длина кода"']),
            ("Реквизит Артикул", "changed", ["изменён тип реквизита Артикул"]),
            ("Реквизит Цена табличной части Состав", "changed", ["изменён тип реквизита Цена табличной части Состав"]),
            ("Реквизит Вес", "added", ["добавлен реквизит Вес"]),
            ("Реквизит Лишний", "deleted", ["удалён реквизит Лишний"]),
            ("Форма Прежняя", "deleted", []), ("Форма Карточка", "changed", []), ("Макет Печать", "added", []),
            ("Модуль команды Открыть", "added", []), ("Модуль объекта", "added", []),
            ("Предопределённые данные", "changed", ["изменены предопределённые данные"]),
            ("Файл Ext/Picture.bin", "added", ["изменён файл Picture.bin"]),
        ])
        page = changes.page("Catalogs", CATALOG, 0, MAX_PAGE)
        self.assertEqual(page["attributes"], "compared")
        row, = changes.page("Catalogs", "", 0, 1)["rows"]
        self.assertEqual((len(row["marks"]), row["marksTotal"]), (3, 7))
        self.assertTrue(all(mark["restructure"] for mark in row["marks"]))
        # Страницы частей вместе дают тот же список.
        parts = [changes.page("Catalogs", CATALOG, offset, 5)["rows"] for offset in range(0, len(rows) + 5, 5)]
        self.assertEqual([len(rows) for rows in parts], [5, 5, 2, 0])
        self.assertEqual(sum(parts, []), page["rows"])
        with patch.object(base_changes, "marked", wraps=base_changes.marked) as built:
            changes.page("Catalogs", CATALOG, 5, 2)
        self.assertEqual(built.call_count, 2)

    def test_new_deleted_and_renamed_objects_are_single_rows(self):
        old, module = metadata("Catalog", "Старый", member("Attribute", "А", STRING % 1)), "/Ext/ObjectModule.bsl"
        new = old.replace("Старый", "Новый").replace(">1<", ">2<")
        changes = self.list({"Catalogs/Старый.xml": old, "Catalogs/Старый" + module: "1", "Catalogs/Лишний.xml": metadata("Catalog", "Лишний")},
                            {"Catalogs/Новый.xml": new, "Catalogs/Новый" + module: "1", "Catalogs/Ещё.xml": metadata("Catalog", "Ещё")})
        self.assertEqual(self.rows(changes), [
            ("Ещё", "added", ["новый объект"]), ("Лишний", "deleted", ["объект удалён"]),
            ("Новый", "added", ["изменён тип реквизита А", "изменено имя"]), ("Старый", "deleted", []),
        ])
        rows = {row["title"]: row for row in changes.page("Catalogs", "", 0, 9)["rows"]}
        self.assertEqual([rows[name].get("renamed") for name in ("Новый", "Старый", "Ещё")], ["Старый", "Новый", None])
        for row in rows.values():
            self.assertEqual(self.rows(changes, owner=row["id"]), [])

    def test_unknown_previous_description(self):
        text = metadata("Catalog", "Товары", member("Attribute", "Артикул", STRING % 10))
        form = "Catalogs/Товары/Forms/Ф/Ext/Form.xml"
        sides = {CATALOG: text, form: "1"}, {CATALOG: text.replace(">10<", ">20<"), form: "2"}
        changes = self.list(*sides, learned=False)
        self.assertEqual(self.rows(changes, owner=CATALOG), [
            ("Описание объекта", "changed", ["прежнее описание неизвестно"]), ("Форма Ф", "changed", [])])
        self.assertEqual(changes.page("Catalogs", CATALOG, 0, 1)["attributes"], "unknown")
        self.assertEqual((changes.kinds[0]["restructure"], changes.kinds[0]["unjudged"]), (0, 1))
        # Тот же набор файлов с известным описанием - другой результат, а повтор расчёта - прежний.
        known = self.list(*sides)
        self.assertNotEqual(known.version, changes.version)
        self.assertEqual(self.list(*sides).version, known.version)
        report = "Reports/А.xml"
        changes = self.list({report: metadata("Report", "А")}, {report: metadata("Report", "А")})
        self.assertEqual(self.rows(changes, "Reports", report), [("Описание объекта", "changed", [])])
        self.assertEqual(changes.page("Reports", report, 0, 1)["attributes"], "skipped")
        # Описание не менялось: говорить о реквизитах нечего.
        changes = self.list({CATALOG: text, form: "1"}, {CATALOG: text, form: "2"})
        self.assertNotIn("attributes", changes.page("Catalogs", CATALOG, 0, 1))

    def test_recalculation_and_nested_subsystems(self):
        base = "CalculationRegisters/Р"
        inner = f"{base}/Recalculations/П.xml"
        text = metadata("Recalculation", "П", member("Dimension", "А", STRING % 1))
        register = metadata("CalculationRegister", "Р")
        nested = "Subsystems/А/Subsystems/Б/Subsystems/В.xml"
        changes = self.list({base + ".xml": register, inner: text, nested: "1"},
                            {base + ".xml": register, inner: text.replace(">1<", ">2<"), nested: "2"})
        self.assertEqual(self.rows(changes, "CalculationRegisters", base + ".xml"),
                         [("Перерасчёт П", "changed", ["изменён тип измерения А"])])
        self.assertEqual(self.rows(changes, "Subsystems", "Subsystems/А.xml"), [("Подсистема Б.В", "changed", [])])

    def test_recalculation_of_a_renamed_register(self):
        text, part = metadata("CalculationRegister", "Старый"), metadata("Recalculation", "П")
        old = {"CalculationRegisters/Старый.xml": text, "CalculationRegisters/Старый/Recalculations/П.xml": part}
        row = self.rows(self.list(old, {"CalculationRegisters/Новый.xml": text.replace("Старый", "Новый")}),
                        "CalculationRegisters")[0]
        self.assertEqual(row, ("Новый", "added", ["Перерасчёт П: объект удалён", "изменено имя"]))

    def test_replaced_object(self):
        changes = self.list(*({CATALOG: metadata("Catalog", "Товары", member("Attribute", name))} for name in "АБ"))
        self.assertEqual(self.rows(changes, owner=CATALOG),
                         [("Описание объекта", "changed", ["объект заменён другим с тем же именем"])])
        self.assertEqual(changes.page("Catalogs", CATALOG, 0, 1)["attributes"], "replaced")

    def test_extension_and_unfamiliar_files(self):
        root = metadata("Configuration", "Р")
        borrowed = metadata("Catalog", "Товары", properties=ADOPTED)
        own = metadata("Catalog", "Товары", member("Attribute", "Свой"), ADOPTED)
        changes = self.list({"Configuration.xml": root, "Новинки/А.xml": "1", CATALOG: borrowed},
                            {"Configuration.xml": root.replace("<Comment/>", "<Comment>1</Comment>"),
                             "Новинки/А.xml": "2", CATALOG: own}, extension=True)
        self.assertEqual([(kind["title"], kind["changed"]) for kind in changes.kinds],
                         [("Расширение", 1), ("Справочники", 1), ("Новинки", 1)])
        self.assertEqual(self.rows(changes, ""), [("Свойства расширения", "changed", [])])
        self.assertEqual(self.rows(changes, "", "Configuration.xml"), [("Описание расширения", "changed", [])])
        self.assertEqual(self.rows(changes, owner=CATALOG), [("Реквизит Свой", "added", ["добавлен реквизит Свой"])])


class DiagramTest(unittest.TestCase):
    for name in ("workspace", "change", "base", "bind", "until", "check", "open", "synchronize", "row", "wait", "icon",
                 "pair"):
        locals()[name] = getattr(status.BaseStatusTest, name)
    learned = forecast.BaseForecastTest.learned
    setUp = forecast.BaseForecastTest.setUp
    del name

    def serve(self, ws):
        server = app.WorkspaceServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        server.workspace, server.writer = ws, ws.writer
        server.workspace_key, server.mcp_enabled = root_key(self.outside), True
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}"

    def page(self, key, group, **values):
        query = urlencode(dict(id=key, group=group["project"], version=group["version"]) | values)
        with urlopen(f"{self.address}/api/base-status/changes?{query}", timeout=8) as response:
            return json.load(response)

    def constants(self, count, first=0):
        for i in range(first, first + count):
            write(self.root, f"Constants/К{i:04}.xml", metadata("Constant", f"К{i:04}"))

    def test_sums_and_pages(self):
        for area in (self.outside, None):
            with self.subTest(outside=bool(area)):
                write(self.root, CATALOG, self.catalog)
                ws, key = self.pair(area)
                self.learned(ws)
                self.serve(ws)
                self.constants(520)
                write(self.root, CATALOG, self.wider)
                status.move(self.root / "Catalogs/Склады.xml", self.folder / "Склады.xml")
                counts = dict(added=520, changed=1, deleted=1, restructure=522)
                group, = self.wait(ws, key, "restructure", counts=counts)["groups"]
                self.assertEqual({name: sum(kind[name] for kind in group["kinds"]) for name in group["counts"]}, group["counts"])
                rows = []
                for kind in group["kinds"]:
                    offset, total = 0, 1
                    while offset < total:
                        page = self.page(key, group, kind=kind["kind"], offset=offset)
                        self.assertLessEqual(len(page["rows"]), PAGE)
                        rows += page["rows"]
                        offset, total = offset + len(page["rows"]), page["total"]
                self.assertEqual(len({row["id"] for row in rows}), len(rows))
                self.assertEqual({name: sum(row["change"] == name for row in rows) for name in KINDS},
                                 {name: group["counts"][name] for name in KINDS})
                self.assertEqual(sum(any(mark["restructure"] for mark in row["marks"]) for row in rows),
                                 group["counts"]["restructure"])
                sizes = {(0, 0): 1, (0, -5): 1, (-7, 3): 3, (0, 100_000): MAX_PAGE, (519, 200): 1, (520, 200): 0}
                for (offset, limit), size in sizes.items():
                    page = self.page(key, group, kind="Constants", offset=offset, limit=limit)
                    self.assertEqual((len(page["rows"]), page["total"]), (size, 520))
                for values in (dict(kind="Неизвестный"), dict(kind="Constants", object="../А"),
                               dict(kind="Constants", object=CATALOG), dict(kind="Constants", limit="x")):
                    with self.assertRaises(HTTPError) as caught:
                        self.page(key, group, **values)
                    self.assertEqual(caught.exception.code, 400)
                    caught.exception.close()
                self.assertFalse((self.root / ".build").exists())
                ws.close()
                status.move(self.folder / "Склады.xml", self.root / "Catalogs/Склады.xml")
                for i in range(520):
                    status.move(self.root / f"Constants/К{i:04}.xml", self.folder / f"К{i:04}.xml")

    def test_result_changed_between_pages(self):
        ws, key = self.pair(self.outside)
        self.serve(ws)
        self.constants(3)
        group, = self.wait(ws, key, "restructure")["groups"]
        self.assertEqual(len(self.page(key, group, kind="Constants", limit=2)["rows"]), 2)
        # Повторный расчёт без изменений не сбрасывает открытый список.
        revision = ws.base_status.revision
        ws.bases_changed("main")
        self.until(lambda: ws.base_status.revision > revision and not self.row(ws, key)["calculating"])
        self.assertEqual(self.page(key, group, kind="Constants", offset=2)["total"], 3)
        self.constants(1, first=3)
        self.until(lambda: self.row(ws, key)["groups"][0].get("version") != group["version"])
        self.assertEqual(self.page(key, group, kind="Constants", offset=2), dict(outdated=True))
        fresh, = self.row(ws, key)["groups"]
        self.assertEqual(self.page(key, fresh, kind="Constants", offset=2)["total"], 4)
        self.assertEqual(self.page("нет", fresh, kind="Constants"), dict(outdated=True))
        self.bind(ws, "Other")
        self.change(ws, op="unbind", id=key)
        self.until(lambda: key not in ws.base_status.lists)
        self.assertEqual(self.page(key, fresh, kind="Constants"), dict(outdated=True))

    def test_extension_included_in_one_base(self):
        ws = self.open(self.outside)
        root = self.folder / "Расширение"
        write(root, "Configuration.xml", metadata("Configuration", "Дополнение", properties=status.EXTENSION))
        write(root, "CommonModules/Общий/Ext/Module.bsl", "// 1")
        owner = ws.state["projects"][0]["id"]
        extension = self.change(ws, op="project", kind="extension", path=str(root), owner=owner)["projects"][-1]["id"]
        first, second = self.bind(ws, "First"), self.bind(ws, "Second")
        self.change(ws, op="updates", id=second, updates=[owner])
        for key in (first, second):
            self.synchronize(ws, key)
        self.check(ws, first)
        for key in (first, second):
            self.wait(ws, key, "none")
        self.serve(ws)
        write(root, "CommonModules/Общий/Ext/Module.bsl", "// 2")
        main, group = self.wait(ws, first, "pending")["groups"]
        self.assertNotIn("version", main)
        self.assertEqual([row["title"] for row in self.page(first, group, kind="CommonModules")["rows"]], ["Общий"])
        rows = self.page(first, group, kind="CommonModules", object="CommonModules/Общий.xml")["rows"]
        self.assertEqual([(row["title"], row["change"]) for row in rows], [("Модуль", "changed")])
        self.assertEqual([g["project"] for g in self.row(ws, second)["groups"]], [owner])
        self.assertEqual(self.page(second, group, kind="CommonModules"), dict(outdated=True))
        self.assertEqual(group["project"], extension)

    def test_local_diff_by_application(self):
        rel = "Catalogs/Товары/Ext/ObjectModule.bsl"
        source = self.root / rel
        for area in (None, self.outside):
            with self.subTest(outside=bool(area)):
                write(self.root, rel, "// первая\r\n")
                ws, first = self.pair(area)
                second = self.bind(ws, "Second")
                self.synchronize(ws, second)
                self.check(ws, second)
                self.wait(ws, second, "none")
                project = ws.state["projects"][0]["id"]

                def edit(value):
                    with workspace_scope(ws):
                        app.save(ws.resolve(rel)[0], dict(path=rel, revision=app.revision(source.read_bytes()), text=value))

                def version(key):
                    return self.wait(ws, key, "pending")["groups"][0]["version"]

                def diff(key, rev):
                    return ws.base_status.difference(key, project, rev, rel)

                edit("// вторая\n")
                before = version(first)
                self.assertEqual(diff(first, before)["left"].strip(), "// первая")
                edit("// третья\n")
                self.until(lambda: version(first) != before)
                self.assertEqual(len(list((ws.runtime / "sync/originals").glob("*/*"))), 1)
                self.assertTrue(diff(first, before)["outdated"])
                self.assertEqual(diff(first, version(first))["left"].strip(), "// первая")
                self.synchronize(ws, first)
                self.check(ws, first)
                self.wait(ws, first, "none")
                edit("// четвёртая\n")
                self.assertEqual(diff(first, version(first))["left"].strip(), "// третья")
                self.assertEqual(diff(second, version(second))["left"].strip(), "// первая")
                with self.assertRaises(ValueError):
                    ws.base_status.difference(first, project, version(first), "../Configuration.xml")
                ws.close()
                ws = self.open(area)
                self.assertEqual(diff(first, version(first))["right"].strip(), "// четвёртая")
                self.assertEqual(diff(second, version(second))["left"].strip(), "// первая")
                self.assertFalse((self.root / ".build").exists())
                ws.close()

    def test_form_module_diff_and_missing_source(self):
        rel = "Catalogs/Товары/Forms/Карточка/Ext/Form/Module.bsl"
        write(self.root, rel, "// первая")
        ws, key = self.pair(self.outside)
        project = ws.state["projects"][0]["id"]
        path = self.root / rel
        original = path.read_bytes()
        with workspace_scope(ws):
            app.save(ws.resolve(rel)[0], dict(path=rel, revision=app.revision(original), text="// новая"))
        group, = self.wait(ws, key, "pending")["groups"]
        version = group["version"]
        row, = ws.base_status.changes(key, project, version, "Catalogs", CATALOG, 0, 10)["rows"]
        self.assertEqual(row["files"], [rel])
        self.assertEqual(row["type"], "Form")
        def difference():
            return ws.base_status.difference(key, project, version, rel)
        self.assertEqual(difference(), dict(left="// первая", right="// новая"))
        file = source_version(ws, app.revision(original))
        file.write_bytes(b"wrong")
        self.assertIn("unavailable", difference())
        file.unlink()
        self.assertIn("unavailable", difference())
        write(self.root, rel, "// внешняя")
        self.assertTrue(difference()["outdated"])
        with workspace_scope(ws):
            app.save(ws.resolve(rel)[0], dict(path=rel, revision=app.revision(path.read_bytes()), text="// ещё одна"))
        self.until(lambda: self.wait(ws, key, "pending")["groups"][0]["version"] != version)
        self.assertFalse(file.exists())
        self.assertFalse((self.root / ".metadata").exists())

    def test_module_diff_in_tree(self):
        ws, key = self.pair(self.outside)
        rel = "CommonModules/Расчёт/Ext/Module.bsl"
        write(self.root, "CommonModules/Расчёт.xml", metadata("CommonModule", "Расчёт"))
        write(self.root, rel, "// исходник")
        self.synchronize(ws, key)
        self.check(ws, key)
        self.wait(ws, key, "none")
        with workspace_scope(ws):
            dump = ws.resolve(rel)[0]
            app.save(dump, dict(path=rel, revision=app.revision(dump.path(rel).read_bytes()), text="// новая версия"))
        self.wait(ws, key, "pending")
        self.serve(ws)
        with self.browser() as page:
            page.locator("#wsApps .wsBase").click()
            for title in ("Общие модули", "Расчёт"):
                self.summary(page, title).click()
            page.get_by_role("button", name="Сравнить " + rel).click()
            view = page.locator("#wsSourceDiff")
            expect(view.locator(".original .view-lines")).to_contain_text("исходник")
            expect(view.locator(".modified .view-lines")).to_contain_text("новая")
            page.locator("#wsCloseDiff").click()
            expect(view).to_be_hidden()
            expect(self.line(page, "Модуль").last).to_be_visible()

    @contextmanager
    def browser(self, *, hold_layout=None):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.on("dialog", lambda dialog: errors.append(dialog.message))
                page.set_default_timeout(20000)
                if hold_layout is not None:
                    page.route("**/api/layout?*", hold_layout.append, times=1)
                page.goto(self.address)
                yield page
                self.assertEqual(errors, [])
            finally:
                browser.close()

    @contextmanager
    def opened(self, constants):
        """The window of a base with one changed catalog and new constants. Both kinds are expanded."""
        ws, key = self.pair(self.outside)
        self.learned(ws)
        write(self.root, CATALOG, self.wider)
        self.constants(constants)
        self.wait(ws, key, "restructure", counts=dict(added=constants, changed=1, deleted=0, restructure=constants + 1))
        self.serve(ws)
        with self.browser() as page:
            page.locator("#wsApps .wsBase").click()
            for title in ("Справочники", "Товары", "Константы"):
                self.summary(page, title).click()
            expect(self.line(page, "К0000")).to_be_visible()
            yield ws, key, page

    def summary(self, page, title):
        return page.locator(".wsChanges summary").filter(has=page.get_by_text(title, exact=True))

    def line(self, page, title):
        return page.locator(".wsChanges li").filter(has=page.get_by_text(title, exact=True))

    @contextmanager
    def stalled(self, page):
        """The requests of the list wait for the end of the block."""
        held, waiting = [], True
        page.route("**/api/base-status/changes*", lambda route: held.append(route) if waiting else route.continue_())
        yield held
        waiting = False
        for route in held:
            route.continue_()

    def requested(self, page, held):
        self.until(lambda: page.wait_for_timeout(20) or held)

    def test_rebuild_keeps_the_place(self):
        top = "el => el.getBoundingClientRect().top"
        with self.opened(1100) as (_, _, page):
            numbers, more = page.locator("#wsDialog dd"), page.locator(".wsMore:visible")
            for left in (900, 700, 500, 300):
                expect(more).to_contain_text(f"осталось {left}")
                more.focus()
                page.keyboard.press("Enter")
            expect(more).to_have_text("Показать ещё 100, осталось 100")
            rows = page.locator(".wsChanges li").filter(has_text="К0")
            for name, title in (("А1", "кнопка"), ("А2", "строка")):
                with self.subTest(title):
                    looked = more if title == "кнопка" else self.line(page, "К0600")
                    looked.evaluate("el => el.scrollIntoView({ block: 'center' })")
                    place = looked.evaluate(top)
                    # Новые строки появляются выше: в справочниках и среди констант.
                    write(self.root, f"Catalogs/{name}.xml", metadata("Catalog", name))
                    expect(numbers.first).to_have_text(f"1 10{name[1]}")
                    expect(self.line(page, name)).to_have_count(1)
                    self.assertAlmostEqual(looked.evaluate(top), place, delta=1)
                    expect(more).to_be_focused()
                    expect(rows).to_have_count(1000)
            # Загружены все строки, кнопки больше нет: фокус остаётся рядом, на последней строке.
            for i in range(1000, 1100):
                status.move(self.root / f"Constants/К{i:04}.xml", self.folder / f"К{i:04}.xml")
            expect(numbers.first).to_have_text("1 002")
            expect(more).to_have_count(0)
            expect(self.line(page, "К0999")).to_be_focused()

    def test_actions_during_a_rebuild(self):
        with self.opened(250) as (ws, key, page):
            numbers, summary = page.locator("#wsDialog dd"), page.locator(".wsSummary")
            expect(summary).to_contain_text("Ожидают изменения: 251")
            message = page.locator(".wsRecalculated")
            # Область сообщения существует для программ чтения с экрана ещё до первого текста.
            self.assertNotEqual(message.evaluate("el => getComputedStyle(el).display"), "none")
            with self.stalled(page) as held:
                write(self.root, "Catalogs/Новый.xml", metadata("Catalog", "Новый"))
                self.requested(page, held)
                expect(summary).to_have_text("Изменения пересчитаны, обновляем список…")
                expect(numbers).to_have_text(["250", "1", "0"])
                # Новый номер статуса с той же версией списка не начинает загрузку заново.
                revision = ws.base_status.revision
                ws.bases_changed()
                self.until(lambda: ws.base_status.revision > revision and not self.row(ws, key)["calculating"])
                page.evaluate("projects.updateBaseStatus(-5)")
                page.wait_for_timeout(100)
                self.assertEqual(len(held), 1)
                self.summary(page, "Товары").click()
            expect(message).to_have_text(REBUILT)
            expect(summary).to_contain_text("Ожидают изменения: 252")
            expect(numbers).to_have_text(["251", "1", "0"])
            expect(self.line(page, "Новый")).to_be_visible()
            expect(page.locator(".wsChanges details[open]")).to_have_count(2)
            expect(self.summary(page, "Товары")).to_be_focused()
            self.assertFalse(self.summary(page, "Товары").evaluate("el => el.parentElement.open"))

            # Раскрытое во время загрузки тоже остаётся раскрытым.
            self.summary(page, "Константы").click()
            with self.stalled(page) as held:
                write(self.root, "Catalogs/Второй.xml", metadata("Catalog", "Второй"))
                self.requested(page, held)
                self.summary(page, "Константы").click()
            expect(numbers.first).to_have_text("252")
            expect(self.line(page, "К0000")).to_be_visible()
            expect(page.locator(".wsChanges details[open]")).to_have_count(2)

            # Базу удалили в другом окне.
            self.change(ws, op="unbind", id=key)
            expect(summary).to_have_text("Этой базы больше нет в рабочей области")
            expect(page.locator("#wsBaseStatus section")).to_have_count(0)
            expect(page.locator("#wsCancel")).to_be_focused()

    def test_failed_and_outdated_requests(self):
        with self.opened(3) as (_, _, page):
            tree, summary = page.locator(".wsChanges"), page.locator(".wsSummary")
            failed = []

            def fail(route):
                failed.append(tree.inner_text())
                route.abort()

            page.route("**/api/base-status/changes*", fail, times=2)
            write(self.root, "Catalogs/Новый.xml", metadata("Catalog", "Новый"))
            expect(self.line(page, "Новый")).to_be_visible()
            self.assertEqual(len(failed), 2)
            self.assertTrue(all("К0002" in text and "Не удалось" not in text for text in failed))
            expect(tree.locator("details[open]")).to_have_count(3)
            expect(summary).to_contain_text("Ожидают изменения: 5")

            # Сервер успел сменить результат и вернуться к прежнему: версия та же, но список строится снова.
            write(self.root, "Catalogs/Склады/Ext/ObjectModule.bsl", "// 2")
            stores = self.summary(page, "Склады")
            expect(stores).to_be_visible()
            page.route("**/api/base-status/changes*", lambda route: route.fulfill(json=dict(outdated=True)), times=1)
            stores.click()
            expect(tree.locator("li li").filter(has_text="Модуль объекта")).to_be_visible()
            expect(page.locator("#wsDialog").get_by_text("обновляем список")).to_have_count(0)
            expect(stores).to_be_focused()

    def test_focus_during_layout_restore(self):
        ws, key = self.pair(self.outside)
        self.learned(ws)
        write(self.root, CATALOG, self.wider)
        self.wait(ws, key, "restructure", counts=dict(added=0, changed=1, deleted=0, restructure=1))
        self.serve(ws)
        held = []
        with self.browser(hold_layout=held) as page:
            badge = page.locator("#wsApps .wsBase")
            expect(badge).to_have_attribute("data-state", "restructure")
            expect(badge).to_be_visible()
            badge.focus()
            expect(badge).to_be_focused()
            # Статус уже известен. Расположение панелей приходит между фокусом и Enter.
            route, = held
            route.fulfill(response=route.fetch())
            page.wait_for_function("() => !!panelDock.refresh")
            page.keyboard.press("Enter")
            expect(page.locator("#wsDialog dd")).to_have_text(["0", "1", "0"])

    def test_window(self):
        # Имена с разметкой: в файле знаки < и > запрещены в Windows, поэтому там готовая сущность.
        self.entity = "Т&lt;b&gt;" + "ОченьДлинноеИмяСправочника" * 4
        write(self.root, f"Catalogs/{self.entity}.xml", metadata("Catalog", "Т"))
        ws, key = self.pair(self.outside)
        self.learned(ws)
        write(self.root, CATALOG, self.wider.replace(
            "<Attribute", member("Attribute", "&lt;img src=x onerror=alert(1)&gt;") + "<Attribute", 1))
        write(self.root, f"Catalogs/{self.entity}/Ext/ObjectModule.bsl", "// 1")
        write(self.root, "Catalogs/Товары/Forms/Карточка.xml", "<a/>")
        write(self.root, "Catalogs/Товары/Ext/Predefined.xml", "<a/>")
        status.move(self.root / "Catalogs/Склады.xml", self.folder / "Склады.xml")
        self.constants(450)
        self.wait(ws, key, "restructure", counts=dict(added=450, changed=2, deleted=1, restructure=452))
        self.serve(ws)
        with self.browser() as page:
            self.window(page)

    def window(self, page):
        requests = []
        page.on("request", lambda request: "base-status/changes" in request.url and requests.append(request.url))
        dialog = page.locator("#wsDialog")
        badge = page.locator("#wsApps .wsBase")
        expect(badge).to_be_visible()
        badge.focus()
        page.keyboard.press("Enter")
        expect(dialog.locator("dd")).to_have_text(["450", "2", "1"])
        project = dialog.locator(".wsProject > summary")
        expect(project.locator("svg.Configuration")).to_be_visible()
        project.click()
        expect(dialog.locator(".wsChanges")).to_be_hidden()
        project.press("Enter")
        expect(dialog.locator(".wsChanges")).to_be_visible()
        self.assertEqual(requests, [])

        # Клавиатура: Enter раскрывает, пробел сворачивает и раскрывает, второй раз строки не запрашиваются.
        tree = dialog.locator(".wsChanges")
        kind = tree.locator("summary").filter(has_text="Константы")
        expect(kind).to_contain_text("450")
        expect(kind.locator("svg.Constant")).to_be_visible()
        kind.focus()
        page.keyboard.press("Enter")
        constants = tree.locator("details").filter(has=page.locator("summary", has_text="Константы"))
        rows, more = constants.locator("li"), constants.locator(".wsMore")
        expect(rows).to_have_count(200)
        expect(kind).to_be_focused()
        for hidden in (True, False):
            page.keyboard.press("Space")
            expect(rows.first).to_be_hidden() if hidden else expect(rows.first).to_be_visible()
        self.assertEqual(len(requests), 1)
        expect(rows.first.locator(".wsName")).to_have_text("К0000")
        expect(rows.first.locator(".wsForecast")).to_have_attribute("title", "Ожидается реструктуризация: новый объект")
        expect(more).to_have_text("Показать ещё 200, осталось 250")
        more.focus()
        page.keyboard.press("Enter")
        expect(rows).to_have_count(400)
        expect(more).to_be_focused()
        expect(more).to_have_text("Показать ещё 50, осталось 50")
        page.keyboard.press("Enter")
        expect(rows).to_have_count(450)
        expect(more).to_be_hidden()
        expect(rows.nth(400)).to_be_focused()

        # Ошибка сети не закрывает список, та же кнопка повторяет запрос.
        kind.click()
        page.route("**/api/base-status/changes*", lambda route: route.abort())
        catalogs = tree.locator("summary").filter(has_text="Справочники")
        catalogs.focus()
        page.keyboard.press("Space")
        retry = tree.get_by_role("button", name="Повторить")
        expect(retry).to_be_visible()
        page.unroute("**/api/base-status/changes*")
        retry.click()

        # Объекты и части. Разметка в именах остаётся текстом, длинное имя не растягивает окно.
        product = tree.locator("summary").filter(has_text="Товары")
        expect(tree.get_by_text(self.entity, exact=True)).to_be_visible()
        expect(tree.locator("li").filter(has_text="Склады").locator("summary")).to_have_count(0)
        product.focus()
        page.keyboard.press("Enter")
        parts = tree.locator("li li")
        expect(parts.filter(has_text="Форма Карточка").locator("svg.Form")).to_be_visible()
        field = parts.filter(has_text="Реквизит Артикул")
        expect(field.locator("svg.Attribute")).to_be_visible()
        expect(field.locator(".wsForecast")).to_have_attribute("title", "Ожидается реструктуризация: изменён тип реквизита Артикул")
        expect(parts.filter(has_text="Предопределённые данные").locator(".wsForecast")).to_have_attribute(
            "title", "Оценить не удалось: изменены предопределённые данные")
        expect(parts.filter(has_text="Реквизит <img src=x onerror=alert(1)>")).to_be_visible()
        expect(dialog.locator("img")).to_have_count(0)
        self.assertTrue(dialog.evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.assertTrue(page.evaluate("$('wsFields').scrollWidth <= $('wsFields').clientWidth"))
        expect(tree).not_to_contain_text("Изменения синонимов")

        # Пересчёт без изменений оставляет те же элементы, новый результат строит список заново и говорит об этом.
        expect(product).to_be_focused()
        page.evaluate("document.activeElement.mark = 1")
        message = dialog.locator(".wsRecalculated")
        page.evaluate("projects.updateBaseStatus(-5)")
        page.wait_for_function("fetch('/api/base-status').then(() => true)")
        self.assertEqual(page.evaluate("document.activeElement.mark"), 1)
        expect(message).to_be_empty()
        write(self.root, "Catalogs/Товары/Forms/Вторая.xml", "<a/>")
        expect(parts.filter(has_text="Форма Вторая")).to_be_visible()
        expect(message).to_have_text(REBUILT)
        expect(product).to_be_focused()
        self.assertIsNone(page.evaluate("document.activeElement.mark ?? null"))
        expect(tree.locator("details[open]")).to_have_count(2)

        # Объект исчез из изменений: фокус переходит к его виду.
        for path in ("Forms/Вторая.xml", "Forms/Карточка.xml", "Ext/Predefined.xml"):
            status.move(self.root / "Catalogs/Товары" / path, self.folder / path.replace("/", "-"))
        write(self.root, CATALOG, self.catalog)
        expect(product).to_have_count(0)
        expect(catalogs).to_be_focused()

        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(badge).to_be_focused()


if __name__ == "__main__":
    unittest.main()
