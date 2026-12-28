"""Questions of the IDE in its own window instead of the one of the browser, with English buttons."""

import re
import shutil
import subprocess
import sys
import unittest

from test_module_panel import Browser, CATALOG, COMMON, MANAGER, ROOT, expect, open_module
from clean_dump import open_support
from check_forms import write

sys.path.insert(0, str(ROOT / "ZCode/packages/desktop/one-c"))
from metadata import Support


def supported(root):
    """The dump is on support with editing enabled: the configuration and a catalog have rules."""
    objects = {"Configuration.Пример": "Configuration.xml", f"Catalog.{CATALOG}": f"Catalogs/{CATALOG}.xml"}
    uids = {key: re.search(r'uuid="([^"]+)"', (root / path).read_text("utf-8-sig"))[1]
            for key, path in objects.items()}
    key = next(iter(uids.values()))
    rows = "".join(f"1,0,{uid},{uid}," for uid in uids.values())
    write(root, "Ext/ParentConfigurations.bin",
          f'{{6,0,1,{key},0,{key},"1.0","Vendor","Пример",{len(uids)},{rows}0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}')
    write(root, "ConfigDumpInfo.xml", "<ConfigDumpInfo>" + "".join(
        f'<Metadata id="{uid}" name="{name}"/>' for name, uid in uids.items()) + "</ConfigDumpInfo>")


def buttons(question):
    return question.locator("button:visible")


