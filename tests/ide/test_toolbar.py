"""The bar of buttons: a set for each perspective, moving with the mouse, the list of buttons and the narrow window."""

import json
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

from test_module_panel import Browser, COMMON, MANAGER, descriptor, expect, open_module, wait_for_ide, write

LINE = "|"
# The keys of the editor itself differ on macOS.
UNDO, REDO, HELP = ("⌘Z", "⇧⌘Z", "⌘F1") if sys.platform == "darwin" else ("Ctrl+Z", "Ctrl+Y", "Ctrl+F1")
MOD = "⌘" if sys.platform == "darwin" else "Ctrl+"
PROBLEMS = "⇧⌘M" if sys.platform == "darwin" else "Ctrl+Shift+M"
STEPS = ("F10 / ⌃⌘6", "F11 / ⌃⌘7", "Shift+F11 / ⌃⌘8") if sys.platform == "darwin" else ("F10", "F11", "Shift+F11")
SETS = {
    "development": [f"Сохранить ({MOD}S)", f"Отменить ({UNDO})", f"Повторить ({REDO})", LINE, "Обновить базу (F7)",
                    "Запустить отладку (F5)", "Запустить без отладки", LINE, f"Поиск по метаданным ({MOD}P)",
                    "Показать в дереве (Ctrl+T)", f"Проблемы ({PROBLEMS})", f"Синтакс-помощник ({HELP})"],
    "debug": ["Продолжить (F5)", f"Шаг через ({STEPS[0]})", f"Шаг в ({STEPS[1]})", f"Шаг из ({STEPS[2]})",
              "Идти до курсора", "Завершить", LINE,
              "Точка останова (F9)", "Остановка по ошибке", "Добавить в табло (Shift+F9)", "Замер", LINE,
              f"Сохранить ({MOD}S)", "Обновить базу (F7)"],
    "git": ["Обновить состояние", "Получить изменения", "Получить и обновить", "Отправить", LINE, "Закоммитить",
            "Новая ветка", "Сравнить", "Спрятать изменения", LINE, f"Сохранить ({MOD}S)"],
}
DEVELOPMENT = ["save", "undoDraft", "redoDraft", LINE, "update", "wsDebug", "launch", LINE, "searchTree", "locate",
               "toggleProblems", "syntaxButton"]
SNAPSHOT = dict(summary=dict(repoRoot="/repo", branchName="main", ahead=0, behind=0, trackingBranchName=""),
                branches=[dict(name="main", isCurrent=True)], refs=[], commits=[], remotes=[], stashes=[],
                unstagedChanges=[], stagedChanges=[dict(workspaceRelativePath="Configuration.xml")])
SHOWN = """names => [...document.querySelectorAll("#toolbar [data-at]:not([hidden])")]
    .map(node => names ? node.getAttribute("aria-label") || "|" : node.dataset.tool || "|")"""
PLACES = """() => [...document.querySelectorAll("header > *, #toolbar > *")].map(node => {
    const {left, width} = node.getBoundingClientRect(); return [left, width]; })"""
CONNECTED = dict(session="s", application="Проверка", address="", recording=False, canTerminate=False,
                 targets=[dict(id="t", kind="Server", connected=True)], stops={})
# The place of the bar itself depends on what stands before it.
OFFSETS = """() => [...document.querySelectorAll("#toolbar [data-at]")].map(node =>
    node.getBoundingClientRect().left - node.parentElement.getBoundingClientRect().left)"""


