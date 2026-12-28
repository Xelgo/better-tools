"""Automatic saving of changed modules. The clock of the page is substituted, so a test decides when it is time."""

from contextlib import contextmanager
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from test_module_panel import CATALOG, COMMON, DOCUMENT, FORM, MANAGER, ROOT, Browser, expect, open_module

sys.path.insert(0, str(ROOT / "ZCode/packages/desktop/one-c"))
import ide_settings

FORM_MODULE = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl"
CARD = f"Catalogs/{CATALOG}.xml"
SECONDS, TICK = 600, "10:01"
FAILED = "Не удалось сохранить автоматически."
PLACE = """() => JSON.stringify([editor.getPosition(), editor.getScrollTop(), editor.getScrollLeft(),
    document.activeElement.className, active.path])"""
# The files of the test have Windows line endings on Windows, and Python reads them as "\n".
TEXT = "editor.getModel().getValue(monaco.editor.EndOfLinePreference.LF)"


def edit(page, text, line=1):
    """Change the module as typing does, but without suggestions and indents."""
    page.evaluate("""([text, line]) => active.model.pushEditOperations([], [{
        range: new monaco.Range(line, 1, line, 1), text }], () => null)""", [text, line])


class Values(unittest.TestCase):
    def test_seconds(self):
        settings = dict(bindings={}, profiles=[], selected=0)
        for seconds in (0, 1, 3600):
            ide_settings.validate(dict(settings, autosave=seconds))
        for seconds in (-1, 3601, 1.5, True, "60", None):
            with self.subTest(seconds=seconds), self.assertRaisesRegex(ValueError, "автосохранение"):
                ide_settings.validate(dict(settings, autosave=seconds))

    def test_previous_versions_read_the_other_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = SimpleNamespace(file=Path(folder).resolve() / "workspace.json")
            settings = dict(bindings={}, profiles=[], selected=0)
            for seconds in (40, 0):
                ide_settings.save(workspace, dict(settings, autosave=seconds))
                self.assertEqual(ide_settings.load(workspace).get("autosave", 0), seconds)
                # They refuse the whole file for an unknown key.
                self.assertEqual(json.loads((Path(folder) / "ide-settings.json").read_text("utf8")), settings)
            (Path(folder) / "autosave.json").write_text('{"autosave": "often"}', "utf8")
            self.assertEqual(ide_settings.load(workspace), settings)


