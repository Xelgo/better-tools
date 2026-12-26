"""History actions through the same adapter as POST /api/git, in a disposable repository."""

import os
from pathlib import Path

from test_git_history import Repository, git, git_workspace, write
from test_git_window import Browser, SNAPSHOT, expect


def configure(repo):
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")


class Operations(Repository):
    def setUp(self):
        super().setUp()
        self.workspace.busy = lambda: False
        self.workspace.runtime = self.folder / "workspace" / ".metadata" / "BetterTools"
        configure(self.repo)
        self.base = self.commit("Начало")
        self.file = self.root / "note.txt"

    def call(self, op, **data):
        return git_workspace.execute(self.workspace, dict(project="main", op=op, confirm=True, **data))

    def action(self, action, target=None, ref="", **data):
        args = dict(hash=target or self.base, ref=ref)
        if "token" not in data:
            data["token"] = self.call("historyOptions", **args)["token"]
        return self.call("historyAction", action=action, **args, **data)

    def change(self, text):
        self.file.write_text(text + "\n", encoding="utf8")
        return self.commit(text)

    def test_names_and_merged_refs(self):
        head = self.change("Файл")
        for action in ("branch", "tag"):
            for name in ("--help", "a..b", "@{-1}"):
                with self.assertRaises(ValueError):
                    self.action(action, name=name)
            self.action(action, name="первая")
            with self.assertRaises(ValueError):
                self.action(action, name="первая")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.action("switch", ref="refs/heads/первая")
        self.assertFalse(self.file.exists())
        with self.assertRaises(ValueError):
            self.action("delete", ref="refs/heads/первая")
        with self.assertRaises(ValueError):
            self.action("delete", head, "refs/heads/main")
        git(self.repo, "tag", "future", head)
        with self.assertRaises(ValueError):
            self.action("delete", head, "refs/tags/future")
        self.action("switch", head, "refs/heads/main")
        self.action("delete", ref="refs/tags/первая")
        self.action("delete", ref="refs/heads/первая")
        self.assertEqual(git(self.repo, "tag"), "future")
        self.assertEqual(git(self.repo, "branch", "--list"), "* main")

    def test_stale_and_dirty(self):
        git(self.repo, "branch", "next")
        target = dict(hash=self.base, ref="refs/heads/next")
        token = self.call("historyOptions", **target)["token"]
        self.change("Другой")
        with self.assertRaises(ValueError):
            self.action("switch", ref=target["ref"], token=token)
        with self.assertRaises(ValueError):
            self.action("switch", git(self.repo, "rev-parse", "HEAD"), target["ref"])
        for value in ("HEAD", "--help", self.base[:8], "a" * 40):
            with self.assertRaises(ValueError):
                self.action("tag", value, name="bad")
        write(self.repo, "sibling/outside", "Keep")
        for action in ("switch", "branch", "delete", "tag", "revert"):
            with self.assertRaises(ValueError):
                self.action(action, ref=target["ref"], name="bad")
        with self.assertRaises(ValueError):
            self.call("stash", message="Outside")
        self.assertTrue((self.repo / "sibling/outside").exists())
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")

    def test_pick_revert_and_merge_refusal(self):
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Другая ветка")
        git(self.repo, "switch", "-q", "main")
        with self.assertRaises(ValueError):
            self.action("revert", other)
        self.action("pick", other)
        picked = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(self.file.read_text(encoding="utf8"), "Другая ветка\n")
        with self.assertRaises(ValueError):
            self.action("pick", picked)
        self.action("revert", picked)
        self.assertFalse(self.file.exists())
        git(self.repo, "switch", "-q", "topic")
        write(self.root, "another.txt", "new")
        self.commit("Дополнение")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-s", "ours", "topic", "-m", "Слияние")
        with self.assertRaises(ValueError):
            self.action("revert", git(self.repo, "rev-parse", "HEAD"))

    def test_ignored_file_and_detached_head(self):
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Из ветки")
        git(self.repo, "switch", "-q", "main")
        write(self.repo, ".git/info/exclude", "note.txt\n")
        self.file.write_text("keep")
        for action in ("switch", "pick"):
            with self.assertRaises(ValueError):
                self.action(action, other, "refs/heads/topic")
            self.assertEqual(self.file.read_text(), "keep")
        git(self.repo, "switch", "--detach", "-q", self.base)
        with self.assertRaises(ValueError):
            self.action("amend", message="Изменить")
        with self.assertRaises(ValueError):
            self.action("revert")

    def test_confirmation_and_worktree(self):
        with self.assertRaises(ValueError):
            git_workspace.execute(self.workspace, dict(project="main", op="historyAction", action="branch"))
        git(self.repo, "worktree", "add", "-qb", "busy", str(self.folder / "busy"))
        for action in ("switch", "delete"):
            with self.assertRaises(ValueError):
                self.action(action, ref="refs/heads/busy")
        self.workspace.busy = lambda: True
        with self.assertRaises(ValueError):
            self.action("branch", name="new")
        self.assertFalse(git(self.repo, "branch", "--list", "new"))

    def test_no_operation_after_external_abort(self):
        self.change("Один")
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Два")
        git(self.repo, "switch", "-q", "main")
        self.change("Три")
        pending = self.action("pick", other)
        with self.assertRaises(ValueError):
            self.call("deleteBranch", branch="topic")
        git(self.repo, "cherry-pick", "--abort")
        with self.assertRaises(ValueError):
            self.finish("abortHistory", pending)
        self.action("tag", name="ready")

    def finish(self, op, result):
        self.call(op, pendingId=result["pending"]["id"])

    def test_conflict_abort_continue_and_error_recovery(self):
        first = self.change("Один")
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Два")
        git(self.repo, "switch", "-q", "main")
        head = self.change("Три")
        for op, target in (("pick", other), ("revert", first)):
            result = self.action(op, target)
            self.assertEqual(result["pending"]["path"], "note.txt")
            with self.assertRaises(ValueError):
                self.finish("finishHistory", result)
            with self.assertRaises(ValueError):
                self.action("branch", name="bad")
            self.finish("abortHistory", result)
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
            self.assertEqual(git(self.repo, "status", "--porcelain"), "")
            self.assertEqual(self.file.read_text(encoding="utf8"), "Три\n")
        result = self.action("pick", other)
        self.file.write_text("resolution")
        with self.assertRaises(ValueError):
            self.finish("abortHistory", result)
        self.assertEqual(self.file.read_text(), "resolution")
        self.call("theirs", path="note.txt")
        self.call("stage", paths=["note.txt"])
        self.finish("finishHistory", result)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "Два")
        self.assertFalse((self.repo / ".git/index.lock").exists())

    def test_amend_index_hooks_and_stale_data(self):
        self.file.write_text("one")
        with self.assertRaises(ValueError):
            self.action("amend", message="Нельзя")
        git(self.repo, "add", ".")
        token = self.call("historyOptions", hash=self.base)["token"]
        self.file.write_text("two")
        git(self.repo, "add", ".")
        with self.assertRaises(ValueError):
            self.action("amend", message="Старый индекс", token=token)
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_bytes(b"#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaises(ValueError):
            self.action("amend", message="Хук")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)
        self.assertFalse((self.repo / ".git/index.lock").exists())
        hook.write_bytes(b"#!/bin/sh\nexit 0\n")
        self.action("amend", message="Правка\n\nПодробности")
        self.assertEqual(git(self.repo, "show", "HEAD:cf/note.txt"), "two")
        self.assertEqual(git(self.repo, "log", "-1", "--format=%B"), "Правка\n\nПодробности")
        head = git(self.repo, "rev-parse", "HEAD")
        self.action("amend", head, message="Только текст")
        with self.assertRaises(ValueError):
            self.action("amend", head, message="Не последний")
        write(self.repo, "other/file", "Оставить")
        git(self.repo, "add", ".")
        with self.assertRaises(ValueError):
            self.action("amend", git(self.repo, "rev-parse", "HEAD"), message="Чужой файл")

    def test_fetch_tracking_and_live_remote_check(self):
        server = self.folder / "server"
        git(self.repo, "clone", "-q", ".", str(server))
        git(self.repo, "remote", "add", "origin", str(server))
        # Even before fetch the remote already contains this commit.
        with self.assertRaises(ValueError):
            self.action("amend", message="Опубликован")
        self.call("fetch", remote="origin")
        git(self.repo, "branch", "tracked", "--track", "origin/main")
        write(server, "remote.txt", "new")
        git(server, "add", ".")
        git(server, "commit", "-qm", "Сервер")
        self.call("fetch", remote="origin")
        tracked = next(r for r in self.ask("refs")["refs"] if r["name"] == "refs/heads/tracked")
        self.assertEqual(tracked["track"], "↑0 ↓1")
        self.assertTrue(self.call("historyOptions", hash=self.base)["reasons"]["amend"])
        head = self.change("Локальный")
        self.action("amend", head, message="Правка")
        git(self.repo, "remote", "set-url", "origin", str(self.folder / "missing"))
        with self.assertRaises(ValueError):
            self.action("amend", git(self.repo, "rev-parse", "HEAD"), message="Нет связи")

    def test_stash_message_and_conflict(self):
        self.change("Было")
        self.file.write_text("saved\n")
        write(self.root, "new.txt", "new")
        self.call("stash", message="До правки")
        saved = git(self.repo, "rev-parse", "stash")
        self.assertIn("До правки", git(self.repo, "stash", "list"))
        self.assertFalse((self.root / "new.txt").exists())
        with self.assertRaises(ValueError):
            self.call("stashDrop", ref="stash@{0}", stashHash=self.base)
        self.change("Сейчас")
        result = self.call("stashApply", ref="stash@{0}", stashHash=saved)
        self.finish("abortHistory", result)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        git(self.repo, "switch", "-qc", "old", "HEAD~1")
        self.call("stashApply", ref="stash@{0}", stashHash=saved)
        self.assertEqual(self.file.read_text(), "saved\n")
        with self.assertRaises(ValueError):
            self.call("stashApply", ref="stash@{0}", stashHash=saved)
        self.call("stashDrop", ref="stash@{0}", stashHash=saved)
        self.assertEqual(git(self.repo, "stash", "list"), "")

    def test_invalid_stash_and_empty_message(self):
        for op in ("stash", "stashApply", "stashDrop"):
            with self.assertRaises(ValueError):
                self.call(op, ref="HEAD")
        with self.assertRaises(ValueError):
            self.action("amend", message="  ")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)

    def test_abort_keeps_files_exposed_by_stashed_ignore_rules(self):
        ignore = self.root / ".gitignore"
        ignore.write_text("private.log\n")
        self.change("Первая")
        ignore.write_text("# changed\n")
        self.file.write_text("stash")
        self.call("stash", message="Изменить правила")
        self.change("Вторая")
        private = self.root / "private.log"
        private.write_text("keep")
        result = self.call("stashApply", ref="stash@{0}")
        self.assertIn("private.log", git(self.repo, "status", "--porcelain"))
        self.finish("abortHistory", result)
        self.assertEqual(private.read_text(), "keep")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")


