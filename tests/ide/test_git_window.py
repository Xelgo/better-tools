"""The comparison of Git: a wrong path, names for the path field and the list of the history."""

from contextlib import contextmanager
from datetime import datetime, timezone
import subprocess
import unittest

from test_module_panel import Browser, COMMON, MANAGER, expect

SUBJECT = "Очень длинное сообщение коммита " * 10
MOMENT = int(datetime(2026, 12, 25, 12, tzinfo=timezone.utc).timestamp() * 1000)
# The list and the changes come from the Git module of the desktop, which tests do not build.
SNAPSHOT = dict(
    summary=dict(repoRoot="/repo", branchName="main", ahead=0, behind=0, trackingBranchName=""),
    branches=[dict(name="main", isCurrent=True)], refs=[], remotes=[], stashes=[], stagedChanges=[],
    unstagedChanges=[],
    commits=[dict(hash="a" * 40, subject=SUBJECT, authorName="Автор", authoredAtMs=MOMENT)])


class GitWindow(Browser):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "Начало")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True)

    @contextmanager
    def window(self):
        """The Git perspective and the operations that it has asked for."""
        asked = []

        def answer(route):
            asked.append(route.request.post_data_json["op"])
            if asked[-1] == "status":
                route.fulfill(json=SNAPSHOT)
            else:
                route.continue_()

        with self.session() as page:
            page.route("**/api/git", answer)
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            page.click("#perspective button[value=git]")
            expect(page.locator("#gitCommits button")).to_have_count(1)
            page.click("#gitDiffTab")
            yield page, asked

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
            expect(result).to_have_text("Нет различий")
            compare(COMMON, "file", COMMON)
            expect(result).to_have_text("Нет различий")
            with (self.root / COMMON).open("a", encoding="utf-8") as file:
                file.write("\n// правка\n")
            compare(COMMON)
            expect(result).to_contain_text("+// правка")
            # A removed file exists in the other side of the comparison.
            (self.root / MANAGER).rename(self.folder / "removed.bsl")
            compare(MANAGER)
            expect(result).to_contain_text("deleted file")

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
            row = page.locator("#gitCommits button")
            expect(row.locator("small")).to_have_text("25.12.2026 · Автор")
            for width, dark in ((1500, False), (800, True)):
                with self.subTest(width=width):
                    page.set_viewport_size(dict(width=width, height=900))
                    page.evaluate("dark => document.body.classList.toggle('dark', dark)", dark)
                    look = row.evaluate("""e => {
                        const [text, meta] = e.querySelectorAll("span, small");
                        return {
                            oneLine: e.getBoundingClientRect().height < 40,
                            cut: getComputedStyle(text).textOverflow === "ellipsis" && text.scrollWidth > text.clientWidth,
                            beside: meta.getBoundingClientRect().left >= text.getBoundingClientRect().right,
                            inside: meta.getBoundingClientRect().right <= e.getBoundingClientRect().right,
                            muted: getComputedStyle(meta).color !== getComputedStyle(text).color,
                        };
                    }""")
                    self.assertEqual(look, dict.fromkeys(look, True))


if __name__ == "__main__":
    unittest.main()
