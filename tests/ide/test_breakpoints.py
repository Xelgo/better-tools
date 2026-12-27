"""Breakpoints of the debugger follow their code, and 1C keeps the lines of the module in the base."""

import unittest

import test_module_panel
from test_module_panel import COMMON, MANAGER, descriptor, expect, open_module, write
from test_tab_signs import connect

CONDITION = 'Текст = "Проба"'


class Breakpoints(test_module_panel.Browser):
    def point(self, page, line, condition="", enabled=True):
        page.evaluate("line => jumpLine(line)", line)
        page.keyboard.press("F9")
        page.wait_for_function("line => [...document.querySelectorAll('#dbgPoints [data-point]')]"
                               ".some(tr => tr.dataset.point === String(line))", arg=line)
        if condition or not enabled:
            page.evaluate("panelDock.show('dbgPoints')")
            row = page.locator(f"#dbgPoints [data-point='{line}']").first
            if condition:
                row.locator("[data-condition]").click()
                page.keyboard.insert_text(condition)
                page.keyboard.press("Enter")
            if not enabled:
                row.locator("[data-enable]").uncheck()
            page.evaluate("editor.focus()")

    def rows(self, page):
        return sorted(page.evaluate("""() => [...document.querySelectorAll('#dbgPoints [data-point]')].map(tr => [
            Number(tr.dataset.point), tr.querySelector('[data-condition]').value,
            tr.querySelector('[data-enable]').checked])"""))

    def glyphs(self, page):
        return sorted(page.evaluate("""() => active.model.getAllDecorations()
            .filter(d => /^dbg(Plain|Conditional)/.test(d.options.glyphMarginClassName))
            .map(d => d.range.startLineNumber)"""))

    def wait(self, page, read, expected):
        for _ in range(300):
            if (value := read()) == expected:
                return
            page.wait_for_timeout(50)
        self.assertEqual(value, expected)

    def shown(self, page, *expected):
        """The list and the margin of the open module agree."""
        self.wait(page, lambda: self.rows(page), sorted(map(list, expected)))
        self.assertEqual(self.glyphs(page), sorted(row[0] for row in expected))

    def stored(self, page):
        response = page.request.get(page.url + "api/breakpoints")
        self.assertTrue(response.ok, "Breakpoints are not stored")
        return sorted([p["line"], p["condition"], p["enabled"]] for p in response.json()["points"])

    def insert_above(self, page, count=2):
        page.evaluate("jumpLine(1)")
        for _ in range(count):
            page.keyboard.press("Enter")

    def save(self, page):
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")

    def close(self, page):
        """Close the module without saving, as after the answer to the question."""
        page.evaluate("closeOwners([ownerTab(active)], tabs.find(t => ownerTab(t) !== ownerTab(active)))")

    def rewrite(self, path, text, newline="\n"):
        (self.root / path).write_text(text, encoding="utf-8-sig", newline=newline)

    def source(self, path):
        return (self.root / path).read_text("utf-8-sig")

    def hints(self, page):
        return page.evaluate("""async () => {
            const input = monaco.editor.getEditors().find(e => e.hasTextFocus());
            const list = await bslContext.complete(input.getModel(), input.getPosition(), {}, {});
            return list.suggestions.map(item => item.label);
        }""")

    def test_inline_condition(self):
        self.rewrite(COMMON, "Перем ОбщаяСумма;\nПроцедура Проверка(СуммаЗаказа)\n"
                     "    СуммаОплаты = 1;\n    Сообщить(СуммаОплаты);\nКонецПроцедуры\n")
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("jumpLine(4); editor.getAction('debug.condition').run()")
            inline = page.locator("#dbgPoints .monaco-editor")
            field = page.locator("#dbgPoints [data-condition]")
            choices = page.locator(".suggest-widget.visible .monaco-list-row")
            expect(inline).to_have_count(1)
            self.assertTrue({"ОбщаяСумма", "СуммаЗаказа", "СуммаОплаты", "ЗаполнениеДокументов"}
                            <= set(self.hints(page)))
            page.keyboard.insert_text("СуммаОп")
            expect(choices.first).to_contain_text("СуммаОплаты")
            page.keyboard.press("Enter")
            expect(inline.locator(".view-lines")).to_contain_text("СуммаОплаты")
            page.keyboard.press("Enter")
            expect(inline).to_have_count(0)
            self.wait(page, lambda: self.stored(page), [[4, "СуммаОплаты", True]])
            writes = []
            page.on("request", lambda r: writes.append(r) if r.method == "POST" and r.url.endswith("/api/breakpoints") else None)
            field.click()
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.insert_text("ЗаполнениеДокументов")
            page.keyboard.press(".")
            expect(choices.first).to_contain_text("Заполнить")
            page.keyboard.press("Escape")
            expect(choices).to_have_count(0)
            expect(inline).to_have_count(1)
            page.keyboard.press("Escape")
            expect(field).to_have_value("СуммаОплаты")
            field.focus()
            page.keyboard.press("Enter")
            expect(inline).to_have_count(0)
            self.assertEqual(writes, [])
            field.click()
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.insert_text("СуммаЗаказа\r\n> 0")
            page.keyboard.press("Tab")
            expect(page.locator("#dbgPoints [data-remove]")).to_be_focused()
            expect(field).to_have_value("СуммаЗаказа > 0")
            field.dblclick()
            expect(page.locator("#dbgEditExpression .monaco-editor")).to_be_visible()
            page.click("#wsCancel")
            field.click()
            page.keyboard.press("ControlOrMeta+a")
            page.keyboard.press("Backspace")
            page.click("#dbgPoints th:first-child")
            expect(field).to_have_value("")
            expect(field).to_have_attribute("placeholder", "Без условия")
            self.wait(page, lambda: self.stored(page), [[4, "", True]])

    def test_condition_follows_code_and_fits_panel(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.point(page, 3)
            self.point(page, 7)
            self.insert_above(page, 5)
            page.evaluate("panelDock.show('dbgPoints')")
            expect(page.locator("#dbgPoints [data-rule] [data-condition]")).to_have_count(0)
            row = page.locator("#dbgPoints [data-point='8']")
            popup = page.locator(".suggest-widget.visible")
            for theme, width in (("light", ""), ("dark", "340px")):
                page.evaluate("([theme, width]) => { ideTheme.set(theme); $('dbgPoints').style.maxWidth = width }",
                              [theme, width])
                # In one step: a list that is painted again leaves the found row without a style.
                height = page.evaluate("getComputedStyle(document.querySelector('#dbgPoints [data-point=\"8\"]')).height")
                row.locator("[data-condition]").click()
                expect(page.locator("#dbgPoints .monaco-editor")).to_have_count(1)
                page.keyboard.press("Control+Space")
                expect(popup.locator(".monaco-list-row").first).to_contain_text("Текст")
                expect(row).to_have_css("height", height)
                self.assertTrue(popup.evaluate("""el => {
                    const r = el.getBoundingClientRect();
                    return r.top < $('dbgPoints').getBoundingClientRect().top &&
                        [r.top + 5, r.bottom - 5].every(y => el.contains(document.elementFromPoint(r.left + 8, y)));
                }"""))
                page.keyboard.press("Escape")
                page.locator("#dbgPoints [data-point='12'] [data-condition]").click()
                self.assertNotIn("Текст", self.hints(page))
                page.keyboard.press("Escape")
            page.evaluate("while (active.dirty) editor.trigger('test', 'undo')")
            self.close(page)
            open_module(page, MANAGER)
            field = page.locator("#dbgPoints [data-point='3'] [data-condition]")
            field.click()
            names = self.hints(page)
            self.assertIn("Текст", names)
            self.assertNotIn("Символ", names)
            self.assertEqual(page.evaluate("active.path"), MANAGER)
            page.keyboard.press("Escape")
            self.rewrite(COMMON, "Процедура Другая(ИноеИмя)\n\n    Возврат;\nКонецПроцедуры")
            expect(page.locator("#dbgPoints .dbgOff")).to_have_count(2, timeout=15000)
            field.click()
            self.assertEqual(self.hints(page), [])

    def test_condition_in_other_projects(self):
        addon, external = self.folder / "addon", self.folder / "external"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение", "<CommonModule>Доп</CommonModule>"))
        write(addon, "CommonModules/Доп.xml", descriptor("CommonModule", "Доп"))
        write(external, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        with self.session() as page:
            for folder, kind, name, path in (
                    (addon, "extension", "Дополнение", "CommonModules/Доп/Ext/Module.bsl"),
                    (external, "external", "Обмен", "Обмен/Ext/ObjectModule.bsl")):
                parameter = "Параметр" + name
                write(folder, path, f"Процедура Тест({parameter})\n    Возврат;\nКонецПроцедуры")
                open_module(page, connect(page, folder, kind, name) + path)
                self.point(page, 2)
                if kind == "external":
                    self.wait(page, lambda: self.glyphs(page), [2])
                    self.wait(page, lambda: self.stored(page), [[2, "", True], [2, "", True]])
                open_module(page, COMMON)
                page.evaluate("panelDock.show('dbgPoints')")
                page.locator("#dbgPoints [data-condition]").last.click()
                names = self.hints(page)
                self.assertIn(parameter, names)
                self.assertNotIn("Текст", names)
                page.keyboard.press("Escape")

    def test_close_during_point_save(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("flushTabs()")
            pending = []
            page.route("**/api/breakpoints", pending.append, times=1)
            self.point(page, 3, CONDITION)
            self.wait(page, lambda: len(pending), 1)
            page.evaluate("window.savedAtClose = flushTabs().then(() => debugTools.pointsSeen()); void 0")
            pending[0].continue_()
            self.assertEqual(page.evaluate("savedAtClose"), 2)
            self.assertEqual(self.stored(page), [[3, CONDITION, True]])

    def test_value_menu_after_agent_step(self):
        target = dict(id="t", kind="ManagedClient", user="", number="1", connected=True)
        stop = dict(id="first", error="", frames=[dict(path=COMMON, name="Первый", line=3)])

        def debug(route):
            body = route.request.post_data_json
            if body["op"] == "evaluate":
                value = dict(name="Номер", type="Число", value="1" if body["stop"] == "first" else "2",
                             expandable=False, collection="", path=[])
                return route.fulfill(json=dict(values=[value]))
            route.fulfill(json=dict(session="s1", targets=[target], stops={"t": stop}, version=0))

        with self.session() as page:
            open_module(page, COMMON)
            page.route("**/api/debug", debug)
            page.evaluate("debugTools.started(debugTools.quickOptions(null).debugSettings)")
            page.evaluate("panelDock.show('dbgLocals')")
            menu = page.get_by_role("menuitem", name="Установить новое значение в виде выражения…")
            page.click("#dbgLocals [data-value-menu]")
            expect(menu).to_be_enabled()
            stop.update(id="next", frames=[dict(path=COMMON, name="Второй", line=7)])
            expect(page.locator("#dbgLocals [data-value-row]")).to_contain_text("2")
            menu.click()
            expect(page.locator("#status")).to_have_text("Остановка уже неактуальна")
            expect(page.locator("#dbgNewValue")).to_have_count(0)
            page.click("#dbgLocals [data-value-menu]")
            menu.click()
            expect(page.locator("#dbgNewValue")).to_be_visible()

    def test_agent_point_in_unread_module(self):
        sent = []

        def debug(route):
            body = route.request.post_data_json
            if body["op"] == "points":
                sent.append([p["id"] for p in body["points"]])
            state = dict(session="s1", targets=[], stops={}, version=0)
            if not body.get("session"):
                state["settings"] = dict(points=[])
            route.fulfill(json=state)

        with self.session() as page:
            open_module(page, COMMON)
            page.route("**/api/debug", debug)
            page.evaluate("debugTools.started(debugTools.quickOptions(null).debugSettings)")
            lines = self.source(MANAGER).splitlines()
            point = dict(id="a", path=MANAGER, line=6, code=lines[5].strip(),
                         condition="", enabled=True)
            pending = []
            page.route("**/api/document?path=Catalogs**", pending.append)
            edit = dict(by="agent", id="a", point=point, size=len(lines))
            page.evaluate("edit => debugTools.syncPoints({revision: 1, edits: [edit]})", edit)
            self.wait(page, lambda: len(pending), 1)
            pending[0].continue_()
            expect(page.locator("#dbgPoints [data-point='6']")).to_have_count(1)
            self.wait(page, lambda: sent[-1:], [["a"]])
            self.assertEqual(sent, [["a"]])
            # A module that cannot be read must not hold back the points of the others.
            page.unroute("**/api/document?path=Catalogs**")
            page.route("**/api/document?path=CommonModules**", lambda route: route.fulfill(
                status=500, json=dict(error="Нет доступа")))
            edits = [dict(by="agent", id=key, point=dict(point, id=key, path=path, line=line, code=code), size=size)
                     for key, path, line, code, size in (
                         ("b", "CommonModules/Недоступный/Ext/Module.bsl", 2, "Возврат;", 3),
                         ("c", COMMON, 3, self.source(COMMON).splitlines()[2].strip(), len(self.source(COMMON).splitlines())))]
            page.evaluate("edits => debugTools.syncPoints({revision: 2, edits})", edits)
            self.wait(page, lambda: sorted(sent[-1]), ["a", "c"])

    def test_edit_save_and_reload(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.point(page, 7, CONDITION)
            self.point(page, 3, enabled=False)
            self.shown(page, (7, CONDITION, True), (3, "", False))
            before = [[3, "", False], [7, CONDITION, True]]
            self.insert_above(page)
            self.shown(page, (9, CONDITION, True), (5, "", False))
            self.wait(page, lambda: self.stored(page), before)
            # The file still has the old text, and so have the stored lines.
            page.wait_for_timeout(300)
            self.assertEqual(self.stored(page), before)
            self.save(page)
            self.wait(page, lambda: self.stored(page), [[5, "", False], [9, CONDITION, True]])
            page.reload()
            page.wait_for_function("() => typeof active === 'object' && active?.ready")
            open_module(page, COMMON)
            self.shown(page, (9, CONDITION, True), (5, "", False))
        with self.session() as page:
            open_module(page, COMMON)
            self.shown(page, (9, CONDITION, True), (5, "", False))

    def test_undo_delete_and_join(self):
        first, second = (3, CONDITION, True), (7, "", False)
        with self.session() as page:
            open_module(page, COMMON)
            self.point(page, *first)
            self.point(page, *second)
            self.insert_above(page)
            self.shown(page, (5, *first[1:]), (9, *second[1:]))
            page.keyboard.press("ControlOrMeta+z")
            page.keyboard.press("ControlOrMeta+z")
            self.shown(page, first, second)
            # A line above the first point, then the line of the point itself.
            page.evaluate("jumpLine(1)")
            page.keyboard.press("ControlOrMeta+Shift+k")
            self.shown(page, (2, *first[1:]), (6, *second[1:]))
            page.evaluate("jumpLine(2)")
            page.keyboard.press("ControlOrMeta+Shift+k")
            self.shown(page, (5, *second[1:]))
            page.keyboard.press("ControlOrMeta+z")
            self.shown(page, (2, *first[1:]), (6, *second[1:]))
            page.keyboard.press("ControlOrMeta+Shift+z")
            self.shown(page, (5, *second[1:]))
            page.keyboard.press("ControlOrMeta+z")
            page.keyboard.press("ControlOrMeta+z")
            self.shown(page, first, second)
            # Code typed over the line and a line inserted at its beginning keep the point.
            page.evaluate("editor.setSelection(new monaco.Range(3, 1, 3, 100))")
            page.keyboard.type("А = 1;")
            self.shown(page, first, second)
            page.keyboard.press("Home")
            page.keyboard.press("Enter")
            self.shown(page, (4, *first[1:]), (8, *second[1:]))
            page.evaluate("while (active.dirty) editor.trigger('test', 'undo')")
            self.shown(page, first, second)
            # The user has removed this point, so undo does not return it.
            self.point(page, 4)
            self.insert_above(page, 1)
            page.evaluate("jumpLine(5)")
            page.keyboard.press("F9")
            page.keyboard.press("ControlOrMeta+z")
            self.shown(page, first, second)
            # Two points on one line become one. Closing the draft returns the saved state.
            self.point(page, 4)
            page.evaluate("editor.setPosition({lineNumber: 3, column: 100})")
            page.keyboard.press("Delete")
            self.shown(page, first, (6, *second[1:]))
            self.close(page)
            self.wait(page, lambda: self.rows(page), [list(first), [4, "", True], list(second)])
            self.wait(page, lambda: self.stored(page), self.rows(page))
            open_module(page, COMMON)
            self.shown(page, first, (4, "", True), second)

    def test_replaced_files(self):
        common, manager = self.source(COMMON), self.source(MANAGER)
        with self.session() as page:
            open_module(page, MANAGER)
            self.point(page, 6, enabled=False)
            self.close(page)
            open_module(page, COMMON)
            self.point(page, 7, CONDITION)
            both = [[6, "", False], [7, CONDITION, True]]
            self.wait(page, lambda: self.rows(page), both)
            # One module is open, the other is closed. The line ends change too.
            self.rewrite(COMMON, "// Новая\n// Шапка\n" + common, "\r\n")
            self.rewrite(MANAGER, "// Новая\n" + manager, "\r\n")
            moved = [[7, "", False], [9, CONDITION, True]]
            self.wait(page, lambda: self.rows(page), moved)
            self.assertEqual(self.glyphs(page), [9])
            self.wait(page, lambda: self.stored(page), moved)
            # Another branch has no such code: the point waits for it.
            self.rewrite(COMMON, "// Пусто\n")
            self.wait(page, lambda: self.rows(page), [[7, "", False], [9, CONDITION, True]])
            self.wait(page, lambda: self.glyphs(page), [])
            # Neither typing nor a new point on its line changes a lost point.
            page.evaluate("jumpLine(1)")
            page.keyboard.type("А = 1;")
            for _ in range(8):
                page.keyboard.press("Enter")
            page.keyboard.press("F9")
            self.wait(page, lambda: self.rows(page), [[7, "", False], [9, "", True], [9, CONDITION, True]])
            self.assertEqual(self.glyphs(page), [9])
            page.keyboard.press("F9")
            self.save(page)
            self.rewrite(COMMON, common)
            self.wait(page, lambda: self.rows(page), [[7, "", False], [7, CONDITION, True]])
            self.assertEqual(self.glyphs(page), [7])
            # A shorter text keeps the point whose code it still has.
            self.point(page, 3)
            self.rewrite(COMMON, "    Сообщить(Текст);")
            self.wait(page, lambda: self.rows(page), [[1, "", True], [7, "", False], [7, CONDITION, True]])
            self.assertEqual(self.glyphs(page), [1])
            self.rewrite(COMMON, common)
            self.wait(page, lambda: self.rows(page), [[3, "", True], [7, "", False], [7, CONDITION, True]])
            page.evaluate("jumpLine(3)")
            page.keyboard.press("F9")
            self.wait(page, lambda: self.stored(page), [[7, "", False], [7, CONDITION, True]])
        # The module changes while the IDE is closed.
        self.rewrite(COMMON, "// Новая\n" + common)
        with self.session() as page:
            self.wait(page, lambda: self.rows(page), [[7, "", False], [8, CONDITION, True]])

    def test_moved_lines(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.point(page, 3, CONDITION)
            point = lambda line: self.shown(page, (line, CONDITION, True))
            for start, steps in ((2, (("Down", 2), ("Down", 2), ("Up", 2), ("Up", 3))),
                                 (4, (("Up", 4), ("Down", 3))),
                                 (3, (("Down", 4), ("Up", 3)))):
                page.evaluate("line => jumpLine(line)", start)
                for key, line in steps:
                    page.keyboard.press("Alt+Arrow" + key)
                    point(line)
            page.evaluate("while (active.dirty) editor.trigger('test', 'undo')")
            point(3)

    def test_absent_module_and_failed_load(self):
        manager, both = self.source(MANAGER), [[3, "", True], [6, CONDITION, True]]
        with self.session() as page:
            open_module(page, MANAGER)
            self.point(page, 6, CONDITION)
            self.wait(page, lambda: self.stored(page), both[1:])
            page.evaluate("flushTabs()")
        (self.root / MANAGER).unlink()
        with self.session() as page:
            self.assertEqual(page.evaluate("active.path"), MANAGER)
            open_module(page, COMMON)
            self.point(page, 3)
            # The point of the absent module stays in the list with its known place.
            self.wait(page, lambda: self.rows(page), both)
            self.assertEqual(self.glyphs(page), [3])
            lost = page.locator("#dbgPoints [data-point='6']")
            expect(lost).to_contain_text("Модуль менеджера [строка 6] · Исходник недоступен")
            expect(lost.locator("[data-go]")).to_have_count(0)
            page.evaluate("panelDock.show('dbgPoints')")
            lost.locator("[data-condition]").click()
            self.assertEqual(self.hints(page), [])
            page.keyboard.press("Escape")
            self.wait(page, lambda: self.stored(page), both)
            # Nothing is saved over the points that are not loaded.
            page.route("**/api/breakpoints**", lambda route: route.fulfill(status=500, json={"error": "Проба"}))
            page.reload()
            page.wait_for_function("() => typeof active === 'object' && active?.ready")
            open_module(page, COMMON)
            self.point(page, 5)
            page.unroute("**/api/breakpoints**")
            self.point(page, 7)
            page.wait_for_timeout(300)
            self.assertEqual(self.stored(page), both)
            self.rewrite(MANAGER, manager)
        with self.session() as page:
            self.wait(page, lambda: self.rows(page), both)

    def test_lines_of_the_base_during_a_session(self):
        reply = dict(session="s1", address="", application="Проба", targets=[], stops={}, error="",
                     recording=False, canTerminate=False, version=0)
        settings = dict(types=["Server"], users=[], errors=False, filters=[], points=[])
        state, calls = {"running": True, "stops": {}}, []

        def debug(route):
            body = route.request.post_data_json
            calls.append(body)
            if body["op"] == "points":
                settings["points"] = body["points"]
            if body["op"] == "evaluate":
                return route.fulfill(status=400, json={"error": "Нет значений"})
            answer = dict(reply, stops=state["stops"]) if state["running"] else {}
            if state["stops"]:
                answer["targets"] = [dict(id="t", kind="Server", user="", number="1", connected=True)]
            if body.get("session") != "s1" and state["running"]:
                answer["settings"] = settings
            route.fulfill(json=answer)

        def sent():
            points = [c["points"] for c in calls if c["op"] == "points"]
            return sorted([p["line"], p["condition"], p["enabled"]] for p in points[-1]) if points else None

        def launch(page):
            calls.clear()
            settings["points"] = page.evaluate("(window.options = debugTools.quickOptions(null).debugSettings).points")
            return sorted(p["line"] for p in settings["points"])

        def start(page):
            lines = launch(page)
            page.evaluate("debugTools.started(options)")
            return lines

        def updated(page, *projects, save=False):
            """The reader reports an update of the base. The module is saved just after it."""
            page.evaluate("debugTools.basesUpdated([{chainId: 'c', state: 'running'}])")
            if save:
                self.save(page)
            page.evaluate("""updated => debugTools.basesUpdated(
                [{chainId: 'c', state: 'done', base: 'Проба', updated}])""", projects)

        with self.session() as page:
            open_module(page, COMMON)
            self.point(page, 7, CONDITION)
            self.insert_above(page)
            self.shown(page, (9, CONDITION, True))
            page.route("**/api/debug", debug)
            self.assertEqual(start(page), [7])
            page.wait_for_function("debugTools.connected()")
            self.save(page)
            page.wait_for_timeout(300)
            self.assertIsNone(sent())
            self.point(page, 5, enabled=False)
            self.wait(page, sent, [[3, "", False], [7, CONDITION, True]])
            # This code is not in the base yet.
            page.evaluate("jumpLine(1)")
            page.keyboard.type("А = 1;")
            page.keyboard.press("F9")
            expect(page.locator("#status")).to_contain_text("ещё нет в базе")
            self.shown(page, (1, "", True), (5, "", False), (9, CONDITION, True))
            self.wait(page, sent, [[3, "", False], [7, CONDITION, True]])
            # The page is reloaded, the session goes on.
            self.save(page)
            page.reload()
            page.wait_for_function("() => typeof active === 'object' && active?.ready && debugTools.connected()")
            open_module(page, COMMON)
            self.shown(page, (1, "", True), (5, "", False), (9, CONDITION, True))
            self.wait(page, sent, [[3, "", False], [7, CONDITION, True]])
            self.point(page, 8)
            self.wait(page, sent, [[3, "", False], [6, "", True], [7, CONDITION, True]])
            state["stops"] = {"t": dict(id="r", error="", frames=[dict(name="Проба", line=4, path=COMMON)])}
            page.wait_for_function("editor.getPosition().lineNumber === 6")
            state["stops"] = {}
            page.evaluate("jumpLine(8)")
            page.keyboard.press("F9")
            self.wait(page, sent, [[3, "", False], [7, CONDITION, True]])
            # Only the updated project gets new lines, and only those the update has read.
            updated(page, "other")
            self.point(page, 8)
            self.wait(page, sent, [[3, "", False], [6, "", True], [7, CONDITION, True]])
            page.evaluate("jumpLine(8)")
            page.keyboard.press("F9")
            self.insert_above(page, 1)
            updated(page, "main", save=True)
            self.wait(page, sent, [[1, "", True], [5, "", False], [9, CONDITION, True]])
            page.evaluate("jumpLine(1)")
            page.keyboard.press("ControlOrMeta+Shift+k")
            self.save(page)
            self.shown(page, (1, "", True), (5, "", False), (9, CONDITION, True))
            state["running"] = False
            page.wait_for_function("!debugTools.connected()")
            state["running"] = True
            self.assertEqual(launch(page), [1, 5, 9])
            # This point is added while 1C starts.
            self.point(page, 8)
            page.evaluate("debugTools.started(options)")
            page.wait_for_function("debugTools.connected()")
            self.wait(page, sent, [[1, "", True], [5, "", False], [8, "", True], [9, CONDITION, True]])
            page.wait_for_timeout(300)
            self.assertEqual(len([c for c in calls if c["op"] == "points"]), 1)
            # A stop is shown at its code, although the text has moved since the start.
            self.insert_above(page, 1)
            state["stops"] = {"t": dict(id="x", error="", frames=[dict(name="Проба", line=9, path=COMMON)])}
            page.wait_for_function("editor.getPosition().lineNumber === 10")
            expect(page.locator("#dbgStatus")).to_have_text("Строка 9")


if __name__ == "__main__":
    unittest.main()
