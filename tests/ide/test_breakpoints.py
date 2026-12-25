"""Breakpoints of the debugger follow their code, and 1C keeps the lines of the module in the base."""

import unittest

import test_module_panel
from test_module_panel import COMMON, MANAGER, expect, open_module

CONDITION = 'Текст = "Проба"'


class Breakpoints(test_module_panel.Browser):
    def point(self, page, line, condition="", enabled=True):
        page.evaluate("line => jumpLine(line)", line)
        page.keyboard.press("F9")
        page.wait_for_function("line => [...document.querySelectorAll('#dbgPoints [data-point]')]"
                               ".some(tr => tr.dataset.point === String(line))", arg=line)
        page.evaluate("""([line, condition, enabled]) => {
            const field = name => [...document.querySelectorAll('#dbgPoints [data-point]')]
                .find(tr => tr.dataset.point === String(line)).querySelector(`[data-${name}]`);
            const change = (input, key, value) => {
                if (input[key] === value) return;
                input[key] = value;
                input.dispatchEvent(new Event('change', {bubbles: true}));
            };
            change(field('condition'), 'value', condition);
            change(field('enable'), 'checked', enabled);
        }""", [line, condition, enabled])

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
