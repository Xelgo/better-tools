"""The panel with the history of Git: graph, objects of a commit, filters and changes made outside."""

from contextlib import contextmanager
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from test_module_panel import CATALOG, COMMON, DOCUMENT, FORM, MANAGER, ROOT, Tree, expect, open_module, write


class GitPanel(Tree):
    def setUp(self):
        super().setUp()
        self.day = 0
        self.git("init", "-q", "-b", "main")

    def git(self, *args, **options):
        self.day += 1
        date = f"2026-12-{1 + self.day // 24:02}T{self.day % 24:02}:00:00Z"
        env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        return subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Анна \"А\" & Ко", "-c", "user.email=anna@example.org",
                               *args], check=True, stdout=subprocess.PIPE, env=env, **options).stdout.decode().strip()

    def commit(self, message, path=None, text=""):
        if path:
            write(self.root, path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    @contextmanager
    def panel(self, width=1500):
        with self.session(width) as page:
            page.wait_for_function("() => projects.nodes.length")
            page.click("#perspective button[value=git]")
            yield page

    def subjects(self, page):
        return page.locator("#gitCommits .gitSubject > span:last-child")

    def choose(self, page, subject):
        page.locator("#gitCommits [data-hash]").filter(has_text=subject).click()
        expect(page.locator("#gitCommitInfo h3")).to_have_text(subject)

    def item(self, page, text):
        return page.locator("#gitComposition [data-row]").filter(has_text=text)

    def history(self):
        """Two branches with a merge."""
        self.commit("Начало")
        self.git("checkout", "-qb", "topic")
        self.commit("Скидки в товарах", MANAGER, "// Скидки")
        self.git("tag", "v1")
        self.git("checkout", "-q", "main")
        self.commit("Правка <b>модуля</b>", COMMON, "// Правка")
        self.git("merge", "-q", "--no-ff", "-m", "Слияние", "topic")

    def test_form_modes_in_history(self):
        path = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form.xml"
        self.commit("Создание")
        xml = (self.root / path).read_text("utf-8-sig")
        self.commit("Колонка", path, xml.replace("<DataPath>", "<Width>12</Width><DataPath>"))
        with self.panel() as page:
            self.choose(page, "Колонка")
            self.item(page, DOCUMENT).first.click()
            modes = page.locator("#gitPair .gitDiffModes")
            modes.locator('[value="object"]').click()
            view = page.frame_locator("#gitPair iframe")
            expect(view.locator(".fpd-card.fpd-changed")).to_contain_text("12")
            modes.locator('[value="git"]').click()
            expect(page.locator("#gitPair .gitPatch")).to_contain_text("<Width>12</Width>")
            modes.locator('[value="text"]').click()
            expect(page.locator("#gitPairEditor .editor").last).to_contain_text("12")
            page.click("#gitPairClose")
            expect(page.locator("#gitPair iframe")).to_have_count(0)

    def test_graph_objects_and_comparison(self):
        self.history()
        with self.panel() as page:
            expect(self.subjects(page)).to_have_text(["Слияние", "Скидки в товарах", "Правка <b>модуля</b>", "Начало"])
            first = page.locator("#gitCommits [data-hash]").first
            expect(first.locator(".gitLabel")).to_have_text(["HEAD", "main"])
            expect(first.locator(".gitAuthorName")).to_have_text('Анна "А" & Ко')
            # The merge starts two lines, they come together at the first commit.
            self.assertEqual(page.locator("#gitCommits svg").evaluate_all("list => list.map(e => e.querySelectorAll('path').length)"),
                             [2, 4, 4, 2])
            # The graph fills the whole row, otherwise the lines of the neighbours do not meet.
            self.assertEqual(page.locator("#gitCommits svg").evaluate_all("list => list.map(e => e.getBoundingClientRect().height)"),
                             [24] * 4)
            self.choose(page, "Правка <b>модуля</b>")
            expect(self.item(page, "ОбщегоНазначения")).to_contain_text("модуль")
            self.item(page, "ОбщегоНазначения").click()
            expect(page.locator("#gitPairTitle")).to_have_text("Общий модуль ОбщегоНазначения: модуль")
            sides = page.locator("#gitPairEditor .editor")
            expect(sides.first).to_contain_text("Служебные методы")
            expect(sides.last).to_contain_text("Правка")
            page.click("#gitPairClose")
            expect(page.locator("#gitPath")).to_be_visible()
            # Every parent of a merge shows its own changes.
            self.choose(page, "Слияние")
            expect(self.item(page, CATALOG)).to_have_count(1)
            page.select_option("#gitAgainst", index=1)
            expect(self.item(page, "ОбщегоНазначения")).to_have_count(1)
            expect(self.item(page, CATALOG)).to_have_count(0)
            page.click('#gitCommitInfo [data-files="1"]')
            expect(self.item(page, COMMON)).to_have_count(1)
            page.evaluate("navigator.clipboard.writeText = async text => { window.copied = text; }")
            page.click('[data-copy="message"]')
            page.wait_for_function("window.copied === 'Слияние'")
            page.click("#gitCommitInfo .gitParent >> nth=1")
            expect(page.locator("#gitCommitInfo h3")).to_have_text("Скидки в товарах")
            expect(page.locator('#gitCommits [aria-selected="true"]')).to_contain_text("Скидки в товарах")
            page.locator("#gitCommits").press("ArrowUp")
            expect(page.locator("#gitCommitInfo h3")).to_have_text("Слияние")

    def test_branches_and_filters(self):
        self.history()
        with self.panel() as page:
            branches = page.locator("#gitRefList [data-ref]")
            expect(branches).to_have_text(["Все ветки", "main" + "текущая", "topic", "v1"])
            branches.filter(has_text="topic").click()
            expect(self.subjects(page)).to_have_text(["Скидки в товарах", "Начало"])
            page.click('#gitChips [data-clear="ref"]')
            expect(self.subjects(page)).to_have_count(4)
            page.locator("#gitSearch").press_sequentially("СКИДКИ ")
            expect(self.subjects(page)).to_have_text(["Скидки в товарах"])
            # The search and an outside change do not touch the text that is being typed.
            self.git("branch", "later")
            expect(page.locator('[data-ref="refs/heads/later"]')).to_be_visible()
            expect(page.locator("#gitSearch")).to_have_value("СКИДКИ ")
            expect(page.locator("#gitCommits path")).to_have_count(0)
            page.fill("#gitAuthor", "никто")
            expect(page.locator("#gitHistoryStatus")).to_have_text("По этому отбору ничего не найдено")
            page.click("#gitResetFilter")
            expect(self.subjects(page)).to_have_count(4)
            expect(page.locator("#gitSearch")).to_have_value("")
            expect(page.locator("#gitResetFilter")).to_be_hidden()
            page.fill("#gitHistoryPath", "CommonModules")
            expect(self.subjects(page)).to_have_text(["Правка <b>модуля</b>", "Начало"])

    def test_history_of_an_object(self):
        self.history()
        self.commit("Форма", f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl", "// Форма")
        self.commit("Документ", f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl", "// Документ")
        with self.session() as page:
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            self.row(page, "Справочники").locator(".arrow").click()
            self.menu(page, CATALOG).get_by_text("Показать историю", exact=True).click()
            expect(page.locator("#gitChips")).to_have_text("Справочник " + CATALOG)
            expect(self.subjects(page)).to_have_text(["Скидки в товарах", "Начало"])
            page.click("#gitChips button")
            expect(self.subjects(page)).to_have_count(6)
            page.click("#perspective button[value=development]")
            # A tab shows the history of its object, the tree also that of the form alone.
            self.form_tab(page)
            page.locator("#tabs .tab").filter(has_text=FORM).first.click(button="right")
            page.click('#tabMenu [data-command="history"]')
            expect(self.subjects(page)).to_have_text(["Документ", "Форма", "Начало"])
            page.evaluate("path => gitTools.showHistory('main', path, true)", f"Documents/{DOCUMENT}/Forms/{FORM}.xml")
            expect(self.subjects(page)).to_have_text(["Форма", "Начало"])
            self.choose(page, "Форма")
            page.locator("#gitComposition .gitItem").filter(has_text=DOCUMENT).hover()
            page.click("#gitComposition [data-locate]")
            expect(page.locator("#tree .row.selected")).to_contain_text(DOCUMENT)

    def test_two_commits(self):
        self.history()
        with self.panel() as page:
            self.choose(page, "Слияние")
            rows = page.locator("#gitCommits [data-hash]")
            rows.filter(has_text="Начало").click(modifiers=["ControlOrMeta"])
            expect(page.locator('#gitCommits [aria-selected="true"]')).to_have_count(2)
            expect(self.item(page, "")).to_have_count(0)
            page.get_by_text("Сравнить коммиты", exact=True).click()
            sides = page.locator("#gitCommitInfo dd")
            expect(sides.first).to_contain_text("Начало")
            expect(sides.last).to_contain_text("Слияние")
            expect(self.item(page, CATALOG)).to_have_count(1)
            self.item(page, "ОбщегоНазначения").click()
            editors = page.locator("#gitPairEditor .editor")
            expect(editors.first).to_contain_text("Служебные методы")
            expect(editors.last).to_contain_text("Правка")
            page.click("[data-swap]")
            expect(sides.first).to_contain_text("Слияние")
            self.item(page, "ОбщегоНазначения").click()
            expect(editors.first).to_contain_text("Правка")
            expect(editors.last).to_contain_text("Служебные методы")
            # A plain click returns to one commit.
            self.choose(page, "Начало")
            expect(page.locator('#gitCommits [aria-selected="true"]')).to_have_count(1)

    def test_commit_and_working_copy(self):
        self.commit("Начало")
        write(self.root, COMMON, "// Ещё не в коммите")
        with self.panel() as page:
            self.choose(page, "Начало")
            page.get_by_text("Сравнить с рабочей копией", exact=True).click()
            expect(page.locator("#gitCommitInfo dd")).to_contain_text(["Начало", "Рабочая копия"])
            self.item(page, "ОбщегоНазначения").click()
            expect(page.locator("#gitPairSides")).to_contain_text("рабочая копия")
            expect(page.locator("#gitPairEditor .editor").last).to_contain_text("Ещё не в коммите")

    def test_restore_and_undo(self):
        self.commit("Начало")
        file = self.root / COMMON
        first = file.read_bytes()
        self.commit("Правка", COMMON, "// Правка")
        changed = file.read_bytes()
        with self.session() as page:
            open_module(page, COMMON)
            page.click("#perspective button[value=git]")
            self.choose(page, "Начало")
            question = page.locator("#gitRestoreText")

            def ask():
                page.locator("#gitComposition .gitItem").filter(has_text="Общие модули").wait_for()
                row = page.locator("#gitComposition .gitItem").filter(has_text="ОбщегоНазначения")
                row.scroll_into_view_if_needed()
                row.hover()
                row.locator("[data-restore]").click()
                expect(question).to_contain_text('Восстановить "Общий модуль ОбщегоНазначения"')
                expect(question).to_contain_text("заменить 1")

            ask()
            expect(page.locator("#gitRestoreFile option")).to_have_text(["Заменить: модуль"])
            sides = page.locator("#gitPairEditor .editor")
            expect(sides.first).to_contain_text("Правка")
            expect(sides.last).to_contain_text("Служебные методы")
            page.click("#gitRestoreCancel")
            self.assertEqual(file.read_bytes(), changed)
            # The draft of an open tab is not lost under the restored file.
            page.evaluate("""active.model.pushEditOperations([], [
                { range: active.model.getFullModelRange(), text: "// Черновик" }], () => null)""")
            page.wait_for_function("active.dirty")
            ask()
            page.click("#gitRestoreApply")
            expect(page.locator("#status")).to_contain_text("Сначала сохраните")
            self.assertEqual(file.read_bytes(), changed)
            page.evaluate("active.model.undo()")
            page.wait_for_function("!active.dirty")
            page.click("#gitRestoreApply")
            expect(question).to_contain_text("Восстановлено")
            self.assertEqual(file.read_bytes(), first)
            page.wait_for_function("active.model.getValue().includes('Служебные методы')")
            page.click("#gitRestoreUndo")
            expect(question).to_have_text("Прежние файлы возвращены.")
            self.assertEqual(file.read_bytes(), changed)
            expect(page.locator("#gitRestoreUndo")).to_be_hidden()

    def test_draft_in_another_window_and_a_slow_writing(self):
        self.commit("Начало")
        file = self.root / COMMON
        first = file.read_bytes()
        self.commit("Правка", COMMON, "// Правка")
        changed = file.read_bytes()
        with self.session() as page:
            with page.expect_popup() as window:
                page.evaluate("() => { window.open(location.href) }")
            other = window.value
            other.wait_for_function("() => window.openReference")
            open_module(other, COMMON)
            other.evaluate("""active.model.pushEditOperations([], [
                { range: active.model.getFullModelRange(), text: "// Черновик" }], () => null)""")
            other.wait_for_function("active.dirty")
            page.click("#perspective button[value=git]")
            self.choose(page, "Начало")
            self.ask(page, "ОбщегоНазначения")
            page.click("#gitRestoreApply")
            expect(page.locator("#gitPairMessage")).to_contain_text("вкладках всех окон")
            self.assertEqual(file.read_bytes(), changed)
            other.evaluate("active.model.undo()")
            other.wait_for_function("!active.dirty")
            held = []
            page.route("**/api/git", lambda route: held.append(route) if route.request.post_data_json["op"] == "restoreCommit"
                       else route.fallback())
            page.click("#gitRestoreApply")
            expect(page.locator("#gitRestoreCancel")).to_be_disabled()
            expect(page.locator("#gitPairClose")).to_be_disabled()
            # Another comparison does not take the place of the writing.
            self.item(page, "ОбщегоНазначения").click()
            expect(page.locator("#gitRestorePlan")).to_be_visible()
            while not held:
                page.wait_for_timeout(50)
            held[0].continue_()
            expect(page.locator("#gitRestoreText")).to_contain_text("Восстановлено")
            self.assertEqual(file.read_bytes(), first)
            page.click("#gitRestoreUndo")
            expect(page.locator("#gitRestoreText")).to_have_text("Прежние файлы возвращены.")

    def ask(self, page, name):
        row = page.locator("#gitComposition .gitItem").filter(has_text=name)
        row.scroll_into_view_if_needed()
        row.hover()
        row.locator("[data-restore]").click()
        expect(page.locator("#gitRestoreText")).to_contain_text("Восстановить")

    def test_what_is_offered(self):
        self.commit("Начало")
        path = f"Catalogs/{CATALOG}.xml"
        text = (self.root / path).read_text("utf-8-sig")
        write(self.root, path, text.replace("<Comment/>", "<Comment>Правка</Comment>", 1))
        write(self.root, MANAGER, "// Правка")
        write(self.root, f"Catalogs/{CATALOG}/Ext/Help.xml", "<Help/>")
        self.commit("Справочник")
        with self.panel() as page:
            self.choose(page, "Справочник")
            self.item(page, CATALOG).click()
            rows = page.locator("#gitComposition .gitItem")
            expect(rows).to_have_count(5)
            # The object and its module. The description and the help come back only with the whole object.
            self.assertEqual([bool(row.locator("[data-restore]").count()) for row in rows.all()],
                             ["модуль" in row.inner_text() and "описание" not in row.inner_text() or i == 1
                              for i, row in enumerate(rows.all())])
            page.click('#gitCommitInfo [data-files="1"]')
            expect(rows.first).to_contain_text(".xml")
            expect(page.locator("#gitComposition [data-restore]")).to_have_count(0)
            # The history from the menu of the navigator offers the whole object.
            page.click("#perspective button[value=development]")
            self.row(page, "Справочники").locator(".arrow").click()
            self.menu(page, CATALOG).get_by_text("Показать историю", exact=True).click()
            expect(self.subjects(page)).to_have_text(["Справочник", "Начало"])
            self.choose(page, "Начало")
            page.click('#gitCommitInfo [data-restore="filter"]')
            expect(page.locator("#gitRestoreFile option")).to_have_count(3)
            expect(page.locator("#gitRestoreApply")).to_be_enabled()
            held = []
            page.route("**/api/git-history", lambda route: held.append(route) if route.request.post_data_json["op"] == "restorePair"
                       else route.fallback())
            page.select_option("#gitRestoreFile", index=1)
            expect(page.locator("#gitRestoreApply")).to_be_disabled()
            page.wait_for_function("() => document.getElementById('gitRestoreApply').disabled")
            while not held:
                page.wait_for_timeout(50)
            held[0].continue_()
            expect(page.locator("#gitRestoreApply")).to_be_enabled()
        self.git("mv", COMMON.split("/")[0] + "/ОбщегоНазначения.xml", "CommonModules/Другое.xml")
        with self.panel() as page:
            self.choose(page, "Справочник")
            page.get_by_text("Сравнить с рабочей копией", exact=True).click()
            expect(self.item(page, "Другое")).to_have_count(1)
            expect(page.locator("#gitComposition .gitItem").filter(has_text="Другое").locator("[data-restore]")).to_have_count(0)

    def test_references_and_refusal(self):
        self.commit("Начало")
        path = f"Documents/{DOCUMENT}.xml"
        text = (self.root / path).read_text("utf-8-sig")
        write(self.root, path, text.replace("<Comment/>", "<Comment>Правка</Comment>", 1))
        with self.panel() as page:
            self.choose(page, "Начало")
            page.get_by_text("Сравнить с рабочей копией", exact=True).click()
            self.ask(page, DOCUMENT)
            expect(page.locator("#gitRestoreText")).to_contain_text("чего сейчас нет: Документ РеализацияТоваровУслуг")
            page.click("#gitRestoreCancel")
            write(self.root, path, text.replace('uuid="', 'uuid="0', 1))
            page.locator("#gitComposition .gitItem").filter(has_text=DOCUMENT).locator("[data-restore]").click(force=True)
            expect(page.locator("#gitPairMessage")).to_contain_text("создали заново")
            expect(page.locator("#gitRestorePlan")).to_be_hidden()

    def test_interrupted_writing_is_offered_at_the_start(self):
        sys.path.insert(0, str(ROOT / "ide/packages/desktop/one-c"))
        import project_writes
        from metadata import Dump
        from projects import Workspace
        from storage import workspace_scope
        file = self.root / COMMON
        old, config = file.read_bytes(), self.root / "Configuration.xml"
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile")):
            ws = Workspace(Dump(self.root))
            try:
                real = project_writes.put

                def crash(path, *args, **options):
                    if path == config.resolve():
                        raise KeyboardInterrupt
                    real(path, *args, **options)

                with workspace_scope(ws), patch.object(project_writes, "put", crash), self.assertRaises(KeyboardInterrupt):
                    project_writes.commit({file.resolve(): (old, b"// new"), config.resolve(): (config.read_bytes(), b"new")},
                                          "0" * 32, title="Проверка")
            finally:
                ws.close()
        with self.session() as page:
            fields = page.locator("#wsFields")
            expect(fields).to_contain_text('операция "Проверка". Записано файлов 1 из 2')
            page.click("#wsCancel")
            page.evaluate("""() => {
                const pending = offerUnfinished();
                projects.modal("Настройки", "<p>Настройки проекта</p>", "Готово", () => {});
                return pending;
            }""")
            expect(fields).to_contain_text("Настройки проекта")
            page.click("#wsApply")
            expect(fields).to_contain_text('операция "Проверка"')

            def checked(response):
                return (response.url.endswith("/api/workspace") and response.request.method == "POST"
                        and response.request.post_data_json.get("op") == "unfinishedWrites")

            # The dialog checks for the next operation. Let that answer arrive before navigating away.
            with page.expect_response(checked) as after:
                page.get_by_role("button", name="Вернуть прежние файлы").click()
            self.assertEqual(after.value.json()["writes"], [])
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(file.read_bytes(), old)
            with page.expect_response(checked) as answer:
                page.reload()
            self.assertEqual(answer.value.json()["writes"], [])
            expect(page.locator("#wsDialog")).to_be_hidden()

    def test_deleted_object_from_its_history(self):
        self.commit("Начало")
        text = (self.root / "Configuration.xml").read_text("utf-8-sig")
        (self.root / f"Catalogs/{CATALOG}.xml").unlink()
        write(self.root, "Configuration.xml", text.replace(f"<Catalog>{CATALOG}</Catalog>", ""))
        self.commit("Удаление")
        with self.panel() as page:
            page.evaluate("path => gitTools.showHistory('main', path)", f"Catalogs/{CATALOG}.xml")
            expect(self.subjects(page)).to_have_text(["Удаление", "Начало"])
            # The deleting commit has no object, the version comes from its parent.
            self.choose(page, "Удаление")
            page.click('#gitCommitInfo [data-restore="filter"]')
            expect(page.locator("#gitRestoreFile option")).to_contain_text(["Добавить: описание", "строка в составе"])
            page.click("#gitRestoreApply")
            expect(page.locator("#gitRestoreText")).to_contain_text("Восстановлено")
            self.assertIn(f"<Catalog>{CATALOG}</Catalog>", (self.root / "Configuration.xml").read_text("utf-8-sig"))
            self.assertTrue((self.root / f"Catalogs/{CATALOG}.xml").is_file())

    def test_changes_made_outside(self):
        with self.panel() as page:
            status = page.locator("#gitHistoryStatus")
            expect(status).to_have_text("Коммитов ещё нет")
            first = self.commit("Начало")
            expect(self.subjects(page)).to_have_text(["Начало"])
            self.choose(page, "Начало")
            self.commit("Вторая")
            expect(self.subjects(page)).to_have_text(["Вторая", "Начало"])
            expect(page.locator("#gitCommitInfo h3")).to_have_text("Начало")
            self.git("branch", "feature")
            expect(page.locator('[data-ref="refs/heads/feature"]')).to_be_visible()
            self.git("checkout", "-q", "--detach", first)
            expect(page.locator('[data-ref="HEAD"]')).to_contain_text(first[:8])
            expect(page.locator("#gitCommits [data-hash]").last.locator(".gitLabel")).to_have_text("HEAD")

    def test_long_history_loads_while_scrolling(self):
        def commit(i, subject, branch="main", more=""):
            return (f"commit refs/heads/{branch}\nmark :{i + 1}\ncommitter A <a@b> {1700000000 + i} +0000\n"
                    f"data <<END\n{subject}\nEND\n{more}\n")
        # The page ends at the row 399. It is a merge, both its lines go on at the next page.
        stream = "".join(commit(i, f"Правка {i}", more="merge :1001\n" if i == 300 else "") +
                         (commit(1000, "Ветка", "side", "from :291\n") if i == 290 else "") for i in range(700))
        self.git("fast-import", "--quiet", input=stream.encode())
        with self.panel() as page:
            rows = page.locator("#gitCommits [data-hash]")
            expect(rows.first).to_contain_text("Правка 699")
            self.assertLess(rows.count(), 60)
            page.wait_for_function("""() => {
                const list = $("gitCommits");
                list.scrollTop = list.scrollHeight;
                return list.textContent.includes("Правка 0");
            }""")
            self.assertLess(rows.count(), 60)
            expect(page.locator("#gitHistoryStatus")).to_have_text("Всего 701")
            page.evaluate("$('gitCommits').scrollTop = 399 * 24 - 100")
            expect(page.locator("#gitCommit399")).to_contain_text("Правка 300")
            below, above = page.evaluate("""() => [[399, "24"], [400, "0"]].map(([row, edge]) =>
                [...document.querySelectorAll("#gitCommit" + row + " path")].map(e => /^M(\\S+) ([\\d.]+)/.exec(e.getAttribute("d")))
                    .filter(found => found[2] === edge).map(found => found[1]).sort())""")
            self.assertEqual(len(below), 2)
            self.assertEqual(below, above)
            # The line has no break at the borders of the pages: only its two ends are half as long.
            page.evaluate("$('gitCommits').scrollTop = 500 * 24 - 100")
            expect(rows.filter(has_text="Правка 199")).to_have_count(1)
            self.assertEqual(rows.evaluate_all("list => list.map(e => e.querySelectorAll('path').length)"), [2] * rows.count())

    def test_outside_change_keeps_a_far_place(self):
        stream = "".join(f"commit refs/heads/main\ncommitter A <a@b> {1700000000 + i} +0000\ndata <<END\nПравка {i}\nEND\n\n"
                         for i in range(2600))
        self.git("fast-import", "--quiet", input=stream.encode())
        with self.panel() as page:
            page.wait_for_function("""() => {
                const list = $("gitCommits");
                list.scrollTop = list.scrollHeight;
                return list.textContent.includes("Правка 0");
            }""")
            place = page.evaluate("$('gitCommits').scrollTop = 2400 * 24")
            with page.expect_response(lambda answer: "git-history" in answer.url and
                                      {"skip": 2000, "limit": 2000}.items() <= answer.request.post_data_json.items()):
                self.git("branch", "later")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("$('gitCommits').scrollTop"), place)
            expect(page.locator("#gitCommit2402")).to_contain_text("Правка 197")

    def test_branches_that_do_not_fit(self):
        self.commit("Начало")
        for i in range(9):
            self.git("checkout", "-qb", f"b{i}", "main")
            self.commit(f"Ветка {i}")
        with self.panel(width=900) as page:
            expect(page.locator("#gitHistoryPanes.narrow")).to_have_count(1)
            page.wait_for_function("document.querySelectorAll('#gitCommits [data-hash]').length === 10")
            rows = page.locator("#gitCommits svg").evaluate_all("""list => list.map(e => ({
                lines: [...e.querySelectorAll("path:not(.gitBeyond)")].map(p => p.getAttribute("d")).filter(d => / 0V/.test(d)),
                circle: !!e.querySelector("circle"), arrow: !!e.querySelector(".gitBeyond"),
            }))""")
            for number, row in enumerate(rows[:9]):
                # Every straight line has its own column.
                self.assertEqual(len(row["lines"]), min(number, 6))
                self.assertEqual(len(set(row["lines"])), len(row["lines"]))
                self.assertEqual((row["circle"], row["arrow"]), (number < 6, number >= 6))
            self.assertTrue(rows[9]["circle"])

    def hold(self, page, op):
        """The answers to this operation wait until the test lets them go."""
        held = []
        page.route("**/api/git-history", lambda route: held.append(route)
                   if route.request.post_data_json["op"] == op else route.continue_())
        return held

    def wait(self, page, held):
        for _ in range(200):
            if held:
                return held.pop()
            page.wait_for_timeout(50)
        self.fail("No request")

    def test_old_composition_does_not_open(self):
        self.history()
        with self.panel() as page:
            self.choose(page, "Скидки в товарах")
            item = self.item(page, CATALOG)
            expect(item).to_have_count(1)
            held = self.hold(page, "commit")
            page.locator("#gitCommits [data-hash]").filter(has_text="Правка").click()
            answer = self.wait(page, held)
            box = item.bounding_box()
            page.mouse.click(box["x"] + 30, box["y"] + 5)
            expect(page.locator("#gitPair")).to_be_hidden()
            answer.continue_()
            self.item(page, "ОбщегоНазначения").click()
            expect(page.locator("#gitPairTitle")).to_contain_text("ОбщегоНазначения")

    def test_removed_project(self):
        self.history()
        with self.panel() as page:
            held = self.hold(page, "commit")
            page.locator("#gitCommits [data-hash]").first.click()
            self.wait(page, held)
            page.evaluate("async () => { await projects.post({op: 'detach', id: 'main'}); $('wsRefresh').click(); }")
            expect(page.locator("#gitHistoryStatus")).to_have_text("Откройте проект 1С")
            expect(page.locator("#gitCommits [data-hash]")).to_have_count(0)
            expect(page.locator(".gitDetailsHint")).to_be_visible()
            self.assertEqual(page.evaluate("gitHistory.watched()"), "")

    def test_focus_stays_in_a_long_composition(self):
        for i in range(60):
            write(self.root, f"Roles/Роль{i:02}.xml", "1")
        self.commit("Роли")
        with self.panel() as page:
            self.choose(page, "Роли")
            page.click('#gitCommitInfo [data-files="1"]')
            page.locator("#gitComposition [data-row]").first.focus()
            # A row has other buttons as well.
            row = 0
            while row < 40:
                page.keyboard.press("Tab")
                page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
                following = page.evaluate("Number(Object.values(document.activeElement.dataset)[0])")
                self.assertIn(following, (row, row + 1))
                row = following

    def test_commit_without_its_parent_has_no_patch(self):
        self.commit("Начало")
        last = self.commit("Вторая")
        (self.root / ".git/shallow").write_text(last + "\n", encoding="ascii")
        with self.panel() as page:
            self.choose(page, "Вторая")
            expect(page.locator("#gitCommitInfo")).to_contain_text("Копия репозитория неполная")
            expect(page.locator("#gitCommitInfo [data-patch]")).to_have_count(0)

    def test_perspective_waits_for_layout(self):
        self.commit("Первый коммит")
        with self.session() as page:
            with page.expect_response(lambda r: r.url.endswith("/api/layout") and r.request.method == "POST"):
                page.click("#linkWithEditor")
            # Hold only the layout read. Do not change request interception during grammar downloads.
            held = []
            with self.polled(page, "**/api/layout?*", held.append):
                page.reload()
                page.wait_for_function("() => projects.nodes.length")
                git = page.locator("#perspective button[value=git]")
                expect(git).to_be_disabled()
                # The editor starts independently, but Git must still wait for the saved layout.
                page.wait_for_function("() => editorReady.then(() => true)")
                expect(git).to_be_disabled()
                held[0].continue_()
                expect(page.locator("#linkWithEditor")).to_have_attribute("aria-pressed", "true")
            git.click()
            expect(git).to_have_attribute("aria-pressed", "true")
            expect(self.subjects(page)).to_have_text(["Первый коммит"])

    def test_date_without_russian_locale(self):
        self.commit("Первый коммит")
        with self.session() as page:
            # Electron without Russian locale data falls back to English.
            page.add_init_script("""const Formatter = Intl.DateTimeFormat;
                Intl.DateTimeFormat = class extends Formatter {
                    constructor(locale, options) { super("en-US", options); }
                };""")
            page.reload()
            page.wait_for_function("() => projects.nodes.length")
            page.click("#perspective button[value=git]")
            expected = page.evaluate("""() => {
                const d = new Date("2026-12-01T03:00:00Z");
                return d.toLocaleDateString("ru-RU") + " " + d.toTimeString().slice(0, 5);
            }""")
            expect(page.locator(".gitDate")).to_have_text(expected)
            self.choose(page, "Первый коммит")
            expect(page.locator("#gitCommitInfo")).to_contain_text(expected)
            since = page.locator("#gitSinceText")
            expect(since).to_have_attribute("placeholder", "дд.мм.гггг")
            since.fill("31.02.2026")
            self.assertFalse(since.evaluate("e => e.validity.valid"))
            since.fill("01.01.2027")
            expect(self.subjects(page)).to_have_count(0)
            page.fill("#gitSince", "2026-01-01")
            expect(since).to_have_value("01.01.2026")
            expect(self.subjects(page)).to_have_text(["Первый коммит"])
            page.click("#gitResetFilter")
            expect(since).to_have_value("")

    def test_no_repository(self):
        (self.root / ".git").rename(self.folder / "git")
        with self.panel() as page:
            expect(page.locator("#gitHistoryStatus")).to_have_text("Проект ещё не подключён к Git")

            self.git("init", "-q", "-b", "main")
            self.commit("Первый коммит")
            page.click("#gitRefresh")
            expect(page.locator("#gitConnect")).to_be_hidden()
            expect(self.subjects(page)).to_have_text(["Первый коммит"])

    def pick_remote(self, page, selector):
        folder = str(self.folder / "Мой репозиторий")
        page.evaluate("path => { window.oneCChooseFolder = async () => path; }", folder)
        page.click(selector + " + [data-browse=folder]")
        expect(page.locator(selector)).to_have_value(folder)
        expect(page.locator(selector)).to_be_focused()

    def test_unsaved_tab_named_before_connecting(self):
        (self.root / ".git").rename(self.folder / "git")
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("editor.setValue('// draft')")
            title = page.evaluate("active.title")
            page.click("#perspective button[value=git]")
            page.click("#gitConnect")
            page.click("#gitNewRepo")
            page.fill("#wsNewGitRoot", str(self.folder / "new"))
            self.pick_remote(page, "#wsNewGitOrigin")
            page.click("#wsApply")
            self.pick_remote(page, "#wsGitOrigin")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text(f'"{title}"')

    def test_narrow_panel(self):
        self.history()
        with self.panel(width=900) as page:
            self.choose(page, "Правка <b>модуля</b>")
            self.item(page, "ОбщегоНазначения").click()
            expect(page.locator("#gitPairEditor")).to_contain_text("Правка")
            expect(page.locator("#gitBranches")).to_be_hidden()
            page.click("#gitBranchesToggle")
            expect(page.locator("#gitBranches")).to_be_visible()
            boxes = page.locator("#gitHistoryPanes > div").evaluate_all("list => list.map(e => e.getBoundingClientRect().toJSON())")
            for above, below in zip(boxes, boxes[1:]):
                self.assertLessEqual(above["bottom"], below["top"])
                self.assertEqual(above["left"], below["left"])


# The tests of the base class run in their own file.
del Tree

if __name__ == "__main__":
    unittest.main()
