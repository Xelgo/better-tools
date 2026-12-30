"""History actions through the same adapter as POST /api/git, in a disposable repository."""

import os
import subprocess
from pathlib import Path
from threading import Lock
from unittest.mock import patch

from test_git_history import Repository, git, git_workspace, write
from test_git_window import SNAPSHOT, Browser, expect


def configure(repo):
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")


def shots(page, name):
    if os.getenv("GIT_OPS_SHOTS"):
        for theme in ("light", "dark"):
            page.evaluate("dark => document.body.classList.toggle('dark', dark)", theme == "dark")
            page.screenshot(path=Path(os.environ["GIT_OPS_SHOTS"]) / (name + "-" + theme + ".png"))


class OperationsFixture(Repository):
    def setUp(self):
        super().setUp()
        self.workspace.busy = lambda: False
        self.workspace.writer = Lock()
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


class Operations(OperationsFixture):
    def test_empty_identity(self):
        for role in ("author", "committer"):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "имя и почту"):
                git_workspace.run(self.root, ["var", "GIT_AUTHOR_IDENT"], identities={role: ""})

    def test_project_template_commit(self):
        folder = self.repo / "new"
        folder.mkdir()
        project = dict(path=str(folder), kind="configuration", label="Шаблон")
        (folder / "template.xml").write_bytes(b"empty")
        self.file.write_bytes(b"unrelated")
        git(self.repo, "add", "cf/note.txt")
        staged = git(self.repo, "ls-files", "-s")
        with patch.dict(os.environ, GIT_AUTHOR_NAME=""):
            with self.assertRaises(ValueError):
                git_workspace.initialize_project(project, True)
        self.assertEqual(git(self.repo, "ls-files", "-s"), staged)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)
        result = git_workspace.initialize_project(project, True)
        self.assertFalse(result["created"])
        self.assertEqual(git(self.repo, "diff", "--name-only", self.base, result["commit"]), "new/template.xml")
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), self.file.relative_to(self.repo).as_posix())

    def ignored_topic(self, *names):
        git(self.repo, "switch", "-qc", "topic")
        for name in names:
            (self.root / name).write_bytes(b"topic")
        other = self.commit("Файлы в ветке")
        git(self.repo, "switch", "-q", "main")
        (self.repo / ".git/info/exclude").write_text("\n".join(names) + "\n")
        for name in names:
            (self.root / name).write_bytes(b"keep")
        return other

    def panel_switch(self):
        # The desktop worker is absent in CI. Run its switch command in the same project.
        run = git_workspace.run

        def switch(root, args, *data, **options):
            if options.get("worker"):
                run(root, ["switch", "--no-guess", "--", "topic"])
                return "{}"
            return run(root, args, *data, **options)

        with patch.object(git_workspace, "run", switch):
            self.call("switch", branch="topic")

    def test_panel_switch_keeps_ignored_file(self):
        self.ignored_topic("note.txt", "ConfigDumpInfo.xml")
        with self.file.open("rb"), self.assertRaisesRegex(ValueError, "Git может заменить.*cf/note.txt") as error:
            self.panel_switch()
        self.assertNotIn("ConfigDumpInfo.xml", str(error.exception))
        self.assertEqual(self.file.read_bytes(), b"keep")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        git(self.repo, "switch", "topic")
        self.assertEqual(self.file.read_bytes(), b"topic")

    def check_diverged(self, op):
        self.ignored_topic("note.txt")
        write(self.root, "local.txt", "local")
        head = self.commit("Своя правка")
        with self.assertRaisesRegex(ValueError, "cf/note.txt"):
            self.call(op, ref="topic")
        self.assertEqual(self.file.read_bytes(), b"keep")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        git(self.repo, op, "topic")
        self.assertEqual(self.file.read_bytes(), b"topic")

    def test_diverged_merge_keeps_ignored_file(self):
        self.check_diverged("merge")

    def test_diverged_rebase_keeps_ignored_file(self):
        self.check_diverged("rebase")

    def add_remote(self):
        server = str(self.folder / "server")
        git(self.repo, "clone", "--bare", "-q", ".", server)
        git(self.repo, "remote", "add", "origin", server)

    def test_pull_checks_fetched_files_before_fast_forward(self):
        other = self.ignored_topic("note.txt")
        self.add_remote()
        git(self.repo, "fetch", "origin", "main")
        with self.assertRaisesRegex(ValueError, "cf/note.txt"):
            self.call("pull", remote="origin", branch="topic")
        self.assertEqual(git(self.repo, "rev-parse", "FETCH_HEAD"), self.base)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)
        self.assertEqual(git(self.repo, "for-each-ref", "refs/worktree"), "")
        self.assertEqual(self.file.read_bytes(), b"keep")
        git(self.repo, "pull", "--ff-only", "origin", "topic")
        self.assertEqual(self.file.read_bytes(), b"topic")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other)

    def test_pull_uses_requested_branch_during_another_fetch(self):
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("topic")
        git(self.repo, "switch", "-q", "main")
        self.add_remote()
        run = git_workspace.run

        def concurrent_fetch(root, args, **options):
            result = run(root, args, **options)
            if args[0] == "fetch":
                git(self.repo, "fetch", "origin", "main")
            return result

        with patch.object(git_workspace, "run", concurrent_fetch):
            self.call("pull", remote="origin", branch="topic")
        self.assertEqual(git(self.repo, "rev-parse", "FETCH_HEAD"), self.base)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other)
        self.assertEqual(git(self.repo, "for-each-ref", "refs/worktree"), "")
        self.assertEqual(self.file.read_text(), "topic\n")
        git(self.repo, "switch", "-qc", "control", self.base)
        git(self.repo, "pull", "--ff-only", "origin", "topic")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other)

    def untrack_note(self):
        (self.repo / ".git/info/exclude").write_text("note.txt\n")
        git(self.repo, "restore", "--source=" + self.base, "--staged", "--", "cf/note.txt")
        self.file.write_bytes(b"keep")
        return self.commit("Оставить файл только на диске")

    def test_only_local_branch_stopped_tracking_file(self):
        self.change("tracked")
        git(self.repo, "branch", "old")
        self.add_remote()
        git(self.repo, "switch", "-qc", "topic")
        write(self.root, "other.txt", "new")
        other = self.commit("Другой файл")
        git(self.repo, "switch", "-q", "main")
        head = self.untrack_note()
        for op in ("pull", "merge", "rebase"):
            with self.subTest(op=op):
                if op == "pull":
                    git(self.repo, "pull", "--ff-only", "origin", "main")
                    self.call(op, remote="origin", branch="main")
                else:
                    git(self.repo, op, "old")
                    self.call(op, ref="old")
                self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
                self.assertEqual(self.file.read_bytes(), b"keep")
        git(self.repo, "switch", "-qc", "control")
        git(self.repo, "merge", "--no-edit", "topic")
        self.assertEqual(self.file.read_bytes(), b"keep")
        git(self.repo, "switch", "-q", "main")
        self.call("merge", ref="topic")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^2"), other)
        self.assertEqual(self.file.read_bytes(), b"keep")

    def test_merge_when_both_branches_stopped_tracking_file(self):
        self.change("tracked")
        git(self.repo, "switch", "-qc", "topic")
        write(self.root, "other.txt", "new")
        self.untrack_note()
        git(self.repo, "switch", "-q", "main")
        self.untrack_note()
        for op, args in (("merge", ("--no-edit",)), ("rebase", ())):
            with self.subTest(op=op):
                git(self.repo, "switch", "-qC", "control", "main")
                git(self.repo, op, *args, "topic")
                self.assertEqual(self.file.read_bytes(), b"keep")
                git(self.repo, "switch", "-qC", "checked", "main")
                self.call(op, ref="topic")
                self.assertEqual(self.file.read_bytes(), b"keep")

    def test_ignored_folder_with_its_own_repository(self):
        git(self.repo, "switch", "-qc", "topic")
        write(self.root, "build/x", "topic")
        other = self.commit("Файл в папке")
        git(self.repo, "switch", "-q", "main")
        (self.repo / ".git/info/exclude").write_text("build/\n")
        write(self.root, "build/x", "keep")
        git(self.root / "build", "init", "-q")
        git(self.repo, "config", "core.ignorecase", "false")
        for op in ("merge", "rebase"):
            with self.assertRaisesRegex(ValueError, "cf/build"):
                self.call(op, ref="topic")
        with self.assertRaisesRegex(ValueError, "cf/build"):
            self.action("switch", other, "refs/heads/topic")
        self.assertEqual((self.root / "build/x").read_text(encoding="utf-8-sig"), "keep")

    def test_rebase_checks_file_only_in_intermediate_commit(self):
        git(self.repo, "switch", "-qc", "topic")
        write(self.root, "other.txt", "new")
        self.commit("Новая база")
        git(self.repo, "switch", "-q", "main")
        self.change("tracked")
        head = self.untrack_note()
        git(self.repo, "switch", "-qc", "control")
        git(self.repo, "rebase", "topic")
        self.assertFalse(self.file.exists())
        git(self.repo, "switch", "-q", "main")
        self.file.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "cf/note.txt"):
            self.call("rebase", ref="topic")
        self.assertEqual(self.file.read_bytes(), b"keep")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_tracked_project_settings_can_change(self):
        settings = self.root / ".BetterTools" / "x.json"
        settings.parent.mkdir()
        settings.write_bytes(b"{}")
        before = self.commit("Настройки")
        git(self.repo, "switch", "-qc", "topic")
        settings.write_bytes(b'{"new":true}')
        after = self.commit("Новые настройки")
        git(self.repo, "switch", "-q", "main")
        self.add_remote()
        for op in ("switch", "merge", "rebase", "pull"):
            with self.subTest(op=op):
                git(self.repo, "switch", "-qc", "control-" + op, before)
                if op == "pull":
                    git(self.repo, "pull", "--ff-only", "origin", "topic")
                else:
                    git(self.repo, op, "topic")
                self.assertEqual(git(self.repo, "rev-parse", "HEAD"), after)
                self.assertEqual(settings.read_bytes(), b'{"new":true}')
                git(self.repo, "switch", "-qc", "check-" + op, before)
                if op == "switch":
                    self.panel_switch()
                elif op == "pull":
                    self.call(op, remote="origin", branch="topic")
                else:
                    self.call(op, ref="topic")
                self.assertEqual(git(self.repo, "rev-parse", "HEAD"), after)
                self.assertEqual(settings.read_bytes(), b'{"new":true}')
                self.assertEqual(git(self.repo, "show", "main:cf/.BetterTools/x.json"), "{}")

    def test_switch_back_to_submodule_keeps_local_files(self):
        source = str(self.folder / "source")
        git(self.repo, "clone", "-q", ".", source)
        git(self.repo, "switch", "-qc", "topic")
        git(self.repo, "submodule", "add", "-q", source, "lib")
        other = self.commit("Подмодуль")
        local = self.repo / "lib" / "local.txt"
        local.write_bytes(b"keep")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "switch", "-q", "topic")
        self.assertEqual(local.read_bytes(), b"keep")
        git(self.repo, "switch", "-q", "main")
        self.panel_switch()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other)
        self.assertEqual(local.read_bytes(), b"keep")

    def test_switch_checks_ignored_file_in_place_of_directory(self):
        git(self.repo, "switch", "-qc", "topic")
        write(self.root, ".BetterTools/x", "topic")
        self.commit("Каталог настроек")
        git(self.repo, "switch", "-q", "main")
        (self.repo / ".git/info/exclude").write_text(".BetterTools\n")
        local = self.root / ".BetterTools"
        local.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, r"cf/\.BetterTools"):
            self.panel_switch()
        self.assertEqual(local.read_bytes(), b"keep")
        git(self.repo, "switch", "topic")
        self.assertTrue((local / "x").is_file())
        git(self.repo, "switch", "main")
        local.mkdir()
        (local / "x").write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, r"cf/\.BetterTools/x"):
            self.panel_switch()
        self.assertEqual((local / "x").read_bytes(), b"keep")
        git(self.repo, "switch", "topic")
        self.assertEqual((local / "x").read_text(encoding="utf-8-sig"), "topic")

    def test_switch_to_branch_tracking_dump_indexes(self):
        names = ("ConfigDumpInfo.xml", "DumpFilesIndex.txt")
        other = self.ignored_topic(*names)
        self.workspace.runtime = self.root / ".metadata/BetterTools"
        self.panel_switch()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), other)
        git(self.repo, "switch", "-q", "main")
        for name in names:
            (self.root / name).write_bytes(b"keep")
        self.action("switch", other, "refs/heads/topic")
        for name in names:
            self.assertEqual((self.root / name).read_bytes(), b"topic")

    def test_untracked_file_and_ignored_descendant(self):
        directory = self.root / "foo"
        write(directory, "a", "tracked")
        folder_commit = self.commit("Каталог")
        git(self.repo, "switch", "-qc", "topic")
        directory.rename(self.folder / "original")
        directory.write_text("file")
        other = self.commit("Файл вместо папки")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "restore", "--source=topic", "--staged", "--worktree", "--", "cf/foo")
        git(self.repo, "stash", "push")
        # Reverting a file-to-directory change would do the same replacement.
        git(self.repo, "switch", "-qc", "reverse", other)
        git(self.repo, "restore", "--source=" + folder_commit, "--staged", "--worktree", "--", "cf/foo")
        reverse = self.commit("Папка вместо файла")
        private = directory / "bar.log"
        private.write_bytes(b"keep")
        for ignored in (True, False):
            if ignored:
                (self.repo / ".git/info/exclude").write_text("*.log\n")
            else:
                (self.repo / ".git/info/exclude").write_text("")
            for action in ("revert", "stashApply"):
                with self.assertRaisesRegex(ValueError, "cf/foo/bar.log"):
                    if action == "revert":
                        self.action("revert", reverse)
                    else:
                        self.call("stashApply", ref="stash@{0}")
                self.assertEqual(private.read_bytes(), b"keep")
        git(self.repo, "switch", "-q", "main")
        (self.repo / ".git/info/exclude").write_text("*.log\n")
        with self.assertRaisesRegex(ValueError, "cf/foo/bar.log"):
            self.action("pick", other)
        self.assertEqual(private.read_bytes(), b"keep")

    def test_bad_signature_leaves_no_changes(self):
        first = self.change("Свой")
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Чужой")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "config", "commit.gpgsign", "true")
        git(self.repo, "config", "gpg.program", "missing-gpg-for-test")
        before = git(self.repo, "worktree", "list", "--porcelain")
        for action, target in (("revert", first), ("pick", other), ("amend", first)):
            with self.assertRaisesRegex(ValueError, "gpg|sign"):
                self.action(action, target, message="Подпись")
            self.assertEqual(git(self.repo, "status", "--porcelain"), "")
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), first)
            self.assertEqual(self.file.read_text(encoding="utf8"), "Свой\n")
            self.assertEqual(git(self.repo, "worktree", "list", "--porcelain"), before)
            self.assertFalse((self.repo / ".git/CHERRY_PICK_HEAD").exists())

    def test_empty_pick_reports_cause(self):
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Здесь")
        git(self.repo, "switch", "-q", "main")
        self.file.write_text("Здесь\n", encoding="utf8")
        head = self.commit("Уже есть")
        with self.assertRaisesRegex(ValueError, "empty|nothing to commit"):
            self.action("pick", other)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_sparse_trial_and_relative_hook(self):
        run = git_workspace.run
        config = self.repo / ".git/config"
        before = config.read_bytes()
        self.file.write_text("staged")
        git(self.repo, "add", ".")

        def inspect(root, args, **kwargs):
            if "--amend" in args:
                trial = Path(args[3])
                self.assertTrue(trial.is_relative_to(self.workspace.runtime))
                self.assertFalse((trial / "cf/Configuration.xml").exists())
                self.assertIn("core.longpaths=true", args)
            return run(root, args, **kwargs)

        with patch.object(git_workspace, "run", inspect):
            self.action("amend", message="Индекс")
        self.assertEqual(git(self.repo, "show", "HEAD:cf/note.txt"), "staged")
        self.assertEqual(config.read_bytes(), before)
        git(self.repo, "config", "core.hooksPath", ".local-hooks")
        (self.repo / ".git/info/exclude").write_text(".local-hooks/\n")
        hook = self.repo / ".local-hooks/pre-commit"
        hook.parent.mkdir()
        hook.write_bytes(b"#!/bin/sh\ntest -f cf/Configuration.xml && echo checked >&2\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "checked"):
            self.action("amend", git(self.repo, "rev-parse", "HEAD"), message="Хук")

    def test_locked_trial_cleanup_after_timeout(self):
        before = git(self.repo, "worktree", "list", "--porcelain")
        run = subprocess.run

        def interrupt(args, **kwargs):
            result = run(args, **kwargs)
            if "worktree" in args and "add" in args:
                git(self.repo, "worktree", "lock", args[-2])
                raise subprocess.TimeoutExpired(args, git_workspace.TIMEOUT)
            return result

        with patch.object(subprocess, "run", interrupt), self.assertRaisesRegex(ValueError, "время ожидания"):
            self.action("amend", message="Тайм-аут")
        self.assertEqual(git(self.repo, "worktree", "list", "--porcelain"), before)
        self.assertFalse(any((self.workspace.runtime / "tmp").iterdir()))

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
        run = git_workspace.run

        def concurrent_cleanup(root, args, **options):
            result = run(root, args, **options)
            if args[-1] == "CHERRY_PICK_HEAD":
                self.workspace.git_pending.pop(self.repo)
            return result

        with patch.object(git_workspace, "run", concurrent_cleanup), self.assertRaisesRegex(ValueError, "git status"):
            self.finish("abortHistory", pending)
        self.action("tag", name="ready")

    def test_failed_abort_and_restart(self):
        self.change("Один")
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Два")
        git(self.repo, "switch", "-q", "main")
        self.change("Три")
        result = self.action("pick", other)
        before = self.file.read_bytes(), git(self.repo, "ls-files", "-s")
        lock = self.repo / ".git/index.lock"
        lock.touch()
        with self.assertRaisesRegex(ValueError, "git status.*cherry-pick --abort"):
            self.finish("abortHistory", result)
        self.assertEqual(before, (self.file.read_bytes(), git(self.repo, "ls-files", "-s")))
        with self.assertRaisesRegex(ValueError, "index.lock"):
            self.action("branch", name="new")
        lock.rename(self.folder / "saved.lock")
        self.workspace.git_pending.clear()
        with self.assertRaisesRegex(ValueError, "git cherry-pick --continue"):
            self.action("branch", name="new")

    def finish(self, op, result):
        self.call(op, pendingId=result["pending"]["id"])

    def test_fetch_during_history_cleanup(self):
        first = self.change("Один")
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Два")
        git(self.repo, "switch", "-q", "main")
        self.change("Три")
        git(self.repo, "remote", "add", "origin", str(self.repo))
        run = git_workspace.run

        def during_cleanup(root, args, **options):
            result = run(root, args, **options)
            if args[-1] == "--continue":
                self.call("fetch", remote="origin")
                self.assertFalse(self.workspace.git_pending)
            return result

        for action, target in (("pick", other), ("revert", first)):
            with self.subTest(action=action):
                pending = self.action(action, target)["pending"]
                write(self.root, "note.txt", action)
                self.call("stage", paths=["note.txt"])
                with patch.object(git_workspace, "run", during_cleanup):
                    self.assertEqual(self.call("finishHistory", pendingId=pending["id"]), {})

    def test_conflict_abort_continue_and_error_recovery(self):
        first = self.change("Один")
        git(self.repo, "switch", "-qc", "topic")
        other = self.change("Два")
        git(self.repo, "switch", "-q", "main")
        head = self.change("Три")
        for op, target in (("pick", other), ("revert", first)):
            result = self.action(op, target)
            self.assertEqual(result["pending"]["path"], "note.txt")
            self.assertTrue(result["pending"]["error"])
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
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_bytes(b"#!/bin/sh\necho changed > cf/note.txt\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "git cherry-pick --continue"):
            self.finish("finishHistory", result)
        self.assertEqual(self.file.read_text(encoding="utf8"), "Два\n")
        hook.rename(self.folder / "hook")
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
        hook.write_bytes(b"#!/bin/sh\necho changed > cf/note.txt\ngit add cf/note.txt\necho refused >&2\nexit 1\n")
        hook.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "refused"):
            self.action("amend", message="Хук")
        self.assertEqual(self.file.read_text(), "two")
        self.assertEqual(git(self.repo, "show", ":cf/note.txt"), "two")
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

    def test_remote_check_allows_save_and_detects_changed_projects(self):
        run = git_workspace.run
        git(self.repo, "remote", "add", "origin", str(self.folder / "empty"))
        git(self.repo, "init", "--bare", str(self.folder / "empty"))

        def while_reading(root, args, **kwargs):
            if "ls-remote" in args:
                self.assertFalse(self.workspace.writer.locked())
                self.workspace.state["revision"] += 1
            return run(root, args, **kwargs)

        with patch.object(git_workspace, "run", while_reading), self.assertRaisesRegex(ValueError, "Состояние Git"):
            self.action("amend", message="Другой проект")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)

    def test_shallow_clone_rejects_amend_and_revert_of_boundary(self):
        head = self.change("Только вершина")
        clone = self.folder / "clone"
        git(self.folder, "clone", "-q", "--depth=1", self.repo.as_uri(), str(clone))
        self.project["path"] = str(clone / "cf")
        for action in ("amend", "revert"):
            with self.assertRaisesRegex(ValueError, "Нужна полная история"):
                self.action(action, head, message="Правка")
        self.assertEqual(git(clone, "rev-parse", "HEAD"), head)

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
        git(server, "switch", "-q", "--detach")
        git(server, "commit", "--allow-empty", "-qm", "Только метка")
        git(server, "tag", "unrelated")
        git(server, "switch", "-q", "main")
        self.action("amend", head, message="Правка")
        git(self.repo, "remote", "set-url", "origin", str(self.folder / "missing"))
        with self.assertRaises(ValueError):
            self.action("amend", git(self.repo, "rev-parse", "HEAD"), message="Нет связи")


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
            error = snapshot["pending"]["error"]
            expect(page.locator("#gitPendingText")).to_contain_text(error.splitlines()[0])
            expect(page.locator("#gitPendingText")).to_have_attribute("title", error)
            shots(page, "conflict")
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
            shots(page, "menu")
            menu.get_by_text("Создать ветку здесь…").click()
            page.fill("#gitNewName", "bad name")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("Проверьте имя")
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
                expect(menu.get_by_text("Создать метку…")).to_be_enabled()
                expect(menu.get_by_text("Изменить последний коммит…")).to_be_disabled()
                expect(menu).to_contain_text("Сохраните")
            finally:
                page.evaluate("tabs.pop()")