class Menu(Browser):
    def test_conflict_window_and_abort(self):
        git(self.root, "init", "-qb", "main")
        configure(self.root)
        write(self.root, "note.txt", "one")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "База")
        git(self.root, "switch", "-qc", "topic")
        write(self.root, "note.txt", "two")
        git(self.root, "commit", "-qam", "Перенос")
        git(self.root, "switch", "-q", "main")
        write(self.root, "note.txt", "three")
        git(self.root, "commit", "-qam", "Моя правка")
        snapshot = dict(SNAPSHOT)

        def status(route):
            # Only the desktop status worker is missing in browser CI.
            op = route.request.post_data_json["op"]
            if op == "status":
                route.fulfill(json=snapshot)
            elif op in ("historyAction", "abortHistory"):
                response = route.fetch()
                pending = response.json().get("pending")
                change = dict(workspaceRelativePath="note.txt", isConflicted=True, added=0, removed=0)
                snapshot.update(pending=pending, unstagedChanges=[change] if pending else [])
                route.fulfill(response=response)
            else:
                route.continue_()

        with self.session() as page:
            page.route("**/api/git", status)
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            page.click("#perspective button[value=git]")
            expect(page.locator("#gitBranch")).to_be_enabled()
            page.locator('[data-ref="refs/heads/topic"]').click(button="right")
            page.locator("#wsMenu").get_by_text("Перенести в текущую ветку").click()
            page.click("#wsApply")
            expect(page.locator("#gitConflict")).to_be_visible()
            expect(page.locator("#gitContinue")).to_be_disabled()
            expect(page.locator("#gitAbort")).to_be_enabled()
            page.click("#gitAbort")
            page.click("dialog.question .yes")
            expect(page.locator("#gitPending")).to_be_hidden()
            expect(page.locator("#gitBranch")).to_be_enabled()
            self.assertEqual((self.root / "note.txt").read_text(encoding="utf-8-sig"), "three")
            self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_history_actions(self):
        git(self.root, "init", "-qb", "main")
        configure(self.root)
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "Начало работы")
        with self.session() as page:
            page.route("**/api/git", lambda route: route.fulfill(json=SNAPSHOT)
                       if route.request.post_data_json["op"] == "status" else route.continue_())
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            page.click("#perspective button[value=git]")
            expect(page.locator("#gitBranch")).to_be_enabled()
            row = page.locator("#gitCommits [data-hash]").first
            expect(page.locator('#gitAction option[value="stash"]')).to_be_disabled()
            row.click()
            expect(page.locator("#gitCommitInfo h3")).to_have_text("Начало работы")
            row.click(button="right")
            menu = page.locator("#wsMenu")
            expect(menu.get_by_text("Перенести в текущую ветку")).to_be_disabled()
            expect(menu.get_by_text("Изменить последний коммит…")).to_be_enabled()
            if os.getenv("GIT_OPS_SHOTS"):
                for theme in ("light", "dark"):
                    page.evaluate("dark => document.body.classList.toggle('dark', dark)", theme == "dark")
                    page.screenshot(path=Path(os.environ["GIT_OPS_SHOTS"]) / (theme + ".png"))
            menu.get_by_text("Создать ветку здесь…").click()
            page.fill("#gitNewName", "topic")
            page.click("#wsApply")
            branch = page.locator('[data-ref="refs/heads/topic"]')
            expect(branch).to_be_visible()
            expect(page.locator("#gitBranch")).to_be_enabled()
            branch.click(button="right")
            expect(menu.get_by_text("Перейти на ветку")).to_be_enabled()
            page.keyboard.press("Escape")
            page.evaluate("tabs.push({dirty:true})")
            try:
                row.click(button="right")
                expect(menu.get_by_text("Создать метку…")).to_be_disabled()
                expect(menu).to_contain_text("Сохраните")
            finally:
                page.evaluate("tabs.pop()")