class Autosave(Browser):
    def setUp(self):
        super().setUp()
        module = self.root / COMMON
        module.write_text(module.read_text("utf-8-sig") + "А = 1;\n" * 200, "utf-8-sig")
        self.saves = []

    @contextmanager
    def watched(self):
        """A page with a substituted clock that counts the save requests."""
        with self.session() as page:
            page.on("request", lambda r: r.url.endswith("/api/save") and self.saves.append(r.post_data_json["path"]))
            page.clock.install()
            yield page

    @contextmanager
    def autosaving(self):
        with self.watched() as page:
            self.setting(page, SECONDS)
            yield page

    def section(self, page):
        page.click("#ideSettings")
        page.click('[data-section="editor"]')

    def apply(self, page):
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()

    def setting(self, page, seconds):
        self.section(page)
        page.fill("#wsAutosave", str(seconds))
        self.apply(page)

    def stored(self):
        file, = (self.root / ".BetterTools").glob("*/autosave.json")
        return json.loads(file.read_text("utf8"))["autosave"]

    def tick(self, page):
        page.clock.fast_forward(TICK)

    def idle(self, page):
        """Requests that must not appear have had their time."""
        page.wait_for_timeout(300)

    def wait(self, page, read, expected):
        for _ in range(300):
            if read() == expected:
                return
            page.wait_for_timeout(50)
        self.assertEqual(read(), expected)

    def saved(self, page):
        page.wait_for_function("!tabs.some(t => t.mode === 'bsl' && (t.dirty || t.saving))")

    def source(self, path):
        return (self.root / path).read_text("utf-8-sig")

    def test_off_by_default_takes_effect_at_once_and_is_remembered(self):
        with self.watched() as page:
            open_module(page, COMMON)
            edit(page, "// первое\n")
            self.tick(page)
            self.idle(page)
            self.assertEqual(self.saves, [])
            # No restart: the draft that is already there is saved.
            self.setting(page, SECONDS)
            self.assertEqual(self.stored(), SECONDS)
            self.tick(page)
            self.saved(page)
            self.assertIn("// первое", self.source(COMMON))
            # Nothing has changed, nothing is sent.
            self.tick(page)
            self.idle(page)
            self.assertEqual(len(self.saves), 1)
            self.setting(page, 0)
            self.assertEqual(self.stored(), 0)
            edit(page, "// второе\n")
            self.tick(page)
            self.idle(page)
            self.assertEqual(len(self.saves), 1)
            self.setting(page, SECONDS)
            self.tick(page)
            self.saved(page)
            page.reload()
            open_module(page, COMMON)
            edit(page, "// после перезагрузки\n")
            self.tick(page)
            self.saved(page)
            self.assertIn("// после перезагрузки", self.source(COMMON))
            self.section(page)
            expect(page.locator("#wsAutosave")).to_have_value(str(SECONDS))
            page.click("#resetEditorSettings")
            expect(page.locator("#wsAutosave")).to_have_value("0")
            self.apply(page)
            self.assertEqual(self.stored(), 0)

    def test_modules_are_saved_quietly_and_nothing_else(self):
        with self.autosaving() as page:
            open_module(page, MANAGER)
            edit(page, "// менеджер\n")
            page.evaluate("active.pinned = true")
            open_module(page, FORM_MODULE)
            edit(page, "// форма\n")
            page.evaluate("path => window.openReference(path)", CARD)
            comment = page.locator('#objectPage [data-key="Comment"] textarea')
            comment.fill("Черновик карточки")
            open_module(page, COMMON)
            page.evaluate("jumpLine(150)")
            before = page.evaluate(TEXT)
            # Typed by the editor itself: under the substituted clock Monaco fails to measure the delay of real keys.
            page.evaluate("""() => {
                editor.trigger('test', 'cursorEnd');
                editor.trigger('keyboard', 'type', {text: '\\nСообщ'});
                editor.trigger('test', 'editor.action.triggerSuggest');
            }""")
            suggestions = page.locator(".suggest-widget.visible")
            expect(suggestions).to_be_visible()
            place, typed = page.evaluate(PLACE), page.evaluate(TEXT)
            self.assertNotEqual(typed, before)
            page.evaluate("""() => {
                window.said = [];
                new MutationObserver(() => said.push($('status').textContent))
                    .observe($('status'), {childList: true, characterData: true, subtree: true});
            }""")
            self.tick(page)
            self.saved(page)
            entries = page.request.get(page.evaluate("location.origin") + "/api/events").json()["entries"]
            self.assertFalse(any(e["source"] == "Сохранение" for e in entries), entries)
            self.assertIn("// менеджер", self.source(MANAGER))
            self.assertIn("// форма", self.source(FORM_MODULE))
            self.assertEqual(self.source(COMMON), typed)
            # Forms and objects wait for the command.
            self.assertNotIn("Черновик карточки", self.source(CARD))
            self.assertTrue(page.evaluate("tabs.find(t => t.mode === 'object').dirty"))
            self.assertEqual(page.evaluate(PLACE), place)
            expect(suggestions).to_be_visible()
            # The watcher has seen the saved manager module of the catalog, whose card has a draft.
            page.wait_for_function("tabs.find(t => t.mode === 'object').pendingMetadata")
            self.assertEqual([text for text in page.evaluate("said") if "Сохран" in text or "состав" in text], [])
            # The history of the draft is there as well.
            page.evaluate("() => { while (active.model.canUndo()) editor.trigger('test', 'undo'); }")
            self.assertEqual(page.evaluate(TEXT), before)
            self.assertTrue(page.evaluate("active.dirty"))

    def test_one_save_at_a_time_and_typing_goes_on(self):
        with self.autosaving() as page:
            held = []
            open_module(page, COMMON)
            page.route("**/api/save", lambda route: held.append(route))
            edit(page, "// первое\n")
            self.tick(page)
            self.wait(page, lambda: len(held), 1)
            self.assertFalse(page.evaluate("editor.getOption(monaco.editor.EditorOption.readOnly)"))
            expect(page.locator("#save")).to_be_enabled()
            edit(page, "// второе\n")
            self.tick(page)
            self.idle(page)
            self.assertEqual(len(held), 1)
            held[0].continue_()
            page.wait_for_function("!active.saving")
            # What was typed meanwhile is still a draft.
            self.assertTrue(page.evaluate("active.dirty"))
            self.assertNotIn("// второе", self.source(COMMON))
            self.tick(page)
            self.wait(page, lambda: len(held), 2)
            held[1].continue_()
            self.saved(page)
            self.assertIn("// второе", self.source(COMMON))
            # The save command given during an automatic save is not lost.
            edit(page, "// третье\n")
            self.tick(page)
            self.wait(page, lambda: len(held), 3)
            edit(page, "// четвёртое\n")
            page.keyboard.press("Control+s")
            self.idle(page)
            self.assertEqual(len(held), 3)
            held[2].continue_()
            self.wait(page, lambda: len(held), 4)
            held[3].continue_()
            self.saved(page)
            self.assertIn("// четвёртое", self.source(COMMON))
            expect(page.locator("#status")).to_contain_text("Сохранено")

    def test_points_keep_the_lines_of_the_saved_text(self):
        def lines():
            return [point["line"] for point in page.request.get(page.url + "api/breakpoints").json()["points"]]

        with self.autosaving() as page:
            held = []
            open_module(page, COMMON)
            page.evaluate("jumpLine(3)")
            page.keyboard.press("F9")
            self.wait(page, lines, [3])
            page.route("**/api/save", lambda route: held.append(route))
            edit(page, "// ниже точки\n", 10)
            self.tick(page)
            self.wait(page, lambda: len(held), 1)
            edit(page, "// выше точки\n")
            held[0].continue_()
            page.wait_for_function("!active.saving")
            page.wait_for_timeout(1000)
            self.assertEqual(lines(), [3])
            self.tick(page)
            self.wait(page, lambda: len(held), 2)
            held[1].continue_()
            self.wait(page, lines, [4])

    def test_changed_file_and_failure_are_reported_once(self):
        def reports():
            return page.evaluate("text => reports.filter(r => r.startsWith(text)).length", FAILED)

        with self.autosaving() as page:
            page.evaluate("""() => {
                window.reports = [];
                const report = eventLog.report;
                eventLog.report = (level, message) => { reports.push(message); report.call(eventLog, level, message); };
            }""")
            open_module(page, COMMON)
            edit(page, "// мой\n")
            text = self.source(COMMON)
            (self.root / COMMON).write_text("// чужой\n" + text, "utf-8-sig")
            self.tick(page)
            self.wait(page, reports, 1)
            self.assertTrue(self.source(COMMON).startswith("// чужой"))
            self.assertTrue(page.evaluate("active.dirty && editor.getValue().startsWith('// мой')"))
            self.tick(page)
            self.tick(page)
            self.idle(page)
            self.assertEqual(self.saves, [COMMON])
            edit(page, "// ещё\n")
            self.tick(page)
            self.wait(page, lambda: len(self.saves), 2)
            page.wait_for_function("!active.saving")
            self.assertEqual(reports(), 1)
            self.assertTrue(self.source(COMMON).startswith("// чужой"))
            expect(page.locator("#status")).to_contain_text("Файл изменён на диске")

            open_module(page, MANAGER)
            page.route("**/api/save", lambda route: route.fulfill(status=500, json={"error": "Диск заполнен."}))
            edit(page, "// один\n")
            self.tick(page)
            self.wait(page, reports, 2)
            # The reason stays in the status line of this tab.
            edit(page, "// два\n")
            expect(page.locator("#status")).to_have_text("Диск заполнен.")
            self.tick(page)
            self.wait(page, lambda: self.saves.count(MANAGER), 2)
            page.wait_for_function("!active.saving")
            self.tick(page)
            self.idle(page)
            self.assertEqual((self.saves.count(MANAGER), reports()), (2, 2))
            page.unroute("**/api/save")
            edit(page, "// три\n")
            self.tick(page)
            page.wait_for_function("!active.dirty && !active.saving")
            self.assertIn("// три", self.source(MANAGER))
            expect(page.locator("#status")).not_to_contain_text("Диск")

    def test_waits_for_a_window_the_platform_and_skips_read_only(self):
        with self.autosaving() as page:
            open_module(page, COMMON)
            edit(page, "// черновик\n")
            page.click("#ideSettings")
            self.tick(page)
            self.idle(page)
            self.assertEqual(self.saves, [])
            page.click("#wsCancel")
            page.evaluate("() => { window.busyBefore = projects.busy; projects.busy = () => true; }")
            self.tick(page)
            self.idle(page)
            self.assertEqual(self.saves, [])
            page.evaluate("() => { projects.busy = busyBefore; window.was = active.support; active.support = 0; }")
            self.tick(page)
            self.idle(page)
            self.assertEqual(self.saves, [])
            page.evaluate("active.support = was")
            self.tick(page)
            self.saved(page)
            self.assertEqual(self.saves, [COMMON])


if __name__ == "__main__":
    unittest.main()
