"""History actions through the same adapter as POST /api/git, in a disposable repository."""

from hashlib import sha256
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
from threading import Lock
from unittest.mock import patch

from test_git_history import Repository, git, git_workspace, write
from test_git_window import Browser, SNAPSHOT, expect


def configure(repo):
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")


def shots(page, name):
    if os.getenv("GIT_OPS_SHOTS"):
        for theme in ("light", "dark"):
            page.evaluate("dark => document.body.classList.toggle('dark', dark)", theme == "dark")
            page.screenshot(path=Path(os.environ["GIT_OPS_SHOTS"]) / (name + "-" + theme + ".png"))


class Operations(Repository):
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

    def test_pair_with_autocrlf(self):
        git(self.root, "config", "core.autocrlf", "true")
        path = "Configuration.xml"
        (self.root / path).write_bytes(b"first\nsecond\n")
        self.commit("LF")
        (self.root / path).write_bytes(b"first\r\nsecond\r\n")
        self.assertFalse(git(self.root, "diff", "HEAD", "--", path))
        for source in ("HEAD", ":index"):
            self.assertNotIn("note", self.call("filePair", path=path, source=source))

    def test_normalized_pair_and_uncached_patch(self):
        git(self.root, "config", "core.autocrlf", "false")
        path = "Configuration.xml"
        file = self.root / path
        file.write_bytes(b"first\nsecond\n")
        self.commit("LF")
        for text in (b"first\r\nsecond\r\n", b"\xef\xbb\xbffirst\nsecond\n"):
            with self.subTest(text=text):
                file.write_bytes(text)
                self.assertIn("BOM", self.call("filePair", path=path).get("note", ""))
        file.write_bytes(b"first\nsecond\n")
        git(self.root, "update-index", "--chmod=+x", path)
        self.assertIn("права", self.call("filePair", path=path, source=":staged").get("note", ""))
        git(self.root, "rm", "-f", "--cached", path)
        file.write_bytes(b"first\nthird\n")
        self.assertIn("+third", self.call("filePair", path=path, asPatch=True)["text"])
        self.assertFalse(git(self.root, "ls-files", path))

    def test_restore_long_path(self):
        folder = self.root / ("folder-" + "a" * 60)
        file = folder / ("b" * (248 - len(str(folder))) + ".txt")
        path = file.relative_to(self.root).as_posix()
        folder.mkdir()
        file.write_bytes(b"old")
        self.commit("Long path")
        file.write_bytes(b"index")
        git(self.root, "add", path)
        file.write_bytes(b"draft")
        result = self.call("restoreHead", paths=[path], stamps={path: git_workspace.file_stamps([file], content=True)})
        self.assertEqual(file.read_bytes(), b"old")
        backup, = (self.workspace.runtime / "git-restore").iterdir()
        for item in backup.rglob("*"):
            self.assertLess(len(str(item)), 260)
        self.assertEqual(result.get("backup"), str(backup))
        manifest = json.loads((backup / "manifest.json").read_bytes())
        self.assertEqual(manifest["project"], str(self.root))
        self.assertTrue(manifest["created"])
        self.assertEqual(manifest["paths"], {"1": path})
        self.assertEqual((backup / "worktree/1").read_bytes(), b"draft")
        self.assertEqual((backup / "index/1").read_bytes(), b"index")

    def test_restore_head_selection(self):
        first, second = "Папка/Тест[1].txt", "Папка/Тест1.txt"
        write(self.root, first, "first")
        write(self.root, second, "second")
        self.commit("Два файла")
        saved = (self.root / first).read_bytes()
        for path in (first, second, "new.txt"):
            write(self.root, path, "changed")
        git(self.root, "add", first, second)
        (self.root / first).unlink()
        for invalid in ("../outside", ".BetterTools/workspace.json", "new.txt", "Папка"):
            with self.assertRaises(ValueError):
                self.call("restoreHead", paths=[first, invalid])
            self.assertFalse((self.root / first).exists())
        with self.assertRaises(ValueError):
            git_workspace.execute(self.workspace, dict(project="main", op="restoreHead", paths=[first]))
        self.call("restoreHead", paths=[first], stamps={first: "-"})
        self.assertEqual(next(self.workspace.runtime.glob("git-restore/*/index/1")).read_text("utf-8-sig"), "changed")
        self.assertEqual((self.root / first).read_bytes(), saved)
        self.assertEqual(git(self.root, "diff", "--cached", "--relative", "--name-only", "-z"), second + "\0")

    def test_restore_parent_and_stale(self):
        write(self.root, "dir/a", "old")
        self.change("base")
        (self.root / "dir/a").unlink()
        (self.root / "dir").rmdir()
        write(self.root, "dir", "keep")
        with self.assertRaises(ValueError):
            self.call("restoreHead", paths=["dir/a"], stamps={"dir/a": "-"})
        self.assertEqual((self.root / "dir").read_text("utf-8-sig"), "keep")
    def test_restore_stale_group(self):
        self.change("base")
        write(self.root, "note.txt", "edit")
        paths = ["note.txt", "Configuration.xml"]
        run = git_workspace.run
        with patch.object(git_workspace, "run", side_effect=lambda *a, **kw:
                          '{"stagedChanges": [], "unstagedChanges": [{"workspaceRelativePath":"note.txt"},'
                          '{"workspaceRelativePath":"Configuration.xml"}]}' if kw.get("worker") else run(*a, **kw)):
            stamps = self.call("status").get("stamps", {})
        write(self.root, paths[1], "new")
        with self.assertRaises(ValueError):
            self.call("restoreHead", paths=paths, stamps=stamps)
        self.assertEqual(self.file.read_text("utf-8-sig"), "edit")
        self.assertEqual((self.root / paths[1]).read_text("utf-8-sig"), "new")

    def test_restore_stale_matching_mtime(self):
        self.change("old")
        self.file.write_bytes(b"first")
        info = self.file.stat()
        stamp = git_workspace.restore_stamp(self.file)
        self.file.write_bytes(b"later")
        os.utime(self.file, ns=(info.st_atime_ns, info.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.call("restoreHead", paths=["note.txt"], stamps={"note.txt": stamp})
        self.assertEqual(self.file.read_bytes(), b"later")

    def test_status_defers_hash_on_precise_posix_filesystems(self):
        self.change("old")
        self.file.write_bytes(b"new")
        info = self.file.stat()
        with patch.object(git_workspace, "time_ns", return_value=info.st_ctime_ns + 2_000_000_000):
            with patch.object(git_workspace, "file_digest", wraps=git_workspace.file_digest) as digest:
                stamp = git_workspace.restore_stamp(self.file)
                self.assertEqual(digest.called, os.name != "posix" or info.st_ctime_ns % 1_000_000 == 0)
            self.call("restoreHead", paths=["note.txt"], stamps={"note.txt": stamp})

    def test_status_hashes_only_candidates(self):
        self.change("base")
        rows = [dict(workspaceRelativePath="note.txt", x="M"), dict(workspaceRelativePath="a", x="A"),
                dict(workspaceRelativePath="b", x="R"), dict(workspaceRelativePath="c", isConflicted=True)]
        run = git_workspace.run
        with patch.object(git_workspace, "run", side_effect=lambda *a, **kw:
                          json.dumps(dict(stagedChanges=rows, unstagedChanges=[])) if kw.get("worker") else run(*a, **kw)):
            self.assertEqual(set(self.call("status")["stamps"]), {"note.txt"})

    def test_restore_conflict(self):
        self.change("base")
        git(self.root, "switch", "-qc", "other")
        self.change("other")
        git(self.root, "switch", "-q", "main")
        self.change("main")
        with self.assertRaises(subprocess.CalledProcessError):
            git(self.root, "merge", "other")
        with self.assertRaisesRegex(ValueError, "конфликт"):
            self.call("restoreHead", paths=["note.txt"], stamps={})
        self.assertTrue(git(self.root, "ls-files", "-u"))

    def test_restore_no_op(self):
        self.change("base")
        stamps = {"note.txt": git_workspace.file_stamps([self.file], content=True)}
        self.assertFalse(self.call("restoreHead", paths=["note.txt"], stamps=stamps))
        self.assertFalse(list(self.workspace.runtime.glob("git-restore/*")))

    def test_restore_index_collision(self):
        for original, replacement in (("a", "a/x"), ("b/x", "b")):
            with self.subTest(original=original):
                write(self.root, original, "old")
                self.commit("base")
                git(self.root, "rm", original)
                write(self.root, replacement, "staged")
                git(self.root, "add", replacement)
                (self.root / replacement).unlink()
                if "/" in replacement:
                    (self.root / replacement).parent.rmdir()
                before = git(self.root, "ls-files", "-s")
                with self.assertRaises(ValueError):
                    self.call("restoreHead", paths=[original], stamps={original: "-"})
                self.assertEqual(git(self.root, "ls-files", "-s"), before)
                self.assertFalse((self.root / original).exists())
                self.assertFalse((self.workspace.runtime / "git-restore").exists())

    def test_restore_non_utf8_sibling(self):
        path = "src/a.bsl"
        write(self.root, path, "base")
        commit = self.commit("base")
        oid = git(self.root, "rev-parse", commit + ":cf/" + path)
        record = b"100644 " + oid.encode() + b"\tcf/src/\xff.bsl\0"
        subprocess.run(["git", "update-index", "-z", "--index-info"], cwd=self.repo, input=record, check=True)
        file = self.root / path
        file.write_bytes(b"draft")
        self.call("restoreHead", paths=[path], stamps={path: git_workspace.file_stamps([file], content=True)})
        self.assertEqual(file.read_text("utf-8-sig"), "base")
        self.assertIn(record.split(b"\t")[1], subprocess.check_output(["git", "ls-files", "-z"], cwd=self.repo))

    def test_restore_dangling_link(self):
        self.change("base")
        self.file.unlink()
        self.file.symlink_to("missing")
        # Exercise the restore guard independently of the HTTP path validator.
        with self.assertRaises(ValueError):
            git_workspace.restore_head(lambda *args, **kw: git_workspace.run(self.root, args, **kw),
                                       ["note.txt"], self.root, {"note.txt": "-"}, self.workspace)
        self.assertTrue(self.file.is_symlink())
        self.assertFalse((self.workspace.runtime / "git-restore").exists())

    def test_restore_unchanged_failure(self):
        self.change("base")
        self.file.write_bytes(b"draft")
        run = git_workspace.run

        def fail(root, args, *a, **kw):
            if args[0] == "restore":
                raise ValueError("failure")
            return run(root, args, *a, **kw)

        with patch.object(git_workspace, "run", side_effect=fail), self.assertRaisesRegex(ValueError, "^failure$"):
            self.call("restoreHead", paths=["note.txt"], stamps={"note.txt": git_workspace.file_stamps([self.file], content=True)})
        self.assertFalse(list(self.workspace.runtime.glob("git-restore/*")))

    def test_restore_rotation_and_batch(self):
        self.change("base")
        paths = ["note.txt", "Configuration.xml"]
        previous = self.workspace.runtime / "git-restore/old"
        previous.mkdir(parents=True)
        copies = []
        for i in range(2):
            for path in paths:
                (self.root / path).write_bytes(b"staged" + bytes([i]) + path.encode())
            git(self.root, "add", *paths)
            stamps = {p: git_workspace.file_stamps([self.root / p], content=True) for p in paths}
            with patch.object(git_workspace, "RESTORE_LIMIT", 1), patch.object(git_workspace, "run", wraps=git_workspace.run) as run:
                copies.append(Path(self.call("restoreHead", paths=paths, stamps=stamps)["backup"]))
                calls = [call.args[1] for call in run.call_args_list if call.args[1][0] == "cat-file"]
                self.assertEqual(calls, [("cat-file", "--batch")])
            for n, path in enumerate(paths, 1):
                self.assertEqual((copies[-1] / "index" / str(n)).read_bytes(), b"staged" + bytes([i]) + path.encode())
        self.assertTrue(previous.exists())
        self.assertTrue(copies[0].exists())

    def test_restore_rotation_per_project(self):
        folder = self.workspace.runtime / "git-restore"
        now = datetime.now(timezone.utc)

        def copy(days, project="A", complete=True):
            created = now - timedelta(days=days)
            path = folder / created.strftime("%Y%m%d-%H%M%S-%f-12345678")
            path.mkdir(parents=True)
            data = dict(project=project, created=created.isoformat(), paths={"1": "a"})
            (path / "manifest.json").write_text(json.dumps(data) if project else "{")
            if complete:
                (path / "complete").touch()
            return path

        other, broken, incomplete = copy(35, "B"), copy(34, ""), copy(33, complete=False)
        locked, expired, readonly = copy(32), copy(31), copy(30)
        (readonly / "1").touch()
        (readonly / "1").chmod(0o444)
        recent = [copy(day) for day in range(19, 0, -1)]
        remove = shutil.rmtree

        def rotate(path, **kwargs):
            if path == locked:
                raise PermissionError()
            remove(path, **kwargs)

        with patch.object(shutil, "rmtree", side_effect=rotate):
            git_workspace.finish_backup(copy(0, complete=False))
        self.assertFalse(expired.exists())
        self.assertFalse(readonly.exists())
        self.assertTrue(all(path.exists() for path in [locked, other, broken, incomplete, *recent]))

    def test_restore_cleanup_error(self):
        self.change("base")
        self.file.write_bytes(b"draft")
        with patch.object(git_workspace.storage, "copy_exclusive", side_effect=OSError("copy failed")), \
                patch.object(shutil, "rmtree", side_effect=PermissionError("cleanup failed")), \
                self.assertRaisesRegex(OSError, "copy failed"):
            self.call("restoreHead", paths=["note.txt"], stamps={"note.txt": git_workspace.restore_stamp(self.file)})

    def test_restore_partial_failure(self):
        self.change("base")
        self.file.write_bytes(b"draft")
        run = git_workspace.run
        def fail(root, args, *a, **kw):
            if args[0] == "restore":
                self.file.write_bytes(b"base")
                raise ValueError("failure")
            return run(root, args, *a, **kw)
        with patch.object(git_workspace, "run", side_effect=fail), self.assertRaisesRegex(ValueError, "могли измениться.*git-restore"):
            self.call("restoreHead", paths=["note.txt"],
                      stamps={"note.txt": sha256(self.file.read_bytes()).hexdigest() + " " + git_workspace.file_stamps([self.file])})
        self.assertEqual(next(self.workspace.runtime.glob("git-restore/*/worktree/1")).read_bytes(), b"draft")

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

    def test_names_and_merged_refs(self):
        head = self.change("Файл")
        for action in ("branch", "tag"):
            for name in ("--help", "a..b", "@{-1}", "с пробелом"):
                with self.assertRaisesRegex(ValueError, "имя ветки или метки"):
                    self.action(action, name=name)
            self.action(action, name="первая")
            with self.assertRaises(ValueError):
                self.action(action, name="первая")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.action("switch", ref="refs/heads/первая")
        self.assertFalse(self.file.exists())
        with self.assertRaisesRegex(ValueError, "Текущая ветка"):
            self.action("delete", ref="refs/heads/первая")
        with self.assertRaisesRegex(ValueError, "ещё не в текущей"):
            self.action("delete", head, "refs/heads/main")
        git(self.repo, "tag", "future", head)
        with self.assertRaisesRegex(ValueError, "ещё не в текущей"):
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
        for action in ("switch", "delete", "revert"):
            with self.assertRaisesRegex(ValueError, "sibling/outside"):
                self.action(action, ref=target["ref"], name="bad")
        for action in ("branch", "tag"):
            self.action(action, name="saved")
        with self.assertRaisesRegex(ValueError, "Нет изменений в выбранном"):
            self.call("stash", message="Outside")
        self.assertTrue((self.repo / "sibling/outside").exists())
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")

    def test_large_commit_menu(self):
        # Repeat one subtree so the name list exceeds 8 MiB without checking out any files.
        def tree(kind, oid):
            rows = "".join(f"{kind} {oid}\t{i:03}-{'x' * 104}\n" for i in range(200))
            return subprocess.run(["git", "mktree"], cwd=self.repo, input=rows.encode(),
                                  capture_output=True, check=True).stdout.decode().strip()

        subtree = tree("100644 blob", git(self.repo, "rev-parse", "HEAD:cf/Configuration.xml"))
        large = git(self.repo, "commit-tree", tree("040000 tree", subtree), "-m", "Выгрузка")
        self.assertEqual(self.call("historyOptions", hash=large)["reasons"]["pick"], "")

    def test_remote_current_and_upstream_reasons(self):
        self.assertEqual(self.call("historyOptions", hash=self.base)["reasons"]["switch"], "Текущая ветка")
        git(self.repo, "remote", "add", "origin", str(self.folder / "server"))
        git(self.repo, "update-ref", "refs/remotes/origin/topic", self.base)
        with self.assertRaisesRegex(ValueError, "ветка сервера"):
            self.action("switch", ref="refs/remotes/origin/topic")
        head = self.change("Локальный")
        git(self.repo, "branch", "topic")
        git(self.repo, "branch", "-u", "origin/topic", "topic")
        with self.assertRaisesRegex(ValueError, "не входит в origin/topic"):
            self.action("delete", head, "refs/heads/topic")

    def test_detached_commits_are_named_until_saved(self):
        git(self.repo, "switch", "-q", "--detach")
        first = self.change("Правка")
        second = self.change("Ещё")
        for result in (self.action("switch", ref="refs/heads/main"), self.call("switch", branch="main")):
            self.assertEqual(result["head"], second)
            self.assertEqual(result["lost"], [second[:7] + " Ещё", first[:7] + " Правка"])
            self.assertEqual(git(self.repo, "rev-parse", "HEAD"), second)
        git(self.repo, "tag", "before", first)
        self.assertEqual(len(self.action("switch", ref="refs/heads/main")["lost"]), 1)
        self.action("branch", second, name="saved")
        self.action("switch", ref="refs/heads/main")
        self.assertEqual(git(self.repo, "rev-parse", "saved"), second)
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
            with self.assertRaisesRegex(ValueError, "cf/note.txt"):
                self.action(action, other, "refs/heads/topic")
            self.assertEqual(self.file.read_text(), "keep")
        git(self.repo, "switch", "--detach", "-q", self.base)
        with self.assertRaises(ValueError):
            self.action("amend", message="Изменить")
        with self.assertRaises(ValueError):
            self.action("revert")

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

    def test_stash_staged_deletion_and_rename(self):
        deleted, old, new = (self.root / name for name in ("gone", "old name", "new name"))
        for remove, rename in ((True, False), (False, True), (True, True)):
            with self.subTest(remove=remove, rename=rename):
                deleted.write_text("delete")
                old.write_text("rename")
                self.change("base")
                if remove:
                    deleted.rename(self.folder / str(rename))
                if rename:
                    old.rename(new)
                git(self.repo, "add", "-A")
                staged = git(self.repo, "diff", "--cached", "--name-status", "-M")
                if remove:
                    self.assertIn("D\tcf/gone", staged)
                if rename:
                    self.assertIn("R100\tcf/old name\tcf/new name", staged)
                if remove and rename:
                    self.file.write_text("edited")
                self.call("stash")
                self.assertEqual(git(self.repo, "status", "--porcelain"), "")
                self.assertEqual(git(self.repo, "stash", "list", "--format=%gd"), "stash@{0}")
                self.call("stashApply", ref="stash@{0}")
                self.assertEqual(deleted.exists(), not remove)
                self.assertEqual((new if rename else old).read_text(), "rename")
                self.assertEqual(old.exists(), not rename)
                self.assertEqual(self.file.read_text(), "edited" if remove and rename else "base\n")
                self.call("stashDrop", ref="stash@{0}")
                if rename:
                    new.rename(old)

    def test_stash_error_names_saved_entry(self):
        self.change("base")
        self.file.write_text("keep")
        run = git_workspace.run

        def fail_cleanup(root, args, **kwargs):
            if "stash" in args and "push" in args:
                git(self.repo, "stash", "store", git(self.repo, "stash", "create"))
                raise ValueError("cleanup failed")
            return run(root, args, **kwargs)

        with patch.object(git_workspace, "run", fail_cleanup), self.assertRaisesRegex(ValueError, r"stash@\{0\}.*cleanup"):
            self.call("stash")
        self.assertEqual(git(self.repo, "show", "stash@{0}:cf/note.txt"), "keep")
        self.assertEqual(self.file.read_text(), "keep")

    def test_stash_directory_collisions(self):
        self.file.write_text("new")
        self.call("stash")
        self.file.mkdir()
        with self.assertRaisesRegex(ValueError, "папки.*cf/note.txt"):
            self.call("stashApply", ref="stash@{0}")
        self.file.rename(self.folder / "empty")
        self.change("tracked")
        self.file.rename(self.folder / "original")
        (self.repo / ".git/info/exclude").write_text("*.log\n")
        write(self.file, "keep.log", "keep")
        before = git(self.repo, "stash", "list")
        with self.assertRaisesRegex(ValueError, "игнорируемыми.*cf/note.txt"):
            self.call("stash")
        self.assertEqual(git(self.repo, "stash", "list"), before)
        self.assertEqual(git(self.repo, "diff", "--cached"), "")
        self.assertTrue((self.file / "keep.log").is_file())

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
        with self.assertRaisesRegex(ValueError, "Конфликт.*cf/note.txt"):
            self.call("stashApply", ref="stash@{0}", stashHash=saved)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertFalse((self.root / "new.txt").exists())
        self.assertEqual(git(self.repo, "rev-parse", "stash"), saved)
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

    def test_stash_keeps_ignored_file_in_third_parent(self):
        ignore = self.root / ".gitignore"
        ignore.write_text("private.log\n")
        self.change("Первая")
        ignore.write_text("# changed\n")
        self.file.write_text("stash")
        private = self.root / "private.log"
        private.write_text("old")
        self.call("stash", message="Изменить правила")
        self.assertEqual(git(self.repo, "show", "stash^3:cf/private.log"), "old")
        private.write_text("keep")
        for conflict in (False, True):
            if conflict:
                self.change("Вторая")
            with self.assertRaisesRegex(ValueError, "cf/private.log"):
                self.call("stashApply", ref="stash@{0}")
            self.assertEqual(private.read_text(), "keep")
            self.assertEqual(ignore.read_text(), "private.log\n")
            self.assertEqual(git(self.repo, "status", "--porcelain"), "")
            self.assertEqual(git(self.repo, "show", "stash^3:cf/private.log"), "old")

    def test_stash_modify_delete_conflict_in_direct_workspace(self):
        self.workspace.runtime = self.root / ".metadata/BetterTools"
        self.change("Начало")
        self.file.write_text("saved")
        self.call("stash")
        self.file.rename(self.folder / "removed")
        self.commit("Удаление")
        with self.assertRaisesRegex(ValueError, "Конфликт.*cf/note.txt"):
            self.call("stashApply", ref="stash@{0}")
        self.assertFalse(self.file.exists())
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(git(self.repo, "show", "stash:cf/note.txt"), "saved")
        self.assertFalse(any((self.workspace.runtime / "tmp").iterdir()))

    def test_ignored_name_differing_in_case(self):
        git(self.repo, "config", "core.ignorecase", "true")
        self.file.write_text("saved")
        git(self.repo, "add", "cf/note.txt")
        self.call("stash")
        (self.repo / ".git/info/exclude").write_text("*.txt\n")
        private = self.root / "Note.txt"
        private.write_text("keep")
        with self.assertRaisesRegex(ValueError, "cf/Note.txt"):
            self.call("stashApply", ref="stash@{0}")
        self.assertEqual(private.read_text(), "keep")

    def test_stash_leaves_neighbor_unless_staged(self):
        write(self.repo, "sibling/file", "base")
        self.commit("Сосед")
        self.file.write_text("project")
        write(self.repo, "sibling/file", "keep")
        write(self.repo, "sibling/new", "new")
        self.call("stash")
        self.assertEqual(git(self.repo, "show", "stash^3:cf/note.txt"), "project")
        self.assertEqual(git(self.repo, "show", "stash:sibling/file"), "\ufeffbase")
        self.assertEqual(git(self.repo, "ls-tree", "-r", "--name-only", "stash^3"), "cf/note.txt")
        self.file.write_text("next")
        git(self.repo, "add", "sibling/file")
        with self.assertRaisesRegex(ValueError, "индексе.*sibling/file"):
            self.call("stash")
        self.assertEqual(self.file.read_text(), "next")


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

    def test_stash_refusal_lists_file_and_allows_retry(self):
        git(self.root, "init", "-qb", "main")
        configure(self.root)
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "Начало")
        saved = self.root / "local.txt"
        saved.write_text("saved")
        git(self.root, "stash", "push", "-u", "-m", "Правка")
        (self.root / ".git/info/exclude").write_text("local.txt\n")
        saved.write_text("private")
        snapshot = dict(SNAPSHOT, stashes=[git(self.root, "stash", "list", "--format=%gd %s")],
                        stashHashes=[git(self.root, "rev-parse", "stash")])
        with self.session() as page:
            page.route("**/api/git", lambda route: route.fulfill(json=snapshot)
                       if route.request.post_data_json["op"] == "status" else route.continue_())
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            page.click("#perspective button[value=git]")
            expect(page.locator("#gitBranch")).to_be_enabled()
            page.select_option("#gitAction", "stashApply")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("local.txt")
            self.assertEqual(saved.read_text(), "private")
            shots(page, "stash")
            saved.rename(self.folder / "private")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(saved.read_text(), "saved")

    def test_detached_warning_and_unsaved_fetch(self):
        git(self.root, "init", "-qb", "main")
        configure(self.root)
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "Начало")
        git(self.root, "remote", "add", "origin", str(self.root))
        git(self.root, "switch", "--detach", "-q")
        git(self.root, "commit", "-qm", "Отдельная правка", "--allow-empty")
        head = git(self.root, "rev-parse", "HEAD")
        snapshot = dict(SNAPSHOT, remotes=["origin"], branches=[dict(name="main", isCurrent=False)])
        with self.session() as page:
            page.route("**/api/git", lambda route: route.fulfill(json=snapshot)
                       if route.request.post_data_json["op"] == "status" else route.continue_())
            page.wait_for_function("() => projects.nodes.some(n => n.project.gitRoot)")
            page.click("#perspective button[value=git]")
            expect(page.locator("#gitBranch")).to_be_enabled()
            page.evaluate("tabs.push({dirty:true})")
            try:
                page.select_option("#gitAction", "fetch")
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                self.assertTrue(git(self.root, "branch", "-r", "--list", "origin/main"))
            finally:
                page.evaluate("tabs.pop()")
            page.locator('[data-ref="refs/heads/main"]').click(button="right")
            page.locator("#wsMenu").get_by_text("Перейти на ветку").click()
            page.click("#wsApply")
            expect(page.locator("#wsApply")).to_have_text("Создать ветку")
            expect(page.locator("#wsFields")).to_contain_text(head[:7] + " Отдельная правка")
            shots(page, "detached")
            page.fill("#gitNewName", "saved")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            self.assertEqual(git(self.root, "rev-parse", "saved"), head)
