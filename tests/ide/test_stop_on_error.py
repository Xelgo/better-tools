"""Rules "stop on error" in the list of breakpoints, in the dialogs and in the session, and the places of the points."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from threading import Thread
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

import test_mcp_debug
import stop_rules
from check_forms import descriptor, write
from clean_dump import DOCUMENT, FORM
from test_debug_errors import module_id
from test_debug_menu import CONTRAST
from test_mcp_debug import TARGET, Debugger, Server1C, encoded
from test_module_panel import COMMON, MANAGER, expect, open_module

ALL = "Все исключения"
FIRST, SECOND = "Деление на 0; повтор", 'Поле объекта не обнаружено ("Имя" <1>)'
OFF = dict(errors=False, filters=[])
# The contrast of the icon with the pressed button, measured as in the menu.
BUTTON = CONTRAST.replace('document.querySelector("#dbgMenu")', 'document.querySelector("#dbgErrorRules")').replace(
    '"#dbgMenu [data-icon] svg"', '"#dbgErrorRules svg"')


def rule(text, enabled=True):
    return dict(text=text, enabled=enabled)


class Server(Server1C):
    """The debug server also remembers the rules and refuses the commands named by a test."""

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        command = self.path.partition("cmd=")[2].partition("&")[0]
        if command in self.server.__dict__.setdefault("refused", set()):
            reply = "<exception><descr>Сервер занят</descr></exception>".encode()
            self.send_response(500)
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
            return
        if command == "setBreakOnRTE":
            state = [(node.tag.rpartition("}")[2], node.text) for node in ElementTree.fromstring(data).iter()]
            values = dict(state)
            self.server.__dict__.setdefault("rules", []).append((
                values["stopOnErrors"], values["analyzeErrorStr"], [text for tag, text in state if tag == "str"]))
        self.rfile = BytesIO(data)
        super().do_POST()


class Rules(Debugger):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(test_mcp_debug, "Server1C", Server))
        self.errors = []

    def page(self, width=1500):
        page = self.browser.new_page(viewport={"width": width, "height": 900})
        self.addCleanup(page.close)
        self.addCleanup(lambda: self.assertEqual(self.errors, []))
        page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        page.set_default_timeout(20000)
        page.goto(self.url)
        page.wait_for_function("() => !!document.querySelector('#dbgStart').onclick")
        if len(self.ws.state["projects"]) == 1:
            page.wait_for_function("() => typeof active === 'object' && active?.ready")
        page.evaluate("panelDock.show('dbgPoints')")
        return page

    def stored(self):
        return stop_rules.load(self.ws)

    def configure(self, session=None, **settings):
        return self.post("/api/debug", op="configure", session=session, settings=settings)

    def connect(self, page):
        """The page starts debugging: 1C gets the settings that the page sends with a launch."""
        options = page.evaluate("window.options = debugTools.quickOptions(null).debugSettings")
        self.debug()
        with self.session1c.lock:
            self.session1c.configure(options)
        page.evaluate("debugTools.started(options)")
        page.wait_for_function("debugTools.connected()")
        page.evaluate("panelDock.show('dbgPoints')")

    def listed(self, page):
        return [tuple(row) for row in page.evaluate("""() => [...document.querySelectorAll('#dbgPoints [data-rule]')]
            .map(tr => [tr.querySelector('button').innerText.trim(), tr.querySelector('input').checked])""")]

    def seen(self, page, *rows, on):
        expect(page.locator("#dbgErrorRules")).to_have_attribute("aria-pressed", "true" if on else "false")
        self.wait(lambda: self.listed(page),
                  [(ALL, rows[0]), *(("Сообщение содержит: " + text, enabled) for text, enabled in rows[1:])])

    def settled(self, page, errors, *filters):
        """The server has accepted the rules, and the page will send them with a launch."""
        self.wait(lambda: page.evaluate("""() => {
            const { errors, filters } = debugTools.quickOptions(null).debugSettings;
            return { errors, filters };
        }"""), dict(errors=errors, filters=[rule(*row) for row in filters]))

    def dialog(self, page, title="Остановка по ошибке"):
        expect(page.locator("#wsTitle")).to_have_text(title)
        expect(page.locator("#wsDialog")).to_be_visible()

    def add(self, page, text):
        page.click("#dbgRuleAdd")
        page.keyboard.insert_text(text)
        page.keyboard.press("Enter")

    def apply(self, page):
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()


class Session(Rules):
    def test_what_1c_receives(self):
        self.debug()
        uid, points = self.session1c.http.uid, len(self.fake.points)
        for settings, expected in (
            (dict(errors=True, filters=[rule(FIRST)]), ("true", "false", [])),
            (dict(errors=False, filters=[rule(FIRST), rule("нет", False), rule(SECOND)]), ("true", "true", [FIRST, SECOND])),
            (dict(errors=False, filters=[rule(FIRST, False)]), ("false", "false", [])),
        ):
            self.assertFalse(self.configure(uid, **settings)["error"])
            self.assertEqual(self.fake.rules[-1], expected)
            self.assertEqual(self.stored(), settings)
            self.assertEqual({key: self.session1c.settings[key] for key in settings}, settings)
        # The points and the kinds of targets stay as they are.
        self.assertEqual(len(self.fake.points), points)
        self.assertEqual(self.session1c.types, ["Server"])

    def test_refused_rules(self):
        self.debug()
        uid, good = self.session1c.http.uid, dict(errors=False, filters=[rule(FIRST)])
        self.configure(uid, **good)
        self.fake.refused = {"setBreakOnRTE"}
        self.assertIn("Сервер занят", self.configure(uid, **OFF)["error"])
        self.assertIn("изменился", self.configure(**OFF)["error"])
        self.fake.refused = set()
        for filters in ([rule(" ")], [rule("а"), rule("а")], [rule("а\nб")], [rule("\0")], ["а"], [dict(text="а")],
                        [rule(str(i)) for i in range(201)]):
            self.assertIn("error", self.configure(uid, errors=False, filters=filters))
        self.assertIn("error", self.configure(uid, errors="да", filters=[]))
        self.assertEqual(self.stored(), good)
        self.assertEqual({key: self.session1c.settings[key] for key in good}, good)

    def test_locks(self):
        """The file is read and written under the writer, but 1C is asked without it."""
        self.debug()
        uid, lock, seen = self.session1c.http.uid, self.session1c.lock, []
        command = self.session1c.command

        def free():
            # A launch waits for the session while it holds the writer.
            taken = lock.acquire(timeout=5)
            if taken:
                lock.release()
            return taken

        def watched(name, function):
            def call(*args):
                with ThreadPoolExecutor(1) as other:
                    seen.append((name, self.ws.writer.locked(), other.submit(free).result()))
                return function(*args)
            return call

        read, write, ask = ("read", True, True), ("write", True, True), ("ask", False, True)
        with (patch("stop_rules.checked", watched("read", stop_rules.checked)),
              patch("stop_rules.write_json", watched("write", stop_rules.write_json)),
              patch.object(self.session1c, "command", watched("ask", command))):
            self.configure(uid, errors=True, filters=[])
            self.assertEqual(seen, [read, write, ask])
            seen.clear()
            self.fake.refused = {"setBreakOnRTE"}
            self.assertIn("error", self.configure(uid, **OFF))
            self.assertEqual(seen, [read, write, ask, write])
            seen.clear()
            self.session1c.close()
            self.configure(**OFF)
            self.assertEqual(seen, [read, write])

    def test_two_changes_at_a_time(self):
        self.debug()
        uid, command, others = self.session1c.http.uid, self.session1c.command, []
        first, second = dict(errors=False, filters=[rule(FIRST)]), dict(errors=False, filters=[rule(SECOND)])

        def slow(body):
            if not others:
                others.append(Thread(target=self.configure, args=(uid,), kwargs=second))
                others[0].start()
                # The second change must not get to 1C before the first one.
                others[0].join(1)
            return command(body)

        with patch.object(self.session1c, "command", slow):
            self.configure(uid, **first)
            others[0].join()
        self.assertEqual(self.stored(), second)
        self.assertEqual({key: self.session1c.settings[key] for key in second}, second)

    def test_file(self):
        self.assertEqual(self.stored(), OFF)
        rules = dict(errors=True, filters=[rule(FIRST, False)])
        self.assertEqual(self.configure(**rules), {})
        self.assertEqual(self.stored(), rules)
        file = self.ws.file.with_name("stop-on-error.json")
        # An older IDE refuses unknown fields in its own settings, so the rules are not there.
        self.assertFalse(self.ws.file.with_name("ide-settings.json").exists())
        for damaged in ("{", "[]", '{"errors": 1}', json.dumps(dict(rules, filters=[1]))):
            file.write_text(damaged, encoding="utf-8")
            self.assertEqual(self.stored(), OFF)


class Panel(Rules):
    def test_rules_in_the_list(self):
        self.configure(errors=False, filters=[rule(FIRST), rule(SECOND, False)])
        page = self.page()
        open_module(page, COMMON)
        page.evaluate("jumpLine(3)")
        page.keyboard.press("F9")
        self.seen(page, False, (FIRST, True), (SECOND, False), on=True)
        condition = page.locator("#dbgPoints [data-condition]")
        condition.fill("А = 1")
        page.keyboard.press("Enter")
        row = page.locator("#dbgPoints [data-rule]")
        # The keyboard keeps its place in the list.
        row.nth(1).locator("input").focus()
        page.keyboard.press("Space")
        self.seen(page, False, (FIRST, False), (SECOND, False), on=False)
        self.assertTrue(row.nth(1).locator("input").evaluate("e => e === document.activeElement"))
        row.nth(0).locator("input").focus()
        page.keyboard.press("Space")
        self.seen(page, True, (FIRST, False), (SECOND, False), on=True)
        menu = page.locator("#wsMenu")
        row.nth(0).click(button="right")
        self.assertEqual(menu.get_by_role("menuitem").all_inner_texts(), ["Выключить", "Настроить…"])
        menu.get_by_role("menuitem", name="Выключить").click()
        self.seen(page, False, (FIRST, False), (SECOND, False), on=False)
        row.nth(2).click(button="right")
        self.assertEqual(menu.get_by_role("menuitem").all_inner_texts(), ["Включить", "Изменить…", "Удалить"])
        menu.get_by_role("menuitem", name="Включить").click()
        self.seen(page, False, (FIRST, False), (SECOND, True), on=True)
        row.nth(1).click(button="right")
        menu.get_by_role("menuitem", name="Удалить").click()
        self.seen(page, False, (SECOND, True), on=True)
        row.nth(1).click(button="right")
        menu.get_by_role("menuitem", name="Изменить…").click()
        self.dialog(page)
        expect(page.locator("#dbgRuleText")).to_be_focused()
        expect(page.locator("#dbgRuleText")).to_have_value(SECOND)
        page.fill("#dbgRuleText", "  Другое  ")
        # The unfinished input belongs to the draft.
        self.apply(page)
        self.seen(page, False, ("Другое", True), on=True)
        for action in (lambda: row.nth(1).locator("button").dblclick(), lambda: row.nth(1).locator("button").press("Enter")):
            action()
            self.dialog(page)
            expect(page.locator("#dbgRuleList [aria-pressed=true]")).to_have_text("Другое")
            page.click("#wsCancel")
        self.assertEqual(self.stored(), dict(errors=False, filters=[rule("Другое")]))
        self.assertEqual([(p["line"], p["condition"], p["enabled"]) for p in self.post_get()], [(3, "А = 1", True)])

    def test_quick_changes_are_not_lost(self):
        self.configure(errors=False, filters=[rule(FIRST, False), rule(SECOND, False)])
        page = self.page()
        self.seen(page, False, (FIRST, False), (SECOND, False), on=False)
        page.evaluate("""() => {
            for (const box of [...document.querySelectorAll('#dbgPoints [data-rule] input')].slice(1)) box.click();
        }""")
        self.seen(page, False, (FIRST, True), (SECOND, True), on=True)

    def test_dialog_from_the_keyboard(self):
        page = self.page()
        error, items = page.locator("#wsError"), page.locator("#dbgRuleList button")
        page.locator("#dbgErrorRules").press("Enter")
        self.dialog(page)
        expect(page.locator("#dbgErrors")).to_be_focused()
        for name in ("Edit", "Remove"):
            expect(page.locator("#dbgRule" + name)).to_be_disabled()
        page.locator("#dbgRuleAdd").press("Enter")
        page.keyboard.press("Enter")
        expect(error).to_have_text("Введите фрагмент сообщения.")
        page.keyboard.insert_text("  " + FIRST + " ")
        page.keyboard.press("Enter")
        expect(error).to_be_empty()
        expect(items).to_have_text([FIRST])
        self.add(page, FIRST)
        expect(error).to_have_text("Такой фрагмент уже есть в списке.")
        # Escape leaves the input first and only then the dialog.
        page.keyboard.press("Escape")
        expect(page.locator("#dbgRuleEntry")).to_be_hidden()
        self.dialog(page)
        self.add(page, SECOND)
        long = "Очень длинный фрагмент " * 30
        self.add(page, long)
        expect(items).to_have_count(3)
        expect(page.locator("#dbgRuleFull")).to_have_text(long.strip())
        page.keyboard.press("ArrowUp")
        expect(items.nth(1)).to_be_focused()
        expect(page.locator("#dbgRuleFull")).to_be_hidden()
        page.keyboard.press("F2")
        expect(page.locator("#dbgRuleText")).to_have_value(SECOND)
        page.fill("#dbgRuleText", "Поле")
        page.keyboard.press("Enter")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Delete")
        expect(items).to_have_text([FIRST, "Поле"])
        page.locator("#dbgRuleList input").nth(0).uncheck()
        # The search neither applies the draft nor changes it. A hidden rule cannot be removed.
        page.fill("#dbgRuleSearch", "ДЕЛЕНИЕ")
        expect(items).to_have_text([FIRST])
        expect(page.locator("#dbgRuleRemove")).to_be_disabled()
        page.keyboard.press("Enter")
        self.dialog(page)
        page.fill("#dbgRuleSearch", "нет такого")
        expect(page.locator("#dbgRuleList")).to_have_text("Ничего не найдено")
        page.fill("#dbgRuleSearch", "")
        self.assertEqual(self.stored(), OFF)
        self.apply(page)
        self.seen(page, False, (FIRST, False), ("Поле", True), on=True)
        for leave in (lambda: page.click("#wsCancel"), lambda: page.keyboard.press("Escape")):
            page.click("#dbgErrorRules")
            page.check("#dbgErrors")
            items.nth(0).click()
            page.click("#dbgRuleRemove")
            leave()
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.seen(page, False, (FIRST, False), ("Поле", True), on=True)
        self.assertEqual(self.stored(), dict(errors=False, filters=[rule(FIRST, False), rule("Поле")]))

    def test_one_state_before_during_and_after_a_session(self):
        page = self.page()
        page.evaluate("document.querySelector('#dbgShowErrors').click()")
        self.dialog(page)
        self.add(page, FIRST)
        self.apply(page)
        self.connect(page)
        self.assertEqual(self.fake.rules[-1], ("true", "true", [FIRST]))
        # In a session the change works at once.
        page.locator("#dbgPoints [data-rule] input").nth(0).check()
        self.settled(page, True, (FIRST, True))
        self.assertEqual(self.fake.rules[-1], ("true", "false", []))
        page.evaluate("document.querySelector('#dbgSettings').click()")
        self.dialog(page, "Настройки отладки")
        expect(page.locator("#dbgErrors")).to_be_checked()
        expect(page.locator("#dbgRuleList button")).to_have_text([FIRST])
        page.uncheck("#dbgErrors")
        self.add(page, SECOND)
        page.fill("#dbgUsers", "Иванов; Петров")
        self.apply(page)
        self.assertEqual(self.fake.rules[-1], ("true", "true", [FIRST, SECOND]))
        self.assertEqual(self.session1c.users, {"иванов", "петров"})
        self.seen(page, False, (FIRST, True), (SECOND, True), on=True)
        page.reload()
        page.wait_for_function("() => typeof active === 'object' && active?.ready && debugTools.connected()")
        self.seen(page, False, (FIRST, True), (SECOND, True), on=True)
        page.evaluate("document.querySelector('#dbgDisconnect').click()")
        page.wait_for_function("!debugTools.connected()")
        page.evaluate("panelDock.show('dbgPoints')")
        page.locator("#dbgPoints [data-rule] input").nth(1).uncheck()
        self.settled(page, False, (FIRST, False), (SECOND, True))
        self.connect(page)
        self.assertEqual(self.fake.rules[-1], ("true", "true", [SECOND]))

    def test_launch_with_parameters(self):
        self.configure(errors=False, filters=[rule(FIRST, False)])
        page = self.page()
        self.seen(page, False, (FIRST, False), on=False)
        page.evaluate("""() => debugTools.launchDialog({ base: { name: "Проба", kind: "file" } }, {
            details: () => "", field: () => "", note: text => "<p>" + text + "</p>", modal: projects.modal,
            run: async (app, command, params) => { window.launched = params.debugSettings; throw Error("Проба запуска"); },
        })""")
        page.evaluate("""() => document.querySelector("#wsFields").insertAdjacentHTML("beforeend",
            '<input id="wsDebugUrl"><input id="wsDebugAlias">')""")
        self.dialog(page, "Запуск с параметрами")
        page.click("#dbgAdvanced summary")
        page.check("#dbgRuleList input")
        self.add(page, SECOND)
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_have_text("Проба запуска")
        launched = page.evaluate("launched")
        expected = dict(errors=False, filters=[rule(FIRST), rule(SECOND)])
        self.assertEqual({key: launched[key] for key in expected}, expected)
        self.assertEqual(self.stored(), expected)
        page.click("#wsCancel")
        self.seen(page, False, (FIRST, True), (SECOND, True), on=True)

    def test_refusal_keeps_the_window_and_the_old_state(self):
        self.configure(errors=False, filters=[rule(FIRST)])
        page = self.page()
        self.connect(page)
        self.fake.refused = {"setBreakOnRTE"}
        page.locator("#dbgPoints [data-rule] input").nth(0).click()
        expect(page.locator("#status")).to_contain_text("Сервер занят")
        self.seen(page, False, (FIRST, True), on=True)
        page.click("#dbgErrorRules")
        self.add(page, SECOND)
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("Сервер занят")
        self.dialog(page)
        self.seen(page, False, (FIRST, True), on=True)
        self.assertEqual(self.stored()["filters"], [rule(FIRST)])
        self.fake.refused = set()
        self.apply(page)
        self.seen(page, False, (FIRST, True), (SECOND, True), on=True)
        self.assertEqual(self.fake.rules[-1], ("true", "true", [FIRST, SECOND]))

    def test_stop_on_an_error(self):
        page = self.page()
        self.connect(page)
        failure = (f"<result><cmdID>rteProcessing</cmdID><targetID>{TARGET}</targetID><exception>"
                   f"<descr>{FIRST}</descr></exception></result>")
        # 1C sends the error and the stack in one reply.
        stack = ("<result><cmdID>callStackFormed</cmdID><targetID>" + TARGET + "</targetID><callStack>{}<lineNo>{}</lineNo>"
                 f"<presentation>{encoded('Чужой')}</presentation></callStack></result>")
        self.fake.events.put(failure + stack.format(module_id(self.root, COMMON), 3))
        page.wait_for_function("path => active?.path === path && editor.getPosition()?.lineNumber === 3", arg=COMMON)
        expect(page.locator("#dbgStatus")).to_have_text("Строка 3 · " + FIRST)
        page.evaluate("document.querySelector('#dbgContinue').click()")
        self.wait(lambda: self.fake.steps, ["Continue"])
        # Without the source the message stays.
        self.fake.events.put(failure + stack.format("", 9))
        expect(page.locator("#dbgStatus")).to_have_text("Строка 9 · " + FIRST)
        expect(page.locator("#dbgStack")).to_contain_text("Чужой")

    def test_both_themes(self):
        self.configure(errors=False, filters=[rule(FIRST, False)])
        page = self.page()
        button, box = page.locator("#dbgErrorRules"), page.locator("#dbgPoints [data-rule] input").nth(1)
        look = "e => { const s = getComputedStyle(e); return [s.backgroundColor, s.boxShadow, s.color].join(); }"
        for dark in (False, True):
            with self.subTest(dark=dark):
                page.evaluate("dark => document.body.classList.toggle('dark', dark)", dark)
                box.uncheck()
                self.seen(page, False, (FIRST, False), on=False)
                off = button.evaluate(look)
                box.check()
                self.seen(page, False, (FIRST, True), on=True)
                self.assertNotEqual(button.evaluate(look), off)
                self.assertGreaterEqual(page.evaluate(BUTTON)[0], 4.5)


class Places(Rules):
    def point(self, page, path, line):
        open_module(page, path)
        page.evaluate("line => jumpLine(line)", line)
        page.keyboard.press("F9")

    def labels(self, page):
        return sorted(page.evaluate("""() => [...document.querySelectorAll('#dbgPoints [data-point] .dbgPlace > .dbgLink')]
            .map(e => e.textContent)"""))

    def test_labels(self):
        with (self.root / COMMON).open("a", encoding="utf-8") as file:
            file.write("\nСообщить(1);\n")
        page = self.page()
        self.point(page, f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl", 4)
        self.point(page, f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl", 2)
        self.point(page, MANAGER, 6)
        for line in (3, 7, 10):
            self.point(page, COMMON, line)
        common, form = "Общие модули → ОбщегоНазначения", f"Документы → {DOCUMENT} → {FORM} → Модуль формы"
        expected = sorted([
            f"Документы → {DOCUMENT} → Модуль объекта [строка 4] · ПередЗаписью()",
            form + " [строка 2] · ПриОткрытии()",
            "Справочники → Валюты → Модуль менеджера [строка 6] · ЭтоЦифра()",
            common + " [строка 3] · СообщитьПользователю()",
            common + " [строка 7] · ТекущаяДатаПользователя()",
            common + " [строка 10] · Код модуля",
        ])
        self.wait(lambda: self.labels(page), expected)
        page.locator("#dbgPoints [data-go]").filter(has_text="ЭтоЦифра").click()
        page.wait_for_function("path => active?.path === path && editor.getPosition().lineNumber === 6", arg=MANAGER)
        # New lines above the point and another name of its method.
        open_module(page, COMMON)
        page.evaluate("""() => active.model.applyEdits([
            { range: new monaco.Range(1, 1, 1, 1), text: "\\n\\n" },
            { range: new monaco.Range(2, 11, 2, 31), text: "Показать" }])""")
        renamed = [label.replace("[строка 3] · СообщитьПользователю", "[строка 5] · Показать").replace(
            "[строка 7]", "[строка 9]").replace("[строка 10]", "[строка 12]") for label in expected]
        self.wait(lambda: self.labels(page), sorted(renamed))
        page.evaluate("active.model.applyEdits([{ range: new monaco.Range(4, 11, 4, 19), text: 'Вывести' }])")
        renamed = [label.replace("Показать", "Вывести") for label in renamed]
        self.wait(lambda: self.labels(page), sorted(renamed))
        page.click("#save")
        page.wait_for_function("!active.dirty && !active.saving")
        # The names come from the present text also after a new start.
        file = self.root / COMMON
        self.wait(lambda: len(self.post_get()), 6)
        page.reload()
        self.wait(lambda: self.labels(page), sorted(renamed))
        page.goto("about:blank")
        file.write_text(file.read_text("utf-8-sig").replace("Вывести", "Напечатать"), encoding="utf-8")
        page.goto(self.url)
        self.wait(lambda: self.labels(page), sorted(label.replace("Вывести", "Напечатать") for label in renamed))

    def test_the_condition_beside_two_panels(self):
        page = self.page(1480)
        # These two panels are open in a workspace that has an application.
        page.evaluate("['wsPanel', 'wsBasesPanel', 'dbgPoints'].forEach((id) => panelDock.show(id))")
        self.point(page, COMMON, 3)
        condition = page.locator("#dbgPoints [data-condition]")
        self.assertGreater(condition.evaluate("e => e.getBoundingClientRect().width / parseFloat(getComputedStyle(e).fontSize)"), 13)

    def test_two_projects_and_a_narrow_panel(self):
        extension = self.folder / "extension"
        write(extension, "Configuration.xml", descriptor("Configuration", "Дополнение", "<CommonModule>Доп</CommonModule>"))
        write(extension, "CommonModules/Доп.xml", descriptor("CommonModule", "Доп"))
        write(extension, "CommonModules/Доп/Ext/Module.bsl", "Процедура Тест()\n    А = 1;\nКонецПроцедуры\n")
        state = self.ws.change(dict(op="project", revision=self.ws.state["revision"], kind="extension",
                                    owner="main", path=str(extension)))
        key = next(p["id"] for p in state["projects"] if p["id"] != "main")
        name = next(p["label"] for p in state["projects"] if p["id"] == key)
        page = self.page()
        path = f"@{key}/CommonModules/Доп/Ext/Module.bsl"
        page.evaluate("path => window.openReference(path)", path)
        self.point(page, path, 2)
        self.wait(lambda: self.labels(page), ["Общие модули → Доп [строка 2] · Тест()"])
        link = page.locator("#dbgPoints [data-go]")
        expect(link).to_have_attribute("title", name + " · Общие модули → Доп [строка 2] · Тест()")
        # The path gives way, the line and the method stay.
        page.evaluate("document.querySelector('#dbgPoints').style.maxWidth = '420px'")
        cut = lambda name: page.locator("#dbgPoints ." + name).last.evaluate("e => e.scrollWidth > e.clientWidth")
        self.wait(lambda: (cut("dbgPlace .dbgModule"), cut("dbgPlace .dbgWhere")), (True, False))


if __name__ == "__main__":
    unittest.main()