class Questions(Browser):
    def question(self, page, title):
        # The window below may carry the same name as its question.
        found = page.locator("dialog.question")
        expect(found.locator("strong")).to_have_text(title)
        return found

    def answer(self, question, name):
        question.get_by_role("button", name=name, exact=True).click()
        expect(question).to_have_count(0)

    def edit(self, page):
        open_module(page, COMMON)
        page.locator("#editor .view-lines").click()
        page.keyboard.type("// черновик")
        expect(page.locator("#tabs .tab.active.dirty")).to_have_count(1)

    def test_keyboard_on_a_destructive_question(self):
        with self.session() as page:
            self.edit(page)
            tabs = page.locator("#tabs .tab")
            count = tabs.count()

            def ask():
                page.keyboard.press("ControlOrMeta+w")
                found = self.question(page, "Несохранённые изменения")
                expect(found).to_contain_text("Закрыть без сохранения изменений?")
                expect(buttons(found)).to_have_text(["Закрыть без сохранения", "Отмена"])
                # Enter must not throw the text away by itself.
                expect(found.get_by_role("button", name="Отмена")).to_be_focused()
                return found

            def kept():
                expect(page.locator("dialog.question")).to_have_count(0)
                expect(tabs).to_have_count(count)
                page.wait_for_function("() => editor.hasTextFocus()")

            ask()
            # The same key again does not ask twice.
            page.keyboard.press("ControlOrMeta+w")
            page.keyboard.press("ControlOrMeta+w")
            expect(page.locator("dialog.question")).to_have_count(1)
            page.keyboard.press("Enter")
            kept()
            ask()
            page.keyboard.press("Escape")
            kept()
            ask()
            page.keyboard.press("Shift+Tab")
            page.keyboard.press("Enter")
            expect(tabs).to_have_count(count - 1)
            expect(page.locator("#tabs .tab.dirty")).to_have_count(0)

    def test_the_tab_changed_while_asked(self):
        with self.session() as page:
            self.edit(page)
            count = page.locator("#tabs .tab").count()
            page.keyboard.press("ControlOrMeta+w")
            found = self.question(page, "Несохранённые изменения")
            page.evaluate("() => { tabs.find(t => t.dirty).saving = true; }")
            self.answer(found, "Закрыть без сохранения")
            expect(page.locator("body")).to_contain_text("Вкладки изменились. Повторите закрытие.")
            expect(page.locator("#tabs .tab")).to_have_count(count)
            page.evaluate("() => { const t = tabs.find(t => t.dirty); t.saving = false; t.dirty = false; }")

    def test_questions_in_turn(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("""() => {
                window.answers = [];
                window.keys = [];
                document.addEventListener("keydown", e => keys.push(e.key));
                document.querySelector("#theme").focus();
                ask("Первая строка\\nВторая строка", {title: "Первый", yes: "Обновить"}).then(a => answers.push(a));
                ask(Array(200).fill("строка").join("\\n"), {title: "Второй", yes: "Удалить", danger: true})
                    .then(a => answers.push(a));
            }""")
            first = self.question(page, "Первый")
            expect(page.locator("dialog.question")).to_have_count(1)
            expect(first.locator("p")).to_have_text("Первая строка\nВторая строка", use_inner_text=True)
            expect(first.get_by_role("button", name="Обновить")).to_be_focused()
            page.keyboard.down("Enter")
            second = self.question(page, "Второй")
            expect(second.get_by_role("button", name="Отмена")).to_be_focused()
            # The key is still held: it does not answer the next question.
            page.keyboard.down("Enter")
            page.keyboard.down("Enter")
            expect(second).to_be_visible()
            page.keyboard.up("Enter")
            self.assertEqual(page.evaluate("answers"), [True])
            self.assertTrue(second.locator("p").evaluate("p => p.scrollHeight > p.clientHeight"))
            expect(second.get_by_role("button", name="Удалить")).to_be_in_viewport()
            page.keyboard.press("Escape")
            expect(page.locator("dialog.question")).to_have_count(0)
            expect(page.locator("#theme")).to_be_focused()
            self.assertEqual(page.evaluate("answers"), [True, False])
            self.assertNotIn("Escape", page.evaluate("keys"))

            # A message has one button.
            page.evaluate("""() => { ask("Осталась папка", {title: "Сообщение", yes: "Понятно", no: ""})
                .then(a => answers.push(a)); }""")
            found = self.question(page, "Сообщение")
            expect(buttons(found)).to_have_text(["Понятно"])
            expect(found.get_by_role("button", name="Понятно")).to_be_focused()
            page.keyboard.press("Enter")
            page.wait_for_function("() => answers.length === 3")

    def test_termination_of_the_asked_session_only(self):
        with self.session() as page:
            open_module(page, COMMON)
            state = dict(session="first", application="Первая", address="localhost", canTerminate=True,
                         targets=[], stops={}, rows=[], version=1)
            sent = []

            def debug(route):
                sent.append(route.request.post_data_json["op"])
                route.fulfill(json=state)

            page.route("**/api/debug", debug)
            page.evaluate("() => debugTools.started({types: [], users: [], errors: false, texts: [], points: []})")
            status = page.locator("#dbgStatus")
            expect(status).to_contain_text("Первая")
            page.click("#dbgMenuButton")
            page.click("#dbgTerminate")
            found = self.question(page, "Завершение отладки")
            expect(found.get_by_role("button", name="Отмена")).to_be_focused()
            # Another session started while the question was open.
            state.update(session="second", application="Вторая")
            expect(status).to_contain_text("Вторая")
            self.answer(found, "Завершить")
            for _ in range(2):
                with page.expect_response("**/api/debug"):
                    pass
            self.assertNotIn("terminate", sent)
            page.click("#dbgMenuButton")
            page.click("#dbgTerminate")
            found = self.question(page, "Завершение отладки")
            with page.expect_request(lambda r: r.url.endswith("/api/debug") and r.post_data_json["op"] == "terminate"):
                self.answer(found, "Завершить")

    def test_support_rules(self):
        supported(self.root)
        rules = self.root / "Ext/ParentConfigurations.bin"
        original = rules.read_bytes()
        with self.session() as page:
            open_support(page)
            dialog = page.locator("#supportDialog")
            page.locator("#supportRows select:enabled").first.select_option("2")
            expect(page.locator("#supportSave")).to_be_enabled()
            # Repeated Escape refuses the question and never closes the window with the changes.
            for _ in range(3):
                page.keyboard.press("Escape")
                found = self.question(page, "Поддержка конфигурации")
                expect(found).to_contain_text("Сбросить несохранённые правила поддержки?")
                expect(found.get_by_role("button", name="Отмена")).to_be_focused()
                page.keyboard.press("Escape")
                expect(found).to_have_count(0)
                expect(dialog).to_be_visible()
                expect(page.locator("#supportSave")).to_be_enabled()

            page.click("#supportSave")
            found = self.question(page, "Поддержка конфигурации")
            self.answer(found, "Отмена")
            self.assertEqual(rules.read_bytes(), original)

            # The project changed while the question was open: nothing is written.
            page.click("#supportSave")
            found = self.question(page, "Поддержка конфигурации")
            page.evaluate("() => { window.asked = configuration; configuration = {...configuration}; }")
            self.answer(found, "Записать правила")
            expect(page.locator("#supportNote")).to_contain_text("Проект изменился")
            self.assertEqual(rules.read_bytes(), original)
            page.evaluate("() => { configuration = window.asked; }")

            page.click("#supportCancel")
            self.answer(self.question(page, "Поддержка конфигурации"), "Сбросить")
            expect(dialog).to_be_hidden()

    def test_enable_editing(self):
        supported(self.root)
        rules = self.root / "Ext/ParentConfigurations.bin"
        closed = rules.read_bytes().replace(b"{6,0,1,", b"{6,1,1,", 1)
        config, catalog = Support(closed).rules
        sent = []

        def answer(route):
            # The real command starts 1C to check the file of the supplier.
            body = route.request.post_data_json
            sent.append((body["action"], body["objects"]))
            data = Support(Support(closed).enable_editing(config, body["objects"]))
            rules.write_bytes(data.raw)
            route.fulfill(json=dict(data.summary(), backup="copy.bin",
                                    editableModes={uid: 1 for uid in data.rules if data.mode(uid)}))

        for mode, result in enumerate(['Правила других объектов меняются в окне "Поддержка"',
                                       "Объекты поставки редактируются с сохранением поддержки"]):
            rules.write_bytes(closed)
            with self.subTest(mode=mode), self.session() as page:
                page.route("**/api/support", answer)
                open_support(page)
                expect(page.locator("#supportNote")).to_contain_text("можно выбрать при включении изменений")
                page.click("#supportEnable")
                found = self.question(page, "Поддержка конфигурации")
                expect(found).to_contain_text('откроются и объекты с пометкой "Изменения не рекомендуются"')
                choice = found.locator("select")
                expect(choice).to_have_accessible_name(re.compile("^Остальные объекты поставки"))
                # Nothing but the root is opened without an explicit choice.
                expect(choice.locator("option:checked")).to_have_text("Не редактируются")
                if mode:
                    choice.select_option("Редактируются с сохранением поддержки")
                self.answer(found, "Включить изменения")
                expect(page.locator("#supportDialog")).to_be_hidden()
                expect(page.locator("#status")).to_contain_text(result)
                self.assertEqual(sent.pop(), ("enableEditing", mode))
                self.assertEqual(page.evaluate("""uid => walkTree(configuration.parent.children,
                    n => n.supportId === uid)?.support""", catalog), mode)

    def test_merge_into_the_project(self):
        other = self.folder / "other"
        shutil.copytree(self.root, other)
        write(other, COMMON, "// из другой выгрузки")
        module = self.root / COMMON
        original = module.read_bytes()
        with self.session() as page:
            open_module(page)
            page.locator(".projectRow").first.click(button="right")
            page.get_by_role("menuitem", name="Сравнить и объединить…").click()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            row = page.locator(".mergeRow.leaf").filter(has_text="Модуль")
            colour = "e => getComputedStyle(e).color"
            accent = page.locator("#mergeSelected").evaluate(colour)
            self.assertNotEqual(row.locator("> span").last.evaluate(colour), accent)
            row.locator("input").check()
            self.assertEqual(row.locator("> span").last.evaluate(colour), accent)
            page.click("#mergeApply")
            found = self.question(page, "Объединение с проектом")
            expect(found).to_contain_text("Выбрано 1, файлов к удалению 0.")
            expect(found).to_contain_text("База останется без изменений.")
            self.answer(found, "Отмена")
            expect(page.locator("#mergeDialog")).to_be_visible()

            # A draft appeared under the question: the files stay as they are.
            page.click("#mergeApply")
            found = self.question(page, "Объединение с проектом")
            page.evaluate("() => { tabs[0].dirty = true; }")
            self.answer(found, "Применить")
            expect(page.locator("#mergeDialog")).to_be_visible()
            self.assertEqual(module.read_bytes(), original)

            page.evaluate("() => { tabs[0].dirty = false; }")
            page.click("#mergeApply")
            with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/workspace")):
                self.answer(self.question(page, "Объединение с проектом"), "Применить")
            expect(page.locator("#mergeDialog")).to_be_hidden()
            expect(page.locator("dialog.question")).to_have_count(0)
            self.assertIn("из другой выгрузки", module.read_text("utf-8-sig"))
            expect(page.locator("#status")).to_contain_text("Объединено файлов · 1")

    def test_merge_reloads_an_open_module_through_electron(self):
        other = shutil.copytree(self.root, self.folder / "other")
        write(other, COMMON, "// После объединения")
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("""() => {
                window.oneCReload = () => {
                    sessionStorage.setItem("reloadRequested", "yes");
                    location.reload();
                };
            }""")
            page.locator(".projectRow").first.click(button="right")
            page.get_by_role("menuitem", name="Сравнить и объединить…").click()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            page.locator(".mergeRow.leaf input").check()
            page.click("#mergeApply")
            self.answer(self.question(page, "Объединение с проектом"), "Применить")
            expect(page.locator("#status")).to_contain_text("Объединено файлов · 1")
            self.assertEqual(page.evaluate("sessionStorage.getItem('reloadRequested')"), "yes")
            self.assertEqual(page.evaluate("active.path"), COMMON)
            self.assertEqual(page.evaluate("active.model.getValue()"), "// После объединения")

    def test_priority_keeps_the_directive_but_not_the_module_header(self):
        other = shutil.copytree(self.root, self.folder / "other")
        left = "// Описание\nПроцедура Слева()\nКонецПроцедуры\n"
        right = "&НаКлиенте\n \n\nПроцедура Справа()\nКонецПроцедуры\n"
        header = "// Заголовок модуля\n\n"
        write(self.root, COMMON, header + left)
        write(other, COMMON, header + right)
        with self.session() as page:
            page.locator(".projectRow").first.click(button="right")
            page.get_by_role("menuitem", name="Сравнить и объединить…").click()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            page.click(".moduleGear")
            for mode, first, second in (("preferLeft", left, right), ("preferRight", right, left)):
                page.select_option("#moduleMode", mode)
                result = page.evaluate("""() => monaco.editor.getEditors().find(e =>
                    e.getDomNode()?.closest('#moduleResult')).getModel().getLinesContent()""")
                self.assertEqual("\n".join(result), header + first + "\n" + second)

    def test_closing_the_comparison(self):
        other = self.folder / "other"
        shutil.copytree(self.root, other)
        write(other, COMMON, "// из другой выгрузки")
        with self.session() as page:
            merge, preview = page.locator("#mergeDialog"), page.locator("#mergePreview")
            row = page.locator(".mergeRow.leaf")
            box, name = row.locator("input"), row.locator(".mergeLabel button")
            gear, window = row.locator(".moduleGear"), page.locator("#moduleMerge")

            def compare():
                page.locator(".projectRow").first.click(button="right")
                page.get_by_role("menuitem", name="Сравнить и объединить…").click()
                page.fill("#wsCompareFolder", str(other))
                page.click("#wsApply")
                expect(row).to_have_count(1)

            def view():
                name.click()
                expect(preview).to_be_visible()
                page.locator("#mergeDiff .editor.modified .view-lines").click()

            def asked():
                found = self.question(page, "Закрытие сравнения")
                expect(found).to_contain_text("Закрыть сравнение? Отметки не сохранятся.")
                expect(buttons(found)).to_have_text(["Закрыть", "Остаться"])
                expect(found.get_by_role("button", name="Остаться")).to_be_focused()
                return found

            compare()
            box.check()
            view()
            # Escape of the search inside the view closes only that search.
            found = page.locator("#mergeDiff .find-widget.visible")
            page.keyboard.press("ControlOrMeta+f")
            expect(found).to_have_count(1)
            page.keyboard.press("Escape")
            expect(found).to_have_count(0)
            expect(preview).to_be_visible()
            # The next Escape closes only the view.
            page.keyboard.press("Escape")
            expect(preview).to_be_hidden()
            expect(merge).to_be_visible()
            expect(box).to_be_checked()
            expect(name).to_be_focused()
            # A filled search is only cleared.
            page.fill("#mergeSearch", "Модуль")
            page.keyboard.press("Escape")
            expect(page.locator("#mergeSearch")).to_have_value("")
            expect(page.locator("dialog.question")).to_have_count(0)
            # Chromium would close the window by itself at the second Escape in a row.
            box.focus()
            for _ in range(3):
                page.keyboard.press("Escape")
                found = asked()
                page.keyboard.press("Escape")
                expect(found).to_have_count(0)
                expect(merge).to_be_visible()
                expect(box).to_be_focused()
            page.click("#mergeCancel")
            self.answer(asked(), "Остаться")
            expect(box).to_be_checked()
            # The key reaches the window when the focus has left it.
            page.evaluate("document.activeElement.blur()")
            page.keyboard.press("Escape")
            self.answer(asked(), "Закрыть")
            expect(merge).to_be_hidden()

            # Without marks the window closes at once.
            compare()
            page.keyboard.press("Escape")
            expect(merge).to_be_hidden()
            compare()
            page.click("#mergeCancel")
            expect(merge).to_be_hidden()

            compare()
            gear.click()
            window.locator("#moduleResult .view-lines").click()
            page.keyboard.press("Escape")
            expect(window).to_be_hidden()
            expect(merge).to_be_visible()
            # Escape of the module window does not stay in the editor of the view.
            view()
            page.keyboard.press("Escape")
            expect(preview).to_be_hidden()
            # A merged text outlives its mark, and it is lost with the window too.
            gear.click()
            window.locator("#moduleResult .view-lines").click()
            page.keyboard.type("// ")
            page.click("#moduleOK")
            box.uncheck()
            page.click("#mergeCancel")
            self.answer(asked(), "Закрыть")
            expect(merge).to_be_hidden()

    def test_comparison_shown_again_before_a_frame(self):
        other = self.folder / "other"
        lines = [f"// строка {number}" for number in range(1, 201)]
        write(self.root, COMMON, "\n".join(lines))
        shutil.copytree(self.root, other)
        lines[119] = "// из другой выгрузки"
        write(other, COMMON, "\n".join(lines))
        with self.session() as page:
            page.evaluate("""() => {
                window.ResizeObserver = class extends ResizeObserver {
                    constructor(report) {
                        super((...args) => { if (!window.lateFrame) report(...args); });
                    }
                };
            }""")
            page.locator(".projectRow").first.click(button="right")
            page.get_by_role("menuitem", name="Сравнить и объединить…").click()
            page.fill("#wsCompareFolder", str(other))
            page.click("#wsApply")
            name, view = page.locator(".mergeRow.leaf .mergeLabel button"), page.locator("#mergeDiff")
            columns = view.locator(".monaco-diff-editor.side-by-side")
            name.click()
            expect(columns).to_have_count(1)
            page.click("#mergeHide")
            # The hidden view has no width.
            expect(columns).to_have_count(0)
            page.evaluate("() => { window.lateFrame = true; }")
            name.click()
            expect(view.locator(".modified .line-insert").first).to_be_visible()
            expect(columns).to_have_count(1)
            expect(view.locator(".modified .line-delete")).to_have_count(0)
            # The change is in the middle of the view, not at its top.
            first = page.evaluate(
                "() => monaco.editor.getDiffEditors()[0].getModifiedEditor().getVisibleRanges()[0].startLineNumber")
            self.assertLess(first, 118)

    def test_git_commit(self):
        # Only the project has to be in a repository. The operations need the built Git module of the desktop.
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        snapshot = dict(summary=dict(repoRoot="/repo", branchName="main", ahead=0, behind=0, trackingBranchName=""),
                        branches=[dict(name="main", isCurrent=True)], refs=[], commits=[], remotes=[], stashes=[],
                        unstagedChanges=[dict(workspaceRelativePath="Ext/SessionModule.bsl", isUntracked=True)],
                        stagedChanges=[dict(workspaceRelativePath="Configuration.xml")])
        sent = []

        def answer(route):
            sent.append(route.request.post_data_json["op"])
            route.fulfill(json=snapshot)

        with self.session() as page:
            page.route("**/api/git", answer)
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            page.click("#perspective button[value=git]")
            page.fill("#gitMessage", "второй")
            page.click("#gitCommit")
            found = self.question(page, "Коммит")
            expect(found).to_contain_text("в ветке \u00abmain\u00bb")
            self.answer(found, "Отмена")

            # Another branch appeared on the panel while the question was open.
            page.click("#gitCommit")
            found = self.question(page, "Коммит")
            snapshot["summary"]["branchName"] = "other"
            snapshot["branches"] = [dict(name="other", isCurrent=True)]
            page.evaluate("() => gitTools.open()")
            self.answer(found, "Зафиксировать")
            expect(page.locator("#gitStatus")).to_contain_text("Состояние Git изменилось")
            self.assertNotIn("commit", sent)

            page.click("#gitCommit")
            found = self.question(page, "Коммит")
            with page.expect_request(lambda r: r.url.endswith("/api/git") and r.post_data_json["op"] == "commit"):
                self.answer(found, "Зафиксировать")
            # A command during the operation is refused. The message is cleared by the end of the operation.
            expect(page.locator("#gitMessage")).to_have_value("")
            expect(page.locator("#gitMessage")).to_be_enabled()

            # The command of the tree asks through the list of changes.
            page.evaluate("() => gitTools.select(projects.nodes[0].workspaceId, null, 'stageProject')")
            found = self.question(page, "Добавление в индекс")
            expect(found).to_contain_text("Добавить изменения всего проекта в индекс?")
            self.answer(found, "Отмена")

    def test_query_constructor(self):
        with self.session() as page:
            open_module(page, MANAGER)
            page.locator("#editor .view-lines").click()
            page.keyboard.press("ControlOrMeta+Alt+q")  # Monaco takes Cmd instead of Ctrl on macOS.
            page.fill("#querySearch", CATALOG)
            page.locator("#queryDialog").get_by_text("Справочник." + CATALOG, exact=True).first.dblclick()
            page.locator("#queryFields").get_by_text("Ссылка", exact=True).dblclick()
            tables = page.locator("#queryTables button")
            expect(tables).to_have_count(1)
            page.click("#queryDeleteSource")
            found = self.question(page, "Конструктор запроса")
            expect(found.get_by_role("button", name="Отмена")).to_be_focused()
            page.keyboard.press("Escape")
            expect(found).to_have_count(0)
            expect(page.locator("#queryDialog")).to_be_visible()
            expect(tables).to_have_count(1)
            page.click("#queryDeleteSource")
            self.answer(self.question(page, "Конструктор запроса"), "Удалить")
            expect(tables).to_have_count(0)

            page.locator("#queryDialog").get_by_text("Справочник." + CATALOG, exact=True).first.dblclick()
            clear = page.locator("#querySourceActions").get_by_title("Убрать все")
            clear.click()
            self.answer(self.question(page, "Конструктор запроса"), "Отмена")
            expect(tables).to_have_count(1)
            clear.click()
            self.answer(self.question(page, "Конструктор запроса"), "Убрать всё")
            expect(tables).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
