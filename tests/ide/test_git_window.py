"""The comparison of Git: a wrong path, names for the path field and the list of the history."""

from contextlib import contextmanager
import os
import subprocess
import unittest

from test_module_panel import Browser, COMMON, MANAGER, expect, open_module, write
from clean_dump import dump

SUBJECT = "Очень длинное сообщение коммита " * 10
MOMENT = "2026-12-25T12:00:00Z"
# The changes come from the Git module of the desktop, which tests do not build.
SNAPSHOT = dict(
    summary=dict(repoRoot="/repo", branchName="main", ahead=0, behind=0, trackingBranchName=""),
    branches=[dict(name="main", isCurrent=True)], refs=[], remotes=[], stashes=[], stagedChanges=[],
    unstagedChanges=[],
    commits=[dict(hash="a" * 40, subject=SUBJECT, authorName="Автор", authoredAtMs=0)])


class GitWindow(Browser):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=Автор", "-c", "user.email=test@example.org", "commit", "-qm", SUBJECT)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True,
                       env=dict(os.environ, GIT_AUTHOR_DATE=MOMENT, GIT_COMMITTER_DATE=MOMENT))

    @contextmanager
    def window(self, **changes):
        """The Git perspective and the operations that it has asked for."""
        asked = []

        def answer(route):
            asked.append(route.request.post_data_json["op"])
            if asked[-1] == "status":
                route.fulfill(json={**SNAPSHOT, **changes})
            else:
                route.continue_()

        with self.session() as page:
            page.route("**/api/git", answer)
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            page.click("#perspective button[value=git]")
            expect(page.locator("#gitCommits [data-hash]")).to_have_count(1)
            page.click("#gitDiffTab")
            yield page, asked

    @staticmethod
    def diff_models(page):
        return page.evaluate("""() => {
            const {original, modified} = monaco.editor.getDiffEditors()[0].getModel();
            return [original, modified].map(m => [m.getLanguageId(), m.getLinesContent().join("\\n")]);
        }""")

    def test_metadata_property_removed(self):
        local = "<CommonModule>\n  <name>Расчеты</name>\n  <client>true</client>\n</CommonModule>"
        index = local.replace("  <client>", "  <server>true</server>\n  <client>")
        paths = ["CommonModules/Расчеты.xml", "CommonModules/Расчеты/Расчеты.mdo"]
        for path in paths:
            write(self.root, path, index)
            self.git("add", path)
            write(self.root, path, local)
        changes = [dict(workspaceRelativePath=path, y="M", added=0, removed=1) for path in paths]
        with self.window(unstagedChanges=changes) as (page, _):
            for path in paths:
                page.click(f'#gitWorking [data-path="{path}"]')
                expect(page.locator("#gitPreviewCount")).to_contain_text("1 из 1")
                expect(page.locator("#gitPreviewEditor .monaco-diff-editor.side-by-side")).to_be_visible()
                self.assertEqual(self.diff_models(page), [["xml", local], ["xml", index]])

    def test_module_index_and_worktree(self):
        def source(value):
            return f"Процедура Проверка()\n  А = {value};\n" + "// строка\n" * 60 + f"  Б = {value};\nКонецПроцедуры"

        write(self.root, COMMON, source(1))
        self.git("add", COMMON)
        self.git("-c", "user.name=user", "-c", "user.email=a@b.c", "commit", "--amend", "-qm", "base")
        write(self.root, COMMON, source(2))
        self.git("add", COMMON)
        write(self.root, COMMON, source(3))
        row = dict(workspaceRelativePath=COMMON, x="M", y="M", added=2, removed=2)
        with self.window(stagedChanges=[row], unstagedChanges=[row]) as (page, _):
            for side, value in (("Working", 3), ("Staged", 2)):
                page.click(f"#git{side} [data-path]")
                expect(page.locator("#gitPreviewLeft")).to_have_text("Рабочая копия" if value == 3 else "Индекс")
                expect(page.locator("#gitPreviewRight")).to_have_text("Индекс" if value == 3 else "HEAD")
                expect(page.locator("#gitPreviewEditor .monaco-diff-editor.side-by-side")).to_be_visible()
                expect(page.locator("#gitPreviewCount")).to_contain_text("1 из 2")
                self.assertEqual(self.diff_models(page), [["bsl", source(value)], ["bsl", source(value - 1)]])
                page.click("#gitPreviewNext")
                expect(page.locator("#gitPreviewCount")).to_contain_text("2 из 2")
                page.click("#gitPreviewPrev")
                expect(page.locator("#gitPreviewCount")).to_contain_text("1 из 2")
                expect(page.locator("#gitPatch")).to_be_hidden()

    def test_only_changed_methods(self):
        base = ("#Область Расчеты\nПроцедура Первая()\nКонецПроцедуры\n"
                "Функция Вторая()\n  Возврат 1;\nКонецФункции\n#КонецОбласти\n")
        write(self.root, COMMON, base)
        self.git("add", COMMON)
        self.git("-c", "user.name=user", "-c", "user.email=a@b.c", "commit", "-qm", "methods")
        write(self.root, COMMON, "// сдвиг\n" + base.replace("Возврат 1", "Возврат 2"))
        self.git("add", COMMON)
        with self.session() as page:
            open_module(page, COMMON)
            names = page.locator("#palette .method > span")
            page.click("#changedMethodsOnly")
            expect(names).to_have_text(["Расчеты", "Вторая"])
            page.fill("#filterProps", "Первая")
            expect(names).to_have_count(0)
            page.fill("#filterProps", "")
            page.locator("#palette .method").last.click()
            self.assertEqual(page.evaluate("editor.getPosition().lineNumber"), 5)
            page.evaluate("text => editor.setValue(text)", base + "Procedure Added()\nEndProcedure")
            expect(names).to_have_text(["Added"])
            page.evaluate("text => editor.setValue(text)", base)
            expect(page.locator("#palette")).to_contain_text("Нет изменённых методов")
            page.click("#changedMethodsOnly")
            expect(names).to_have_text(["Расчеты", "Первая", "Вторая"])

    def test_new_module_outside_workspace_and_first_commit(self):
        repo = self.folder / "repo"
        other = dump(repo / "configuration")
        text = "Процедура Первая()\nКонецПроцедуры"
        write(other, COMMON, text)

        def git(*args):
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=user", "-c", "user.email=a@b.c", *args], check=True)

        git("init", "-q")
        with self.session() as page:
            page.evaluate("""async path => {
                await projects.post({op:"project", path, kind:"configuration", label:"Внешний"});
                $("wsRefresh").click();
            }""", str(other))
            prefix = page.wait_for_function("() => projects.nodes.find(p => p.label === 'Внешний')?.project.prefix").json_value()
            open_module(page, prefix + COMMON)
            page.click("#changedMethodsOnly")
            expect(page.locator("#palette .method")).to_have_text("Первая1")
            page.route("**/api/git", lambda route: route.fulfill(json=SNAPSHOT)
                       if route.request.post_data_json["op"] == "status" else route.continue_())
            page.evaluate("gitTools.run('gitCompare')")
            expect(page.locator("#gitPreviewRight")).to_have_text("HEAD · нет файла")
            expect(page.locator("#gitPreviewEditor .original .view-lines")).to_contain_text("Первая")
            page.click("#perspective button[value=development]")
            git("add", "configuration/" + COMMON)
            git("commit", "-qm", "first")
            expect(page.locator("#palette")).to_contain_text("Нет изменённых методов", timeout=15000)
            self.assertFalse((other / ".metadata").exists())

    def test_wrong_path(self):
        with self.window() as (page, _):
            result = page.locator("#gitPatch")

            def compare(path, source="HEAD", other=None):
                page.select_option("#gitSource", source)
                page.fill("#gitPath", path)
                if other:
                    page.fill("#gitRef", other)
                page.click("#gitCompare")

            for source, other in (("HEAD", None), (":index", None), (":staged", None), ("file", COMMON)):
                with self.subTest(source=source):
                    compare("Расчеты", source, other)
                    expect(result).to_have_text("Файл не найден")
            compare(COMMON)
            expect(page.locator("#gitPreviewCount")).to_have_text("Нет различий")
            compare(COMMON, "file", COMMON)
            expect(page.locator("#gitPreviewCount")).to_have_text("Нет различий")
            with (self.root / COMMON).open("a", encoding="utf-8") as file:
                file.write("\n// правка\n")
            compare(COMMON)
            expect(page.locator("#gitPreviewEditor .original .view-lines")).to_contain_text("правка")
            # A removed file exists in the other side of the comparison.
            (self.root / MANAGER).rename(self.folder / "removed.bsl")
            compare(MANAGER)
            expect(page.locator("#gitPreviewLeft")).to_contain_text("нет файла")

    def test_disconnected_project_is_not_read(self):
        with self.window() as (page, _):
            read = []
            page.on("request", lambda request: read.append(request.url) if "git-history" in request.url else None)
            page.select_option("#gitAction", "disconnect")
            rows, note = page.locator("#gitCommits [data-hash]"), page.locator("#gitHistoryStatus")
            text = 'Git отключён. Нажмите "Обновить", чтобы подключить.'
            expect(rows).to_have_count(0)
            expect(note).to_have_text(text)
            self.assertEqual(page.evaluate("gitHistory.watched()"), "")
            page.click("#perspective button[value=development]")
            page.click("#perspective button[value=git]")
            page.fill("#gitAuthor", "Автор")
            page.wait_for_timeout(600)
            expect(note).to_have_text(text)
            self.assertEqual(read, [])
            page.click("#gitRefresh")
            expect(rows).to_have_count(1)

    def test_whole_patch(self):
        with self.window() as (page, _):
            page.locator("#gitCommits [data-hash]").click()
            page.click("#gitCommitInfo [data-patch]")
            expect(page.locator("#gitPatch")).to_contain_text("new file mode")

    def test_height_of_the_panel_is_kept(self):
        with self.session() as page:
            # The page saves the layout after the first change of it.
            page.evaluate("panelDock.rememberInspector(!panelDock.bslInspector())")
            for _ in range(300):
                layout = self.layout(page)
                if layout and "git" in layout.get("perspectives", {}):
                    break
                page.wait_for_timeout(50)
            # From now on only the test writes the layout, not the page.
            page.route("**/api/layout", lambda route: route.fulfill(json={"saved": True}))
            layout["perspectives"]["git"]["sizes"]["bottom"] = 230
            self.assertTrue(self.layout(page, **layout).ok)
        with self.session() as page:
            page.click("#perspective button[value=git]")
            height = page.locator("#gitHistory").evaluate(
                "e => e.closest('[data-dock-edge]').style.getPropertyValue('--size')")
            self.assertEqual(height, "230px")

    def test_comparison_covers_the_middle(self):
        shown = """() => [...document.querySelector("#middle > section").children]
            .filter(e => getComputedStyle(e).display !== "none").map(e => e.id)"""
        with self.window() as (page, _):
            self.assertEqual(page.evaluate(shown), ["tabBar", "gitDiff"])
            page.click("#perspective button[value=development]")
            expect(page.locator("#gitDiff")).to_be_hidden()
            self.assertIn("work", page.evaluate(shown))

    def test_names_for_the_path(self):
        with self.window() as (page, asked):
            names = page.locator("#gitPaths option")
            self.assertNotIn("files", asked)
            page.locator("#gitPath").press_sequentially("общегоназначения/ext")
            expect(names).to_have_text([COMMON])
            page.fill("#gitPath", "ManagerModule")
            expect(names.filter(has_text=MANAGER)).to_have_count(1)
            # The names are read once, not at every key.
            self.assertEqual(asked.count("files"), 1)

    def test_history_shows_date_and_author(self):
        with self.window() as (page, _):
            row = page.locator("#gitCommits [data-hash]")
            expect(row.locator(".gitAuthorName")).to_have_text("Автор")
            expect(row.locator(".gitDate")).to_contain_text("25.12.2026")
            # In a narrow panel the author and the date take the second line.
            for width, dark, wide in ((1500, False, True), (800, True, False)):
                with self.subTest(width=width):
                    page.set_viewport_size(dict(width=width, height=900))
                    page.evaluate("dark => document.body.classList.toggle('dark', dark)", dark)
                    expect(page.locator("#gitHistoryPanes.narrow")).to_have_count(0 if wide else 1)
                    look = row.evaluate("""(e, wide) => {
                        const [text, author, date] = [".gitSubject > span:last-child", ".gitAuthorName", ".gitDate"]
                            .map(name => e.querySelector(name));
                        const [a, b, c] = [text, author, date].map(part => part.getBoundingClientRect());
                        return {
                            height: e.getBoundingClientRect().height === (wide ? 24 : 40),
                            cut: getComputedStyle(text).textOverflow === "ellipsis" && text.scrollWidth > text.clientWidth,
                            placed: wide ? b.left >= a.right : b.top >= a.bottom - 1,
                            inOrder: c.left >= b.right,
                            inside: c.right <= e.getBoundingClientRect().right,
                            muted: getComputedStyle(author).color !== getComputedStyle(text).color,
                        };
                    }""", wide)
                    self.assertEqual(look, dict.fromkeys(look, True))


if __name__ == "__main__":
    unittest.main()