class Toolbar(Browser):
    def shown(self, page, names=False):
        return page.evaluate(SHOWN, names)

    def tool(self, page, name):
        return page.locator(f'#toolbar [data-tool="{name}"]')

    def row(self, page, name):
        return page.locator(f'#toolList [data-tool="{name}"]')

    def perspective(self, page, name):
        page.click(f"#perspective button[value={name}]")
        expect(page.locator(f"#perspective button[value={name}]")).to_have_attribute("aria-pressed", "true")

    def grab(self, page, source, x, y):
        box = source.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(x, y, steps=6)

    def drop(self, page):
        with page.expect_response("**/api/toolbar") as saved:
            page.mouse.up()
        self.assertEqual(saved.value.status, 200)

    def before(self, page, name):
        box = self.tool(page, name).bounding_box()
        return box["x"] + 3, box["y"] + 10

    def file(self, name="toolbar.json"):
        file, = (self.root / ".BetterTools").glob("*/" + name)
        return file

    def pale(self, page, name, reason):
        button = self.tool(page, name)
        expect(button).to_have_attribute("title", re.compile("\n" + re.escape(reason) + "$"))
        expect(button).to_be_disabled()

    def open_list(self, page, name):
        """The right button of the mouse, also on an unavailable command."""
        box = self.tool(page, name).bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right")
        expect(page.locator("#toolList")).to_be_visible()

    def test_every_perspective_has_its_buttons(self):
        with self.session() as page:
            open_module(page, COMMON)
            sprite = page.request.get(page.url + "vendor/lucide-static/sprite.svg").text()
            for name, labels in SETS.items():
                with self.subTest(name):
                    self.perspective(page, name)
                    self.assertEqual(self.shown(page, True), labels)
                    for glyph in page.locator("#toolbar use").evaluate_all("all => all.map(u => u.href.baseVal.split('#')[1])"):
                        self.assertIn(f'id="{glyph}"', sprite)
            self.assertFalse(list((self.root / ".BetterTools").glob("*/toolbar.json")))

    def test_mac_debug_steps(self):
        actions = []

        def debug(route):
            op = route.request.post_data_json["op"]
            if op == "evaluate":
                return route.fulfill(json={"values": []})
            if op.startswith("Step"):
                actions.append(op)
            route.fulfill(json=dict(CONNECTED, stops={"t": dict(id="1", frames=[dict(name="Тест", line=2)])}))

        with self.session() as page:
            page.route("**/api/debug", debug)
            page.add_init_script("""Object.defineProperty(navigator, "platform", {value: "MacIntel"});
                window.oneCDebugMenu = {onCommand() {}, update() {}, look(v) { if (v.keys) window.nativeKeys = v.keys; }};""")
            page.reload()
            open_module(page, COMMON)
            expect(page.locator("#dbgStep")).to_be_enabled()
            page.evaluate("editor.focus()")
            for digit, (command, key, op) in enumerate((
                ("dbgStep", "F10", "Step"), ("dbgIn", "F11", "StepIn"), ("dbgOut", "Shift+F11", "StepOut")
            ), 6):
                hint = f"{key} / ⌃⌘{digit}"
                self.assertEqual(page.evaluate("id => nativeKeys[id]", command), f"Ctrl+Meta+{digit}")
                expect(page.locator(f"#{command} kbd")).to_have_text(hint)
                expect(self.tool(page, command).locator("kbd")).to_have_text(hint)
                for combination in (f"Control+Meta+{digit}", key):
                    with page.expect_response(lambda r: r.url.endswith("/api/debug") and r.request.post_data_json["op"] == op):
                        page.keyboard.press(combination)
            self.assertEqual(actions, ["Step", "Step", "StepIn", "StepIn", "StepOut", "StepOut"])
            page.click("#ideSettings")
            step = page.locator('[data-binding="dbgIn"]')
            expect(step).to_have_text("F11 / ⌃⌘7")
            page.click('[data-binding="sidebar"]')
            page.keyboard.press("Control+Meta+7")
            expect(step).to_have_text("F11")
            page.click('[data-binding="dbgOut"]')
            page.keyboard.press("Backspace")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(page.evaluate("nativeKeys.dbgIn"), "F11")
            self.assertNotIn("dbgOut", page.evaluate("nativeKeys"))
            page.keyboard.press("Control+Meta+7")
            expect(page.locator("#navigator")).to_be_hidden()
            page.keyboard.press("Control+Meta+8")
            self.assertEqual(len(actions), 6)

    def test_mac_tab_shortcuts(self):
        with self.session() as page:
            page.add_init_script("Object.defineProperty(navigator, 'platform', {value:'MacIntel'})")
            for desktop in (False, True):
                if desktop:
                    page.add_init_script("window.oneCDebugMenu = {onCommand() {}, update() {}, look() {}}")
                page.reload()
                open_module(page, COMMON)
                mod = "⌘" if desktop else "Ctrl+"
                expect(self.tool(page, "locate").locator("kbd")).to_have_text(mod + "T")
                page.click("#tabActions")
                expect(page.locator('#tabMenu [data-command="close"] kbd')).to_have_text(mod + "W")
                expect(page.locator('#tabMenu [data-command="restore"] kbd')).to_have_text("⇧⌘T" if desktop else "Ctrl+Shift+T")
                page.keyboard.press("Escape")
                key = "Meta" if desktop else "Control"
                page.keyboard.press(key + "+w")
                expect(page.locator("#tabs .tab")).to_have_count(0)
                page.keyboard.press(key + "+Shift+t")
                expect(page.locator("#tabs .tab.active")).to_be_visible()

    def test_search_and_sidebar_keys(self):
        with self.session() as page:
            open_module(page, COMMON)
            shortcut = page.locator("#filter + kbd")
            search = "⌘P" if sys.platform == "darwin" else "Ctrl P"
            expect(shortcut).to_have_text(search)
            expect(page.locator("#preSearch + kbd")).to_have_text("⌘F" if sys.platform == "darwin" else "Ctrl F")
            expect(page.locator("#find")).to_have_attribute("title", f"Найти ({MOD}F)")
            expect(page.locator("#sidebar")).to_have_attribute("title", f"Панель метаданных ({MOD}B)")
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+b")
            expect(page.locator("#navigator")).to_be_hidden()
            page.keyboard.press("ControlOrMeta+p")
            expect(page.locator("#filter")).to_be_focused()
            expect(shortcut).to_have_text("Ctrl Space")
            page.evaluate("editor.focus()")
            expect(shortcut).to_have_text(search)
            page.click("#ideSettings")
            expect(page.locator('[data-binding="toggleProblems"]')).to_have_text(PROBLEMS)
            expect(page.locator('[data-binding="searchTree"]')).to_have_text(MOD + "P")
            page.click('[data-binding="searchTree"]')
            page.keyboard.press("Control+KeyJ")
            page.click("#wsApply")
            expect(self.tool(page, "searchTree").locator("kbd")).to_have_text("Ctrl+J")
            expect(shortcut).to_have_text("Ctrl+J")
            page.evaluate("editor.focus()")
            page.keyboard.press("ControlOrMeta+p")
            expect(page.locator("#filter")).not_to_be_focused()
            page.keyboard.press("Control+KeyJ")
            expect(page.locator("#filter")).to_be_focused()

    def test_combinations_follow_the_settings(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#ideSettings")
            for command, key in (("searchNext", "Backspace"), ("save", "F8"), ("update", "Backspace"), ("launch", "Control+F9")):
                page.click(f'[data-binding="{command}"]')
                page.keyboard.press(key)
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            for name, key in (("save", "F8"), ("update", ""), ("launch", "Ctrl+F9"), ("undoDraft", UNDO)):
                expect(self.tool(page, name).locator("kbd")).to_have_text(key)
            expect(self.tool(page, "save")).to_have_attribute("aria-label", "Сохранить (F8)")
            expect(self.tool(page, "update")).to_have_attribute("aria-label", "Обновить базу")
            # An empty key keeps the icon on the line of the others.
            tops = page.locator("#toolbar [data-tool] svg").evaluate_all("all => all.map(s => s.getBoundingClientRect().top)")
            self.assertEqual(len(set(tops)), 1, tops)

    def test_buttons_run_the_commands_of_the_editor(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.pale(page, "save", "Нет несохранённых изменений")
            self.pale(page, "undoDraft", "Нечего отменять")
            page.locator("#editor .view-lines").click()
            page.keyboard.type("// правка")
            self.tool(page, "undoDraft").click()
            page.wait_for_function("!editor.getValue().includes('// правка')")
            self.tool(page, "redoDraft").click()
            page.wait_for_function("editor.getValue().includes('// правка')")
            self.tool(page, "save").click()
            expect(page.locator("#tabs .tab.active.dirty")).to_have_count(0)
            self.assertIn("// правка", (self.root / COMMON).read_text("utf-8-sig"))
            problems = self.tool(page, "toggleProblems")
            problems.click()
            expect(page.locator("#problems")).to_be_visible()
            expect(problems).to_have_attribute("aria-pressed", "true")
            self.tool(page, "searchTree").click()
            expect(page.locator("#filter")).to_be_focused()
            self.tool(page, "locate").click()
            self.perspective(page, "debug")
            self.tool(page, "point").click()
            expect(page.locator("#dbgPoints [data-remove]")).to_have_count(1)
            # Nothing is open: these commands have nothing to work with.
            page.evaluate("() => { tabBar.discard(active); }")
            page.wait_for_function("!active")
            self.pale(page, "point", "Откройте модуль")
            self.perspective(page, "development")
            self.pale(page, "locate", "Откройте объект или модуль")
            # The command without a button on the bar keeps its key.
            open_module(page, COMMON)
            expect(page.locator("#panelToggle")).to_be_hidden()
            opened = page.locator("#inspector").is_visible()
            page.keyboard.press("F4")
            expect(page.locator("#inspector")).to_be_visible(visible=not opened)

    def test_stops_of_the_debugger_do_not_move_the_bar(self):
        state, sent = dict(CONNECTED), []

        def debug(route):
            op = route.request.post_data_json["op"]
            if op == "evaluate":
                return route.fulfill(json={"values": []})
            if op != "state":
                sent.append(op)
            if op == "Step":
                state["stops"] = {}
            route.fulfill(json=state)

        with self.session() as page:
            page.route("**/api/debug", debug)
            page.reload()
            wait_for_ide(page)
            step = self.tool(page, "dbgStep")
            self.pale(page, "dbgStep", "Доступно, когда отладчик остановился")
            self.pale(page, "dbgTerminate", "Клиент запущен не из IDE")
            places = page.evaluate(PLACES)
            state["stops"] = {"t": dict(id="1", frames=[dict(name="Тест", line=2)])}
            expect(step).to_be_enabled()
            self.assertEqual(page.evaluate(PLACES), places)
            step.focus()
            page.keyboard.press("Enter")
            expect(step).to_be_disabled()
            self.assertEqual(page.evaluate(PLACES), places)
            self.assertEqual(sent.count("Step"), 1)
            # The next step can be made with the same key.
            expect(step).to_be_focused()
            page.keyboard.press("Enter")
            state["recording"] = True
            expect(self.tool(page, "dbgMeasure")).to_have_attribute("aria-pressed", "true")
            self.assertEqual(sent.count("Step"), 1)
            self.assertEqual(page.evaluate(PLACES), places)

    def test_next_step_with_the_same_key(self):
        state, sent = dict(CONNECTED), []

        def debug(route):
            op = route.request.post_data_json["op"]
            if op == "evaluate":
                return route.fulfill(json={"values": []})
            if op == "Step":
                sent.append(op)
                state["stops"] = {}
            route.fulfill(json=state)

        def stop(line):
            state["stops"] = {"t": dict(id=str(line), frames=[dict(name="Тест", line=line, path=COMMON)])}
            page.wait_for_function("line => editor.getPosition()?.lineNumber === line", arg=line)

        with self.session() as page:
            open_module(page, COMMON)
            text = page.evaluate("editor.getValue()")
            page.route("**/api/debug", debug)
            page.reload()
            open_module(page, COMMON)
            step = self.tool(page, "dbgStep")
            # A stop that does not follow the bar gives the focus to the module.
            stop(3)
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))
            step.click()
            expect(step).to_be_disabled()
            stop(6)
            expect(step).to_be_focused()
            page.keyboard.press("Enter")
            expect(step).to_be_disabled()
            stop(7)
            expect(step).to_be_focused()
            self.assertEqual(sent, ["Step", "Step"])
            self.assertEqual(page.evaluate("editor.getValue()"), text)
            page.evaluate("jumpLine(1)")
            stop(2)
            self.assertTrue(page.evaluate("editor.hasTextFocus()"))

    def test_commands_of_a_module_wait_for_it(self):
        commands = ["point", "watch", "foldAll", "unfoldAll"]
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("commands => buttonBar.replace({development: commands})", commands)
            held = []
            page.route("**/api/document?*", lambda route: held.append(route))
            page.evaluate("path => { void resolveFileNode(path).then(node => show(node)); }", MANAGER)
            page.wait_for_function("path => active.path === path", arg=MANAGER)
            for name in commands:
                self.pale(page, name, "Модуль не загружен")
                page.evaluate("id => ideSettings.run(id)", name)
            self.assertTrue(held)
            for route in held:
                route.fulfill(status=400, json={"error": "Файл занят"})
            expect(page.locator("#notice")).to_have_text("Файл занят")
            for name in commands:
                self.pale(page, name, "Модуль не загружен")
            page.unroute("**/api/document?*")
            page.evaluate("path => openReference(path)", MANAGER)
            for name in commands:
                expect(self.tool(page, name)).to_be_enabled()

    def test_closing_waits_for_the_last_change(self):
        with self.session() as page:
            open_module(page, COMMON)
            held, holding = [], True
            page.route("**/api/toolbar", lambda route: held.append(route) if holding else route.continue_())
            self.open_list(page, "launch")
            for name in ("launch", "locate"):
                self.row(page, name).click()
            # The window of the IDE waits for this before it closes.
            page.evaluate("() => { void flushTabs().then(() => { window.flushed = true; }); }")
            page.wait_for_timeout(500)
            self.assertEqual((len(held), page.evaluate("window.flushed")), (1, None))
            holding = False
            held[0].continue_()
            page.wait_for_function("window.flushed")
            self.assertEqual(json.loads(self.file().read_text("utf8"))["toolbar"],
                             dict(development=[item for item in DEVELOPMENT if item not in ("launch", "locate")]))

    def test_another_set_cancels_the_drag(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.grab(page, self.tool(page, "save"), 400, 400)
            expect(page.locator("#toolGhost")).to_be_visible()
            # The debugger does it when a session starts.
            page.evaluate("panelDock.switchTo('debug')")
            expect(page.locator("#toolGhost")).to_be_hidden()
            page.mouse.up()
            self.assertEqual(self.shown(page, True), SETS["debug"])
            self.grab(page, self.tool(page, "dbgStep"), 400, 400)
            page.evaluate("buttonBar.replace({debug: ['save', 'update', 'watch']})")
            page.mouse.up()
            self.assertEqual(self.shown(page), ["save", "update", "watch"])
            self.perspective(page, "development")
            self.assertEqual(self.shown(page), DEVELOPMENT)

    def test_two_pages_change_different_perspectives(self):
        with self.session() as page:
            open_module(page, COMMON)
            other = self.browser.new_page(viewport={"width": 1500, "height": 900})
            self.addCleanup(other.close)
            other.goto(page.url)
            wait_for_ide(other)
            self.perspective(other, "git")
            for where, name in ((page, "launch"), (other, "gitPush")):
                self.open_list(where, name)
                with where.expect_response("**/api/toolbar"):
                    self.row(where, name).click()
            sets = dict(development=[item for item in DEVELOPMENT if item != "launch"],
                        git=["gitRefresh", "gitFetch", "gitPull", LINE, "gitCommit", "gitCreate", "gitCompare", "gitStash",
                             LINE, "save"])
            self.assertEqual(json.loads(self.file().read_text("utf8"))["toolbar"], sets)
            with page.expect_response("**/api/toolbar"):
                page.locator("#toolList").get_by_text("Сбросить панель", exact=True).click()
            del sets["development"]
            self.assertEqual(json.loads(self.file().read_text("utf8"))["toolbar"], sets)

    def test_mouse_moves_and_takes_off(self):
        with self.session() as page:
            open_module(page, COMMON)
            # The button of an unavailable command moves too, and a drag is not a click.
            expect(self.tool(page, "save")).to_be_disabled()
            self.grab(page, self.tool(page, "save"), *self.before(page, "launch"))
            expect(page.locator("#toolMark")).to_be_visible()
            self.drop(page)
            self.assertEqual(self.shown(page), ["undoDraft", "redoDraft", LINE, "update", "wsDebug", "save", "launch", LINE,
                                                "searchTree", "locate", "toggleProblems", "syntaxButton"])
            self.grab(page, self.tool(page, "toggleProblems"), 400, 400)
            expect(page.locator("#toolGhost")).to_have_text("Убрать с панели")
            page.keyboard.press("Escape")
            page.mouse.up()
            expect(page.locator("#toolGhost")).to_be_hidden()
            expect(self.tool(page, "toggleProblems")).to_be_visible()
            expect(page.locator("#problems")).to_be_hidden()
            for name in ("undoDraft", "redoDraft", "launch"):
                self.grab(page, self.tool(page, name), 400, 400)
                self.drop(page)
            # A line without buttons before it is not shown. The other perspectives keep their sets.
            left = ["update", "wsDebug", "save", LINE, "searchTree", "locate", "toggleProblems", "syntaxButton"]
            self.assertEqual(self.shown(page), left)
            line = page.locator("#toolbar .toolLine")
            self.grab(page, line, 400, 400)
            self.drop(page)
            expect(line).to_have_count(0)
            left.remove(LINE)
            self.perspective(page, "git")
            self.assertEqual(self.shown(page, True), SETS["git"])
            self.assertEqual(list(json.loads(self.file().read_text("utf8"))["toolbar"]), ["development"])
        with self.session() as page:
            self.assertEqual(self.shown(page), left)

    def test_list_adds_removes_and_resets(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.open_list(page, "update")
            menu = page.locator("#toolList")
            expect(menu).to_be_visible()
            page.evaluate("() => new Promise(done => setTimeout(done, 100))")
            expect(menu).to_be_visible()
            expect(menu.locator("[aria-checked=true]")).to_have_count(10)
            expect(self.row(page, "save").locator("span")).to_have_text("Сохранить")
            expect(self.row(page, "save").locator("kbd")).to_have_text(MOD + "S")
            self.row(page, "gitCommit").click()
            expect(self.row(page, "gitCommit")).to_have_attribute("aria-checked", "true")
            self.assertEqual(self.shown(page), [*DEVELOPMENT, "gitCommit"])
            self.row(page, "save").click()
            expect(self.row(page, "save")).to_have_attribute("aria-checked", "false")
            # The saved command stays available for its key.
            self.assertEqual(self.shown(page), [*DEVELOPMENT[1:], "gitCommit"])
            expect(page.locator("#toolStore #save")).to_have_count(1)
            # From the list to a place on the bar. The list stays open.
            self.grab(page, self.row(page, "dbgStep"), *self.before(page, "redoDraft"))
            expect(page.locator("#toolGhost")).to_be_visible()
            self.drop(page)
            self.assertEqual(self.shown(page)[:3], ["undoDraft", "dbgStep", "redoDraft"])
            expect(menu).to_be_visible()
            expect(self.row(page, "dbgStep")).to_have_attribute("aria-checked", "true")
            page.keyboard.press("Escape")
            self.perspective(page, "git")
            self.open_list(page, "gitPush")
            self.row(page, "gitPush").click()
            changed = self.shown(page)
            self.assertNotIn("gitPush", changed)
            page.keyboard.press("Escape")
            self.perspective(page, "development")
            self.open_list(page, "undoDraft")
            with page.expect_response("**/api/toolbar"):
                menu.get_by_text("Сбросить панель", exact=True).click()
            self.assertEqual(self.shown(page), DEVELOPMENT)
            expect(self.row(page, "gitCommit")).to_have_attribute("aria-checked", "false")
            self.perspective(page, "git")
            self.assertEqual(self.shown(page), changed)

    def test_keyboard(self):
        with self.session() as page:
            open_module(page, COMMON)
            focused = page.locator(":focus")
            page.focus("#dbgMenuButton")
            page.keyboard.press("Shift+Tab")
            # Save, undo and redo are switched off.
            expect(self.tool(page, "update")).to_be_focused()
            page.keyboard.press("ArrowRight")
            expect(self.tool(page, "wsDebug")).to_be_focused()
            self.assertNotEqual(focused.evaluate("node => getComputedStyle(node).outlineStyle"), "none")
            page.keyboard.press("End")
            expect(page.locator("#toolMore")).to_be_focused()
            page.keyboard.press("ArrowRight")
            expect(self.tool(page, "update")).to_be_focused()
            page.keyboard.press("Tab")
            expect(page.locator("#dbgMenuButton")).to_be_focused()
            self.assertEqual(page.locator("#toolbar [tabindex='0']").count(), 1)
            page.focus("#toolMore")
            page.keyboard.press("Enter")
            expect(focused).to_have_text("Кнопки панели…")
            page.keyboard.press("Enter")
            expect(focused).to_have_attribute("data-tool", "save")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Space")
            expect(self.tool(page, "undoDraft")).to_have_count(0)
            expect(focused).to_have_attribute("data-tool", "undoDraft")
            page.keyboard.press("End")
            expect(focused).to_have_text("Настройка…")
            page.keyboard.press("Enter")
            expect(page.locator('[data-section="keys"]')).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#toolList")).to_be_hidden()

    def test_narrow_window(self):
        with self.session() as page:
            open_module(page, COMMON)
            right = page.locator("#theme").bounding_box()
            for name in SETS:
                for density in ("compact", "medium", "large"):
                    with self.subTest(name, density=density):
                        page.set_viewport_size({"width": 1500, "height": 520})
                        page.evaluate("density => { document.body.dataset.density = density; }", density)
                        self.perspective(page, name)
                        expect(page.locator("#toolbar [data-at][hidden]")).to_have_count(0)
                        full = self.shown(page, True)
                        self.assertEqual(full, SETS[name])
                        page.set_viewport_size({"width": 850, "height": 520})
                        page.wait_for_function("""() => { const bar = document.querySelector("#toolbar");
                            return bar.scrollWidth <= bar.clientWidth; }""")
                        part = self.shown(page, True)
                        self.assertEqual(part, full[:len(part)])
                        self.assertGreaterEqual(len(part), 3)
                        if name == "development":
                            self.assertLess(len(part), len(full))
                        self.assertNotEqual(part[-1], LINE)
                        box = page.locator("#theme").bounding_box()
                        self.assertLessEqual(box["x"] + right["width"], 850)
                        page.click("#toolMore")
                        rows = page.locator("#toolOverflow [data-tool] span").all_text_contents()
                        self.assertEqual(rows, [label.split(" (")[0] for label in full[len(part):] if label != LINE])
                        area = page.locator("#toolOverflow").bounding_box()
                        self.assertLessEqual(area["y"] + area["height"], 520)
                        page.keyboard.press("Escape")
            self.perspective(page, "development")
            page.click("#toolMore")
            page.locator('#toolOverflow [data-tool="toggleProblems"]').click()
            expect(page.locator("#problems")).to_be_visible()
            expect(page.locator("#toolOverflow")).to_be_hidden()
            # The whole list is reachable as well.
            page.click("#toolMore")
            page.get_by_text("Кнопки панели…", exact=True).click()
            area = page.locator("#toolList").bounding_box()
            self.assertLessEqual(area["y"] + area["height"], 520)
            self.assertLessEqual(area["x"] + area["width"], 850)
            page.keyboard.press("End")
            expect(page.get_by_text("Настройка…", exact=True)).to_be_in_viewport()

    def test_overflow_closes_with_a_change(self):
        with self.session(850) as page:
            open_module(page, COMMON)
            hidden = "all => all.map(node => node.dataset.tool).filter(Boolean)"
            overflow = page.locator("#toolOverflow")
            page.click("#toolMore")
            self.grab(page, overflow.locator('[data-tool="toggleProblems"]'), *self.before(page, "undoDraft"))
            self.drop(page)
            self.assertEqual(self.shown(page)[:3], ["save", "toggleProblems", "undoDraft"])
            expect(overflow).to_be_hidden()
            page.click("#toolMore")
            rows = overflow.locator("[data-tool]").evaluate_all(hidden)
            self.assertNotIn("toggleProblems", rows)
            self.assertEqual(rows, page.locator("#toolbar [data-at][hidden]").evaluate_all(hidden))
            page.set_viewport_size({"width": 1500, "height": 900})
            expect(overflow).to_be_hidden()

    def test_icon_of_the_debugger_in_a_narrow_window(self):
        with self.session(850) as page:
            page.route("**/api/debug", lambda route: route.fulfill(json=CONNECTED))
            page.reload()
            open_module(page, COMMON)
            expect(page.locator("#toggleDebug")).to_be_visible()
            expect(page.locator("#bslStatus")).to_be_visible()
            for density in ("compact", "medium", "large"):
                with self.subTest(density):
                    page.evaluate("density => { document.body.dataset.density = density; }", density)
                    icon = page.locator("#toggleDebug svg").bounding_box()
                    self.assertLessEqual(icon["x"] + icon["width"], page.locator("#toggleProcesses").bounding_box()["x"])

    def test_first_paint_has_the_bar(self):
        held, holding = [], False

        def hold_workspace(route):
            if not holding:
                return route.continue_()
            held.append(route)
            route.request.frame.evaluate("window.workspaceHeld = true")

        with self.session(route=("**/api/workspace*", hold_workspace)) as page:
            open_module(page, COMMON)
            self.open_list(page, "launch")
            with page.expect_response("**/api/toolbar"):
                self.row(page, "launch").click()
            asked = []
            page.on("request", lambda request: asked.append(request.url) if "/api/toolbar" in request.url else None)
            holding = True
            page.reload(wait_until="domcontentloaded")
            expected = [item for item in DEVELOPMENT if item != "launch"]
            self.assertEqual(self.shown(page), expected)
            expect(self.tool(page, "update")).to_be_disabled()
            places = page.evaluate(OFFSETS)
            # DOMContentLoaded 不保证 Playwright 已收到请求。先检查首屏，再等拦截回调。
            page.wait_for_function("window.workspaceHeld")
            self.assertTrue(held)
            holding = False
            for route in held:
                route.continue_()
            open_module(page, COMMON)
            self.assertEqual(page.evaluate(OFFSETS), places)
            self.assertEqual(asked, [])

    def test_files_of_other_versions(self):
        with self.session() as page:
            open_module(page, COMMON)
            before = self.file("ide-settings.json").read_bytes() if list(
                (self.root / ".BetterTools").glob("*/ide-settings.json")) else None
            self.open_list(page, "launch")
            with page.expect_response("**/api/toolbar"):
                self.row(page, "launch").click()
            # Older versions refuse unknown settings, so the bar has a file of its own.
            after = list((self.root / ".BetterTools").glob("*/ide-settings.json"))
            self.assertEqual(after[0].read_bytes() if after else None, before)
            file, url = self.file(), page.url.rstrip("/")
            sets = dict(development=["save", "future", LINE, LINE, "save", "update"], later=["next"])
            file.write_text(json.dumps(dict(toolbar=sets)), "utf8")
            page.reload()
            open_module(page, COMMON)
            self.assertEqual(self.shown(page), ["save", LINE, "update"])
            self.open_list(page, "update")
            with page.expect_response("**/api/toolbar"):
                self.row(page, "locate").click()
            sets["development"].append("locate")
            self.assertEqual(json.loads(file.read_text("utf8"))["toolbar"], sets)
            deep = "[" * 200000 + "]" * 200000
            self.file("toolbar.json").with_name("theme.json").write_text('{"theme": ' + deep + "}", "utf8")
            for text in ("", "[]", "{}", '{"toolbar": ' + deep + "}", '{"toolbar": 5}', '{"toolbar": {"development": "save"}}',
                         '{"toolbar": {"development": ["\\"><script>"]}}'):
                file.write_text(text, "utf8")
                page.reload()
                self.assertEqual(self.shown(page), DEVELOPMENT, text[:80])
                self.assertEqual(file.read_text("utf8"), text)
            for wrong in (None, [], dict(development=[5]), dict(development=["a b"]), {"a-b": []}, dict(git=["save"] * 129)):
                answer = page.request.post(url + "/api/toolbar", data={"toolbar": wrong},
                                           headers={"Origin": url, "X-1C-Editor": "1"})
                self.assertEqual((answer.status, answer.json()["error"]), (400, "Проверьте кнопки панели"), wrong)

    def test_export_and_import(self):
        def choose(content):
            page.set_input_files("#settingsFile", dict(name="settings.json", mimeType="application/json",
                                                       buffer=json.dumps(content).encode()))

        with self.session() as page:
            open_module(page, COMMON)
            self.open_list(page, "launch")
            with page.expect_response("**/api/toolbar"):
                self.row(page, "launch").click()
            self.row(page, "save").press("End")
            page.keyboard.press("Enter")
            page.click('[data-section="transfer"]')
            page.evaluate("window.showSaveFilePicker = undefined")
            with page.expect_download() as download:
                page.click("#settingsExport")
            with open(download.value.path(), encoding="utf8") as file:
                data = json.load(file)
            changed = [item for item in DEVELOPMENT if item != "launch"]
            self.assertEqual(data["toolbar"], dict(development=changed))
            result, error = page.locator("#settingsResult"), page.locator("#wsError")
            choose(dict(data, toolbar=dict(git=5)))
            expect(error).to_contain_text("неверно указаны кнопки панели")
            choose(dict(data, toolbar=dict(git=["save"])))
            expect(result).to_contain_text("Настройки загружены")
            expect(result).not_to_contain_text("Пропущены")
            self.assertEqual(self.shown(page), changed)
            page.route("**/api/toolbar", lambda route: route.fulfill(status=400, json={"error": "Диск заполнен"}))
            page.click("#wsApply")
            expect(error).to_have_text("Настройки сохранены, кроме кнопок панели. Диск заполнен")
            expect(page.locator("#wsDialog")).to_be_visible()
            self.assertEqual(self.shown(page), changed)
            page.unroute("**/api/toolbar")
            with page.expect_response("**/api/toolbar"):
                page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(self.shown(page), DEVELOPMENT)
            self.perspective(page, "git")
            self.assertEqual(self.shown(page), ["save"])
            # A file of an older version says nothing about the bar.
            page.click("#ideSettings")
            page.click('[data-section="transfer"]')
            del data["toolbar"]
            choose(data)
            expect(result).to_contain_text("Настройки загружены")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(self.shown(page), ["save"])
            self.assertEqual(json.loads(self.file().read_text("utf8"))["toolbar"], dict(git=["save"]))

    def test_system_menu_opens_the_list(self):
        with self.session() as page:
            page.add_init_script("window.oneCToolbar = {onOpen: handler => { window.openButtons = handler; }}")
            page.reload()
            open_module(page, COMMON)
            page.evaluate("openButtons()")
            expect(self.row(page, "save")).to_be_focused()
            page.keyboard.press("Escape")
            page.click("#ideSettings")
            page.evaluate("openButtons()")
            expect(page.locator("#toolList")).to_be_hidden()

    def test_git_commands(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        sent = []

        def answer(route):
            sent.append(route.request.post_data_json["op"])
            route.fulfill(json=SNAPSHOT)

        with self.session() as page:
            page.route("**/api/git", answer)
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            open_module(page, COMMON)
            self.open_list(page, "launch")
            for name in ("gitCommit", "gitCreate"):
                self.row(page, name).click()
            page.keyboard.press("Escape")
            # Outside of its perspective a Git command opens it first.
            self.tool(page, "gitCommit").click()
            expect(page.locator("#perspective button[value=git]")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#gitMessage")).to_be_focused()
            self.pale(page, "gitFetch", "Нет удалённого репозитория")
            expect(self.tool(page, "gitStash")).to_be_enabled()
            page.evaluate("document.activeElement.blur()")
            self.tool(page, "gitCommit").click()
            expect(page.locator("#gitMessage")).to_be_focused()
            page.fill("#gitMessage", "Сообщение")
            self.tool(page, "gitCommit").click()
            expect(page.locator("dialog.question")).to_contain_text("Зафиксировать содержимое индекса")
            page.keyboard.press("Escape")
            self.perspective(page, "development")
            self.tool(page, "gitCreate").click()
            expect(page.locator("#gitTarget")).to_be_visible()
            page.click("#wsCancel")
            self.assertEqual(set(sent), {"status"})

    def test_git_commands_take_the_project_of_the_tab(self):
        def project(name):
            folder = self.folder / name
            write(folder, "Configuration.xml", descriptor(
                "Configuration", name, "<CommonModule>ОбщегоНазначения</CommonModule>",
                "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
            write(folder, COMMON.replace("/Ext/Module.bsl", ".xml"), descriptor("CommonModule", "ОбщегоНазначения"))
            write(folder, COMMON, "// " + name)
            page.evaluate("""async ([path, label]) => {
                await projects.post({op: "project", path, kind: "extension", label, owner: "main"});
                $("wsRefresh").click();
            }""", [str(folder), name])
            return page.wait_for_function("name => projects.nodes.find(node => node.project.label === name)?.workspaceId",
                                          arg=name).json_value()

        def chosen(id):
            expect(page.locator("#perspective button[value=git]")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#gitProject")).to_have_value(id)

        def answer(route):
            body = route.request.post_data_json
            asked.append((body["project"], body["op"]))
            route.fulfill(json=dict(SNAPSHOT, summary=dict(SNAPSHOT["summary"], repoRoot="/" + body["project"])))

        asked = []
        for folder in (self.root, self.folder / "Второй"):
            subprocess.run(["git", "init", "-q", str(folder)], check=True)
        with self.session() as page:
            second, third = project("Второй"), project("Третий")
            page.route("**/api/git", answer)
            page.evaluate("buttonBar.replace({development: ['gitStash', 'gitCompare']})")
            open_module(page, COMMON)
            self.perspective(page, "git")
            chosen("main")
            # The tab of another project. Git still remembers the first one.
            self.perspective(page, "development")
            open_module(page, f"@{second}/{COMMON}")
            asked.clear()
            self.tool(page, "gitStash").click()
            question = page.locator("#wsDialog")
            expect(question.locator("#gitStashMessage")).to_be_visible()
            expect(question).to_contain_text("/" + second)
            chosen(second)
            page.keyboard.press("Escape")
            expect(question).to_be_hidden()
            self.assertNotIn((second, "stash"), asked)
            self.assertEqual({id for id, _ in asked}, {second})
            # This one has no repository.
            self.perspective(page, "development")
            open_module(page, f"@{third}/{COMMON}")
            for name in ("gitStash", "gitCompare"):
                self.pale(page, name, 'Проект "Третий" не подключён к Git')
            # Without tabs the command belongs to the project chosen in Git.
            page.evaluate("() => { for (const tab of tabs.filter(tab => ownerTab(tab) === tab)) tabBar.discard(tab); }")
            page.wait_for_function("!active")
            asked.clear()
            self.tool(page, "gitCompare").click()
            chosen(second)
            expect(page.locator("#gitPatch")).to_have_text("Нет различий")
            self.assertEqual({id for id, _ in asked}, {second})
            # That project is removed: another one is not taken instead of it.
            self.perspective(page, "development")
            page.evaluate("async id => { await projects.post({op: 'detach', id}); $('wsRefresh').click(); }", second)
            page.wait_for_function("() => projects.nodes.length === 2")
            self.pale(page, "gitStash", 'Выберите проект в перспективе "Гит"')

    def test_without_repository(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.perspective(page, "git")
            expect(self.tool(page, "gitCompare")).to_be_disabled()
            expect(self.tool(page, "gitCompare")).to_have_attribute(
                "title", "Сравнить\n" + page.locator("#gitStatus").text_content())
            self.pale(page, "save", "Нет несохранённых изменений")

    def test_without_projects(self):
        self.root = self.folder / "empty"
        self.root.mkdir()
        with patch("test_module_panel.wait_for_ide", lambda page: expect(page.locator("#projectAssistant")).to_be_visible()), \
                self.session() as page:
            self.assertEqual(self.shown(page), DEVELOPMENT)
            self.pale(page, "update", "Нет базы у текущей конфигурации")
            self.pale(page, "searchTree", "Нет доступных проектов")
            self.pale(page, "locate", "Откройте объект или модуль")
            self.perspective(page, "git")
            self.pale(page, "gitFetch", "Нет подключённых проектов")


if __name__ == "__main__":
    unittest.main()
