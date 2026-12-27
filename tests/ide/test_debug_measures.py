"""Performance measurements with the reader, Chromium and the simulated debug server."""

from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
import debug_measures
from debug_session import DebugSession
import storage
import test_mcp_debug
from test_debug_errors import module_id
from test_module_panel import Browser, COMMON, expect, wait_for_ide


def row(line, count, pure, code="Расчёт", kind="Server", path=COMMON):
    return dict(name=path, path=path, line=line, count=count, pure=pure, total=pure + 1, code=code,
                kind=kind, calls=count // 2)


def save(root, number, rows):
    debug_measures.save(storage.runtime(root.resolve()), f"{number:032x}", "Проверка", 1700000000 + number, 12.5, rows)


def command(page, button):
    page.click("#dbgMenuButton")
    page.click("#" + button)


class Recording(test_mcp_debug.Debugger):
    def test_stop_before_targets_report(self):
        self.debug()
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(self.url)
        wait_for_ide(page)
        expect(page.locator("#dbgMeasure")).to_be_enabled()
        command(page, "dbgMeasure")
        expect(page.locator("#dbgMeasureNotice")).to_have_text("Идёт замер")
        command(page, "dbgMeasure")
        expect(page.locator("#dbgMeasureNotice")).to_contain_text("не сохранён")
        uid = self.session1c.measure_id
        report = (f"<result><cmdID>measureResultProcessing</cmdID><measure><sessionID>{uid}</sessionID>"
                  f"<targetID>{test_mcp_debug.TARGET}</targetID><performanceFrequency>10</performanceFrequency>"
                  f"<moduleData>{module_id(self.root, COMMON)}<lineInfo><lineNo>3</lineNo><frequency>5</frequency>"
                  "<pureDurability>20</pureDurability></lineInfo></moduleData></measure></result>")

        def history(action="list", **fields):
            return self.post("/api/debug", op="measures", action=action, **fields)

        self.assertEqual(history()["items"], [])
        self.fake.events.put(report)
        expect(page.locator("#dbgResults tbody td:nth-child(4)")).to_have_text("5")
        item, = history()["items"]
        self.assertEqual((item["application"], item["count"]), ("База", 1))
        history("rename", id=item["id"], name="Первый")
        self.fake.events.put(report)
        expect(page.locator("#dbgResults tbody td:nth-child(4)")).to_have_text("10")
        page.click("#dbgBack")
        expect(page.locator("[data-measure]")).to_contain_text("Первый")
        history("delete", ids=[item["id"]])
        version = self.session1c.version
        self.fake.events.put(report)
        self.wait(lambda: self.session1c.version, version + 1)
        self.assertEqual(history()["items"], [])

    def test_disconnect_without_reports(self):
        self.debug()
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.goto(self.url)
        wait_for_ide(page)
        expect(page.locator("#dbgMeasure")).to_be_enabled()
        command(page, "dbgMeasure")
        expect(page.locator("#dbgMeasureNotice")).to_have_text("Идёт замер")
        command(page, "dbgDisconnect")
        expect(page.locator("#dbgMeasureNotice")).to_contain_text("Замер не сохранён")

    def test_outside_workspace_and_disconnect(self):
        area = self.folder.resolve() / "area"
        runtime = storage.runtime(area)
        session = DebugSession("x", dict(owner="main", base=dict(name="База")), self.ws.state["projects"])
        session.http = Mock()
        with storage.workspace_scope(SimpleNamespace(runtime=runtime)):
            session.measure(True)
        session.rows[1] = row(1, 5, 1)
        session.close()
        self.assertEqual(len(debug_measures.history(runtime)), 1)
        self.assertFalse((self.ws.runtime / "measures").exists())
        self.assertFalse((self.root / ".build").exists())


class Measurements(Browser):
    def test_popout_preserves_results(self):
        save(self.root, 1, [row(i, i, i, "Расчёт") for i in range(1, 220)])
        with self.session() as page:
            self.panel(page, 1).click()
            page.fill("#dbgFilter", "Расчёт")
            page.click('[data-sort="line"]')
            page.eval_on_selector("#dbgResults", "el => el.scrollTop = 420")
            with page.expect_popup() as event:
                page.click("#dbgMeasurePanel .panelDetach")
            window = event.value
            window.wait_for_function("document.getElementById('dbgResults')?.scrollTop === 420")
            expect(window.locator("#dbgFilter")).to_have_value("Расчёт")
            expect(window.locator('#dbgResults th[aria-sort] [data-sort="line"]')).to_be_visible()
            window.fill("#dbgFilter", "расчёт")
            window.click("#dbgMeasurePanel .panelDetach")
            expect(page.locator("#dbgFilter")).to_have_value("расчёт")
            page.locator('#dbgMeasurePanel .dockTab[aria-selected=true]').dblclick()
            expect(page.locator("#dbgMeasurePanel.panelZoom")).to_be_visible()
            page.locator("#dbgResults [data-index]").first.click()
            expect(page.locator("#dbgMeasurePanel.panelZoom")).to_have_count(0)

    def panel(self, page, count):
        command(page, "dbgShowMeasure")
        entries = page.locator("[data-measure]")
        expect(entries).to_have_count(count)
        return entries

    def test_retention_and_damage(self):
        for i in range(51):
            save(self.root, i, [row(i, 1, 1)])
        runtime = storage.runtime(self.root.resolve())
        folder = runtime / "measures"
        self.assertEqual(len(list(folder.iterdir())), 50)
        self.assertFalse(debug_measures.path_for(runtime, "0" * 32).exists())
        path = debug_measures.path_for(runtime, f"{1:032x}")
        path.write_bytes(b"broken")
        debug_measures.path_for(runtime, f"{2:032x}").write_bytes(b"{}\n")
        self.assertEqual(len(debug_measures.history(runtime)), 48)
        with self.assertRaises(ValueError):
            debug_measures.command(runtime, dict(action="delete", ids=[path.stem, "../bad"]))
        self.assertTrue(path.exists())
        with patch("debug_measures.atomic_write", side_effect=OSError):
            with self.assertRaises(OSError):
                save(self.root, 52, [row(52, 1, 1)])
        self.assertEqual(len(list(folder.iterdir())), 50)

    def test_sort_filter_and_navigate(self):
        save(self.root, 1, [row(3, 10, 2), row(7, 2, 5, "Итог", "ManagedClient"), row(4, 10, 3, "Печать")])
        with self.session() as page:
            self.panel(page, 1).click()
            lines = page.locator("#dbgResults tbody td:nth-child(2)")
            expect(lines).to_have_text(["7", "4", "3"])
            expect(page.locator("#dbgResults th[aria-sort]")).to_have_attribute("aria-sort", "descending")
            calls = page.locator('[data-sort="count"]')
            expect(calls).to_have_css("display", "block")
            calls.click()
            expect(lines).to_have_text(["7", "3", "4"])
            page.keyboard.press("Enter")
            expect(lines).to_have_text(["3", "4", "7"])
            expect(calls).to_be_focused()
            expect(calls).to_contain_text("↓")
            for key in ("name", "line", "code", "time", "share", "subject", "calls"):
                page.click(f'[data-sort="{key}"]')
                expect(page.locator(f'th[aria-sort="ascending"] [data-sort="{key}"]')).to_have_count(1)
            field = page.locator("#dbgFilter")
            field.evaluate("el => window.originalFilter = el")
            field.press_sequentially("общего  ИТОГ")
            expect(field).to_be_focused()
            self.assertTrue(field.evaluate("el => el === window.originalFilter"))
            expect(lines).to_have_text(["7"])
            expect(page.locator("#dbgSum")).to_contain_text("1 из 3 · 5.0000000 с")
            share = page.locator("#dbgResults tbody td:nth-child(6)")
            expect(share).to_have_text("50.00")
            page.uncheck('[data-context="client"]')
            expect(lines).to_have_count(0)
            field.press("Escape")
            expect(field).to_have_value("")
            expect(lines).to_have_count(2)
            expect(share).to_have_text(["20.00", "30.00"])
            page.check("#dbgTotal")
            expect(share).to_have_text(["23.08", "30.77"])
            page.click('#dbgResults [data-line="3"] td:nth-child(3)')
            page.wait_for_function("active?.ready && editor.getPosition()?.lineNumber === 3")

    def test_history_after_restart(self):
        for i in range(30):
            save(self.root, i, [row(i, 3, 1)])
        with self.session() as page:
            entries = self.panel(page, 30)
            entry = entries.last
            entry.click(modifiers=["ControlOrMeta"])
            page.keyboard.press("F2")
            page.fill("#dbgMeasureName", "Сверка")
            page.click("#wsApply")
            expect(entry).to_contain_text("Сверка")
        with self.session() as page:
            entries = self.panel(page, 30)
            entry = entries.last
            expect(entry).to_contain_text("Сверка")
            entry.click(modifiers=["ControlOrMeta"])
            scroll = page.locator("#dbgMeasureList")
            top = scroll.evaluate("el => el.scrollTop")
            self.assertGreater(top, 0)
            page.keyboard.press("Enter")
            expect(page.locator("#dbgMeasureTitle")).to_have_text("Сверка")
            page.click("#dbgBack")
            expect(entry).to_have_attribute("aria-selected", "true")
            self.assertEqual(scroll.evaluate("el => el.scrollTop"), top)
            entries.nth(27).click(modifiers=["Shift"])
            selected = page.locator("[data-measure].dbgSelected")
            expect(selected).to_have_count(3)
            expect(page.locator("#dbgCompare")).to_be_disabled()
            entries.nth(28).click(button="right")
            page.get_by_role("menuitem", name="Удалить", exact=True).click()
            question = page.locator("dialog.question")
            expect(question).to_have_count(1)
            question.get_by_role("button", name="Удалить", exact=True).click()
            expect(entries).to_have_count(27)
            entries.first.click(modifiers=["ControlOrMeta"])
            page.keyboard.press("ControlOrMeta+a")
            expect(selected).to_have_count(27)
            entries.first.click(button="right")
            page.get_by_role("menuitem", name="Удалить все").click()
            page.keyboard.press("Escape")
            expect(question).to_have_count(0)
            expect(entries).to_have_count(27)
            entries.first.click(button="right")
            page.get_by_role("menuitem", name="Удалить все").click()
            question.get_by_role("button", name="Удалить", exact=True).click()
            expect(entries).to_have_count(0)

    def test_compare(self):
        save(self.root, 1, [row(3, 10, 2), row(10, 2, 0), row(15, 4, 1), row(5, 1, 1, "Печать")])
        save(self.root, 2, [row(11, 3, 1), row(4, 5, 3), row(15, 4, 1), row(5, 1, 1, "Печать", "ManagedClient")])
        with self.session() as page:
            entries = self.panel(page, 2)
            entries.first.click(modifiers=["ControlOrMeta"])
            expect(page.locator("#dbgCompare")).to_be_disabled()
            entries.last.click(modifiers=["ControlOrMeta"])
            self.assertEqual(len(set(entries.evaluate_all("rows => rows.map(r => getComputedStyle(r).backgroundColor)"))), 1)
            page.click("#dbgCompare")
            title = page.locator("#dbgMeasureTitle")
            expect(title).to_contain_text("17 выз. · 4.0000000 с")
            expect(title).to_contain_text("13 выз. · 6.0000000 с")
            table = page.locator("#dbgResults")
            expect(table.locator("tbody tr")).to_have_count(5)
            expect(table.locator('[data-line="4"] td').nth(5)).to_have_text("-50.00")
            expect(table.locator('[data-line="4"] td').nth(8)).to_have_text("+50.00")
            expect(table.locator('[data-line="11"] td').nth(5)).to_have_text("+50.00")
            expect(table.locator('[data-line="11"] td').nth(8)).to_have_text("новая")
            expect(table.locator('[data-line="5"] td:nth-child(6)')).to_have_text(["новая", "нет"])
            page.fill("#dbgFilter", "расчёт")
            page.click('[data-sort="counts"]')
            expect(table.locator("tbody td:nth-child(2)")).to_have_text(["4", "15", "11"])
            page.click("#dbgSwap")
            expect(table.locator('[data-line="3"] td').nth(5)).to_have_text("+100.00")
            expect(table.locator('[data-line="3"] td').nth(8)).to_have_text("-33.33")
            expect(table.locator("tbody tr")).to_have_count(3)
            page.click("#dbgBack")
            expect(page.locator("[data-measure].dbgSelected")).to_have_count(2)
            entries.first.click(button="right")
            page.get_by_role("menuitem", name="Сравнить").click()
            expect(table.locator("tbody tr")).to_have_count(5)

    def test_selection_changes_while_opening(self):
        for i in (1, 2):
            save(self.root, i, [row(i, 1, 1)])
        with self.session() as page:
            pending = []
            page.route("**/api/debug", lambda route: pending.append(route)
                       if route.request.post_data_json.get("action") == "open" else route.continue_())
            entries = self.panel(page, 2)
            with page.expect_request(lambda r: r.url.endswith("/api/debug") and r.post_data_json.get("action") == "open"):
                entries.first.click()
            entries.last.click(modifiers=["ControlOrMeta"])
            with page.expect_request_finished(lambda r: r == pending[0].request):
                pending[0].fulfill(json=dict(rows=[row(2, 1, 1)]))
            page.unroute("**/api/debug")
            page.click("#dbgCompare")
            expect(page.locator("#dbgSwap")).to_be_visible()

    def test_repeated_statements(self):
        save(self.root, 1, [row(10, 2, 1), row(20, 4, 2)])
        # The first row in the new report is a further copy of the same statement.
        save(self.root, 2, [row(35, 7, 3), row(19, 5, 2), row(10, 3, 1)])
        with self.session() as page:
            entries = self.panel(page, 2)
            entries.last.click(modifiers=["ControlOrMeta"])
            entries.first.click(modifiers=["ControlOrMeta"])
            page.click("#dbgCompare")
            expect(page.locator("#dbgResults tbody td:nth-child(4)")).to_have_text(["—", "4", "2"])
            page.click("#dbgSwap")
            expect(page.locator('#dbgResults [data-line="20"] td:nth-child(4)')).to_have_text("5")
            expect(page.locator('#dbgResults [data-line="35"] td:nth-child(6)')).to_have_text("нет")

    def test_repeated_statements_keep_their_order(self):
        save(self.root, 1, [row(5, 5, 1), row(8, 3, 1), row(50, 9, 1)])
        # Two lines are added above. The last statement has not been run.
        save(self.root, 2, [row(10, 30, 1), row(7, 50, 1)])
        with self.session() as page:
            entries = self.panel(page, 2)
            entries.last.click(modifiers=["ControlOrMeta"])
            entries.first.click(modifiers=["ControlOrMeta"])
            page.click("#dbgCompare")
            page.click('[data-sort="line"]')
            expect(page.locator("#dbgResults tbody td:nth-child(6)")).to_have_text(["+900.00", "+900.00", "нет"])

    def test_lines_without_source(self):
        for number, lines in ((1, (5, 7)), (2, (7, 9))):
            save(self.root, number, [row(line, 1, 1, "", path="") for line in lines])
        with self.session() as page:
            entries = self.panel(page, 2)
            entries.first.click(modifiers=["ControlOrMeta"])
            entries.last.click(modifiers=["ControlOrMeta"])
            page.click("#dbgCompare")
            page.click('[data-sort="line"]')
            expect(page.locator("#dbgResults tbody td:nth-child(6)")).to_have_text(["нет", "0.00", "новая"])

    def test_double_click(self):
        save(self.root, 1, [row(3, 1, 1)])
        with self.session() as page:
            self.panel(page, 1).click()
            line = page.locator("#dbgResults [data-line]")
            expect(line).to_have_count(1)
            heading = page.locator('[data-sort="line"]')
            heading.hover()
            # The second click of the double one on the list.
            page.mouse.down(click_count=2)
            page.mouse.up(click_count=2)
            expect(page.locator("#dbgResults th[aria-sort]")).to_contain_text("Время")
            heading.click()
            expect(page.locator("#dbgResults th[aria-sort]")).to_contain_text("Строка")
            line.click()
            page.wait_for_function("active?.ready && editor.getPosition()?.lineNumber === 3")

    def test_large(self):
        save(self.root, 1, [row(i, i, i / 1000, f"Строка {i}") for i in range(1, 20001)])
        self.assertLess(next((self.root / ".metadata/BetterTools/measures").glob("*.btm")).stat().st_size, 800000)
        with self.session() as page:
            self.panel(page, 1).click()
            lines = page.locator("#dbgResults tbody td:nth-child(2)")
            expect(lines).to_have_count(300)
            expect(lines.first).to_have_text("20000")
            page.click("#dbgMore")
            expect(lines).to_have_count(600)
            page.click('[data-sort="line"]')
            expect(lines).to_have_count(300)
            expect(lines.first).to_have_text("1")
            page.fill("#dbgFilter", "СТРОКА 19999")
            expect(lines).to_have_text(["19999"])
