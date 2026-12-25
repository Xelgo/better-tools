"""Navigator marks on synthetic projects, with the system Git and without the desktop worker."""

import os
import subprocess
import sys
from unittest.mock import patch

from test_module_panel import CATALOG, COMMON, DOCUMENT, FORM, MANAGER, ROOT, Tree, descriptor, expect, write

sys.path.insert(0, str(ROOT / "ZCode/packages/desktop/one-c"))
import app
import git_workspace


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), "-c", "user.name=Test", "-c", "user.email=test",
                                    *args], text=True).strip()


def start(path):
    git(path, "init", "-q", "-b", "main")
    git(path, "add", ".")
    git(path, "commit", "-qm", "Начало")


class GitTree(Tree):
    def test_deleted_object_and_repository_above_workspace(self):
        # Keep the group in the tree, but remove the changed object itself.
        self.register(self.root, "<Catalog>Запасной</Catalog>")
        write(self.root, "Catalogs/Запасной.xml", descriptor("Catalog", "Запасной"))
        start(self.folder)
        (self.root / f"Catalogs/{CATALOG}.xml").rename(self.folder / "removed.xml")
        text = (self.root / "Configuration.xml").read_text("utf-8-sig")
        write(self.root, "Configuration.xml", text.replace(f"<Catalog>{CATALOG}</Catalog>", ""))
        lock = self.folder / ".git/index.lock"
        lock.touch()
        with self.session() as page:
            expect(self.row(page, "Справочники")).to_be_visible()
            expect(page.locator("#tree .gitBranch")).to_have_count(0)
            lock.rename(self.folder / "released")
            expect(page.locator("#tree .gitBranch")).to_have_text(f"[{self.folder.name} main]", timeout=15000)
            row = self.row(page, "Справочники")
            expect(row.locator(".gitChanged")).to_be_visible()
            if row.get_attribute("aria-expanded") == "false":
                row.locator(".arrow").click()
            expect(self.row(page, "Запасной")).to_be_visible()
            expect(self.row(page, "Запасной").locator(".gitChanged")).to_have_count(0)
            expect(self.row(page, CATALOG)).to_have_count(0)

    def test_branch_and_unopened_parents(self):
        start(self.root)
        module = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl"
        write(self.root, module, "// Правка")
        git(self.root, "add", module)
        (self.root / COMMON).rename(self.folder / "removed")
        with self.session() as page:
            root = page.locator("#tree .projectRow")
            expect(root.locator(".gitBranch")).to_have_text("[src main]", timeout=15000)
            self.assertIn(str(self.root.resolve()), root.get_attribute("title"))
            self.assertIn("Изменено файлов · 2", root.get_attribute("title"))
            expect(root.locator(".gitChanged")).to_have_text("src")
            expect(self.row(page, "Общие").locator(".gitChanged")).to_be_visible()
            expect(self.row(page, "Справочники").locator(".gitChanged")).to_have_count(0)
            for label in ("Документы", DOCUMENT, "Формы"):
                row = self.row(page, label)
                expect(row.locator(".gitChanged")).to_be_visible()
                if row.get_attribute("aria-expanded") == "false":
                    row.locator(".arrow").click()
            expect(self.row(page, FORM).locator(".gitChanged")).to_be_visible()
            git(self.root, "commit", "-qam", "Записать")
            expect(page.locator("#tree .gitChanged")).to_have_count(0, timeout=15000)
            branch = "topic/" + "long-" * 16 + "name"
            git(self.root, "checkout", "-qb", branch)
            badge = root.locator(".gitBranch")
            expect(badge).to_have_text(f"[src {branch}]", timeout=15000)
            self.assertIn(branch, root.get_attribute("title"))
            self.assertTrue(badge.evaluate("el => el.scrollWidth > el.clientWidth"))
            git(self.root, "checkout", "-q", "--detach")
            head = git(self.root, "rev-parse", "HEAD")
            expect(badge).to_have_text(f"[src {head[:7]}]", timeout=15000)
            write(self.root, MANAGER, "// Изменение без смены ветки")
            expect(self.row(page, "Справочники").locator(".gitChanged")).to_be_visible(timeout=15000)

    def test_palette(self):
        start(self.root)
        write(self.root, "Catalogs/Новый/Ext/Help/ru.html", "Справка")
        with self.session() as page:
            def settings():
                page.click("#ideSettings")
                page.click('[data-section="editor"]')

            def save():
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()

            mark = page.locator("#tree .projectRow .gitChanged")
            expect(mark).to_be_visible(timeout=15000)
            self.assertIn("›", mark.evaluate("el => getComputedStyle(el, '::before').content"))
            expect(mark).to_have_css("color", "rgb(136, 64, 0)")
            settings()
            field = page.locator('[data-editor-color="gitColors"]')
            field.fill("#123456")
            page.select_option("#wsEditorPalette", "dark")
            field.fill("#abcdef")
            save()
            expect(mark).to_have_css("color", "rgb(18, 52, 86)")
            page.reload()
            page.emulate_media(color_scheme="dark")
            expect(mark).to_have_css("color", "rgb(171, 205, 239)", timeout=15000)
            settings()
            page.uncheck("#wsGitColors")
            save()
            expect(page.locator("#tree .gitChanged")).to_have_count(0)
            expect(page.locator("#tree .gitBranch")).to_have_text("[src main]")
            settings()
            page.click("#resetEditorSettings")
            expect(page.locator("#wsGitColors")).to_be_checked()
            save()
            expect(mark).to_have_css("color", "rgb(255, 191, 115)")

    def test_shared_repository_and_other_worktrees(self):
        repo = self.folder / "repo"
        second = repo / "nested" / "second"
        self.root.rename(repo)
        write(second, "Configuration.xml", descriptor("Configuration", "Вторая"))
        start(repo)
        linked = self.folder / "linked"
        git(repo, "worktree", "add", "-qb", "topic", str(linked))
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение", properties=(
            "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>")))
        start(addon)
        git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(addon), "extension")
        git(repo, "commit", "-qm", "Расширение")
        write(repo, "DocumentNumerators/Номер.xml", "")
        write(repo, "Roles/Чтение/Ext/Rights.xml", "")
        write(repo, "Documents/Счёт/Templates/Печать/Ext/Template.bin", "")
        write(repo, ".BetterTools/local.json", "{}")
        write(second, "Configuration.xml", descriptor("Configuration", "Другая"))
        git(repo, "add", "nested")
        write(repo / "extension", "CommonModules/Новый/Ext/Module.bsl", "")
        area = self.folder.resolve() / "workspace"
        area.mkdir()
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.folder / "profile"), ONEC_NO_LSP="1"):
            workspace = app.Workspace(app.Dump(area))
            try:
                for path in (repo, second, linked, repo / "extension"):
                    kind = "extension" if path.name == "extension" else "configuration"
                    workspace.change(dict(op="project", revision=workspace.state["revision"], kind=kind, path=str(path)))
                view = workspace.view()
                body = dict(revision=view["revision"], roots=list(git_workspace.tree_stamps(workspace)))
                with patch.object(git_workspace, "run", wraps=git_workspace.run) as run:
                    result = git_workspace.navigator(workspace, body)
                    self.assertEqual(run.call_count, 3)
                    for call in run.call_args_list:
                        self.assertIn("--no-optional-locks", call.args[1])
                main, sub, work, extension = [result[p["id"]] for p in view["projects"]]
                self.assertEqual([main["count"], sub["count"], work["count"], extension["count"]], [3, 1, 0, 1])
                self.assertEqual(work["branch"], "topic")
                self.assertEqual(extension["folder"], "extension")
                self.assertEqual(sub["marks"], ["Configuration.xml"])
                self.assertTrue({"Document", "DocumentNumerator", "General", "Role", "Roles/Чтение.xml",
                                 "Documents/Счёт.xml", "Documents/Счёт/Template",
                                 "Documents/Счёт/Templates/Печать.xml"}.issubset(main["marks"]))
                lock = repo / ".git/index.lock"
                lock.touch()
                with patch.object(git_workspace, "run", side_effect=ValueError):
                    self.assertEqual(list(git_workspace.navigator(workspace, body).values()), [None, None])
                self.assertTrue(lock.exists())
            finally:
                workspace.close()
