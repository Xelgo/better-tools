"""Git reads and writes in a disposable working tree."""

from contextlib import chdir
from hashlib import sha256
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from test_git_history import IDE, ROOT, Repository, git, git_workspace
from test_starter_contract import program
import git_command
import git_connection
import git_publish
from language import using
from platform_paths import executable
import source_git
from storage import prepare_source, workspace_scope


class GitStart(Repository):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, HOME=str(self.folder), GIT_CONFIG_NOSYSTEM="1",
                                     GIT_CONFIG_GLOBAL=str(self.folder / ".gitconfig")))
        self.marker = self.folder / "seen"
        self.command = ": > " + shlex.quote(self.marker.as_posix()) + " #"
        self.file = self.root / "sample file.bin"
        self.file.write_bytes(b"before")
        self.attrs = self.repo / ".gitattributes"
        self.attrs.write_bytes(b"*.bin -text filter=One.Two=3 diff=test\n")
        self.head = self.commit("Start")
        self.file.write_bytes(b"edited")

    def tree(self):
        return git_workspace.tree_status(self.repo, [self.project])["main"]["count"]

    def panel(self, op, **options):
        self.workspace.runtime = self.folder / "area" / ".metadata" / "BetterTools"
        self.workspace.busy = lambda: False
        return git_workspace.execute(self.workspace, dict(project="main", op=op, confirm=True, **options))

    def file_diff(self):
        return self.panel("fileDiff", path=self.file.name)["text"]

    def test_native_worker(self):
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test")
        (self.root / "пусто.txt").touch()
        (self.repo / "outside.txt").touch()
        start = self.panel("status")
        self.assertEqual(start["summary"]["branchName"], "main")
        self.assertEqual(start["commits"][0]["hash"], self.head)
        self.assertEqual([row["workspaceRelativePath"] for row in start["unstagedChanges"]],
                         [self.file.name, "пусто.txt"])
        (self.root / "новый.txt").write_bytes(b"one\ntwo")
        rows = self.panel("status")["unstagedChanges"]
        self.assertEqual({row["workspaceRelativePath"]: row["added"] for row in rows},
                         {self.file.name: 1, "новый.txt": 2, "пусто.txt": 0})
        self.assertIn("+two", self.panel("fileDiff", path="новый.txt")["text"])
        self.panel("stage", path=self.file.name)
        self.assertIn("+edited", self.panel("fileDiff", path=self.file.name, staged=True)["text"])
        self.panel("unstage", path=self.file.name)
        self.assertEqual(self.panel("status")["stagedChanges"], [])
        self.panel("stage", path=self.file.name)
        self.panel("commit", message="Мой коммит")
        self.assertEqual(self.panel("status")["commits"][0]["subject"], "Мой коммит")
        self.panel("create", branch="topic")
        self.assertEqual(self.panel("status")["summary"]["branchName"], "topic")
        self.panel("switch", branch="main")
        self.assertEqual(self.panel("status")["summary"]["branchName"], "main")
        other = self.folder / "mirror.git"
        git(self.repo, "init", "--bare", "-q", str(other))
        git(self.repo, "remote", "add", "mirror", str(other))
        self.assertTrue(self.panel("push")["setUpstream"])
        self.assertEqual(self.panel("status")["summary"]["trackingBranchName"], "mirror/main")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), git(other, "rev-parse", "main"))

    def test_initial_commit_omits_pending_deletion(self):
        git(self.repo, "config", "user.name", "Example")
        git(self.repo, "config", "user.email", "example@example.org")
        prefix = ".BT-1234abcd-"
        (self.root / (prefix + "1")).write_text("old")
        old = self.root / (prefix + "20")
        old.mkdir()
        (old / "old.xml").write_text("old")
        (self.root / "new.xml").write_text("new")
        git_workspace.initialize_project(self.project, True)
        files = git(self.repo, "ls-tree", "-r", "--name-only", "HEAD")
        self.assertIn("new.xml", files)
        self.assertNotIn(prefix, files)
        self.assertNotIn(prefix, git(self.repo, "ls-files"))

    def test_navigator_refs_and_comparison(self):
        self.attrs.write_bytes(b"*.bin -text filter=One.Two diff=test\n")
        for key in ("core.fsmonitor", "diff.external", "diff.test.textconv", "filter.One.Two.clean"):
            git(self.repo, "config", key, self.command)
        git(self.repo, "config", "filter.One.Two.required", "true")
        with patch.dict(os.environ, GIT_CONFIG=os.devnull):
            self.assertEqual(self.tree(), 1)
        self.assertEqual(self.ask("refs")["head"], self.head)
        self.assertIn("+edited", git_workspace.run(self.root, ["diff"]))
        self.assertIn(b"+edited", source_git.git_read(self.root, "diff"))
        self.assertIn("+edited", self.file_diff())
        self.assertFalse(self.marker.exists())

    def test_config_changes_and_process_count(self):
        include = self.repo / ".git" / "more"
        git(self.repo, "config", "include.path", "more")
        self.assertEqual(self.tree(), 1)
        with patch("subprocess.Popen", wraps=subprocess.Popen) as started:
            self.assertEqual([self.tree(), self.tree()], [1, 1])
            self.assertEqual(started.call_count, 2)
        git(self.repo, "config", "--file", str(include), "filter.One.Two=3.process", self.command)
        version = git(self.repo, "version").split()[2].split(".")
        supported = tuple(map(int, version[:2])) >= (2, 31)
        if supported:
            self.assertEqual(self.tree(), 1)
            self.assertIn("+edited", git_workspace.run(self.root, ["diff"]))
        else:
            with self.assertRaisesRegex(ValueError, "2.31"):
                self.tree()
        if supported:
            self.file_diff()
        else:
            with self.assertRaisesRegex(ValueError, "2.31"):
                self.file_diff()
        self.assertFalse(self.marker.exists())

    def test_filter_name_encoding(self):
        self.attrs.write_bytes(b"*.bin -text filter=\xff\n")
        with (self.repo / ".git/config").open("ab") as config:
            config.write(b'\n[filter "\xff"]\n\tclean = cat\n')
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            self.tree()
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            self.file_diff()
        with using("en"), self.assertRaisesRegex(ValueError, "Git filter name in UTF-8"):
            self.file_diff()

    def test_git_version_message(self):
        tools = self.folder / "tools"
        program(tools / ("git.exe" if os.name == "nt" else "git"),
                'import sys\nif "--show-scope" in sys.argv: sys.exit(129)\nprint("git version 2.25.1")')
        with patch.dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"], ZCODE_GIT_BINARY=""):
            with self.assertRaisesRegex(ValueError, r"Git 2\.26"):
                self.tree()
            with using("en"), self.assertRaisesRegex(ValueError, "Reading settings requires Git"):
                self.tree()
            with self.assertRaisesRegex(ValueError, "Git 2.26"):
                self.panel("status")
            with using("en"), self.assertRaisesRegex(ValueError, "Reading settings requires Git"):
                self.panel("status")

    def test_user_filter_after_switch(self):
        git(self.repo, "config", "core.autocrlf", "true")
        self.attrs.write_bytes(b"*.bin text eol=crlf filter=custom\n")
        self.file.write_bytes(b"edited\r\n")
        git(self.repo, "config", "--global", "filter.custom.clean", "tr 'a-z' 'A-Z'")
        git(self.repo, "config", "--global", "filter.custom.smudge", "tr 'A-Z' 'a-z'")
        first = self.commit("Filter")
        git(self.repo, "switch", "-qc", "second")
        self.file.write_bytes(b"different")
        self.commit("Other")
        git_workspace.run(self.repo, ["switch", "main"])
        self.assertEqual(self.file.read_bytes(), b"edited\r\n")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        os.utime(self.file, (1_700_000_000, 1_700_000_000))
        self.assertEqual(self.tree(), 0)
        self.assertEqual(self.compare_files(first), [])
        self.workspace.busy = lambda: False
        self.workspace.runtime = self.folder / "area" / ".metadata" / "BetterTools"
        result = git_workspace.execute(self.workspace, dict(project="main", op="historyOptions", hash=first))
        self.assertEqual(result["reasons"]["amend"], "")
        self.assertEqual(git_workspace.run(self.repo, ["diff"]), "")
        self.assertEqual(self.file_diff(), "Нет различий")
        # A worktree setting for one key selects the whole driver.
        git(self.repo, "config", "extensions.worktreeConfig", "true")
        git(self.repo, "config", "--worktree", "filter.custom.required", "true")
        self.file.write_bytes(b"local edit")
        self.assertIn("+local edit", git_workspace.run(self.repo, ["diff"]))
        self.assertIn("+local edit", self.file_diff())

    def test_monitor_and_protocol(self):
        git(self.repo, "config", "core.fsmonitor", "true")
        for name in ("status", "cat-file", "add", "fetch"):
            args, env = git_command.git_command(self.repo, [name])
            self.assertNotIn("core.fsmonitor=false", args)
            read = name in ("status", "cat-file")
            self.assertEqual("safe.bareRepository=explicit" in args, read)
            self.assertEqual(env["GIT_ALLOW_PROTOCOL"] == "none", read)
        git(self.repo, "config", "core.fsmonitor", self.command)
        self.assertEqual(self.tree(), 1)
        self.assertFalse(self.marker.exists())

    def test_missing_blob_waits_for_fetch(self):
        git(self.repo, "config", "uploadpack.allowFilter", "true")
        clone = self.folder / "partial"
        git(self.folder, "clone", "-q", "--no-checkout", "--filter=blob:none", self.repo.as_uri(), str(clone))
        self.repo = clone
        args = ["cat-file", "blob", "HEAD:cf/" + self.file.name]
        with self.assertRaises(ValueError):
            source_git.git_read(clone, *args)
        with self.assertRaises(ValueError):
            git_workspace.run(clone, list(args))
        self.assertEqual(git(clone, *args), "before")
        self.assertEqual(source_git.git_read(clone, *args), b"before")

    def test_hook_reads_mirror(self):
        mirror = self.folder / "mirror.git"
        git(self.repo, "init", "--bare", "-q", str(mirror))
        hook = self.folder / "user hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        git(self.repo, "config", "--global", "core.hooksPath", hook.parent.as_posix())
        hook.write_bytes(("#!/bin/sh\nunset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n"
                          f"git -C {shlex.quote(mirror.as_posix())} rev-parse --is-bare-repository && "
                          f"{self.command}\n").encode())
        hook.chmod(0o755)
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test")
        args = ["commit", "--allow-empty", "-qm", "Hook"]
        git_workspace.run(self.repo, args)
        self.assertTrue(self.marker.exists())
        self.marker.rename(self.folder / "first")
        self.panel("stage", path=self.file.name)
        self.panel("commit", message="Hook")
        self.assertTrue(self.marker.exists())

    def test_log_options(self):
        raw = git(self.repo, "cat-file", "commit", self.head)
        signature = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n -----END PGP SIGNATURE-----"
        data = raw.replace("\n\n", "\n" + signature + "\n\n", 1).encode()
        head = subprocess.check_output(["git", "hash-object", "-w", "-t", "commit", "--stdin"],
                                       input=data, cwd=self.repo).decode().strip()
        git(self.repo, "update-ref", "HEAD", head)
        check = program(self.folder / ("check.exe" if os.name == "nt" else "check"),
                        f"from pathlib import Path\nPath({str(self.marker)!r}).touch()")
        git(self.repo, "config", "gpg.program", check.as_posix())
        git(self.repo, "config", "log.showSignature", "true")
        self.assertEqual(source_git.history(self.root)[0][0], head)
        self.assertEqual(self.subjects(), ["Start"])
        self.assertFalse(self.marker.exists())

    def test_nested_directory(self):
        git(self.repo, "init", "--bare", "-q", "cf")
        git(self.root, "config", "core.bare", "false")
        git(self.root, "config", "core.worktree", ".")
        with self.assertRaises(ValueError):
            source_git.git_read(self.root, "rev-parse", "--absolute-git-dir")
        with self.assertRaises(ValueError):
            git_connection.repository_paths(self.root)
        with self.assertRaises(ValueError):
            self.ask("refs")
        with self.assertRaises(ValueError):
            git_workspace.run(self.root, ["add", "--", self.file.name])
        if os.name != "nt":
            head = self.root / "HEAD"
            head.rename(self.folder / "original")
            head.symlink_to("refs/heads/next")
            with self.assertRaises(ValueError):
                git_command.worktree_root(self.root)

    def test_submodule_has_its_own_status(self):
        child = self.root / "lib"
        git(self.repo, "init", "-q", str(child))
        (child / "data").write_bytes(b"one")
        git(child, "add", ".")
        git(child, "commit", "-qm", "First")
        git(self.repo, "add", "cf/lib")
        self.head = self.commit("Library")
        (child / "data").write_bytes(b"two")
        git(child, "config", "core.fsmonitor", self.command)
        self.assertEqual(self.tree(), 0)
        git_workspace.run(self.root, ["diff"])
        self.workspace.busy = lambda: False
        self.workspace.runtime = self.folder / "area" / ".metadata" / "BetterTools"
        result = git_workspace.execute(self.workspace, dict(project="main", op="historyOptions", hash=self.head))
        self.assertEqual(result["reasons"]["amend"], "")
        self.assertFalse(self.marker.exists())
        git(child, "-c", "core.fsmonitor=false", "commit", "--allow-empty", "-qm", "Second")
        self.assertEqual(self.tree(), 1)

    def pointer(self):
        data = b"materialized\0content"
        self.attrs.write_bytes(b"*.bin -text\n")
        self.file.write_bytes(f"version https://git-lfs.github.com/spec/v1\noid sha256:{sha256(data).hexdigest()}\n"
                              f"size {len(data)}\n".encode())
        self.commit("Pointer")
        self.attrs.write_bytes(b"*.bin -text filter=lfs\n")
        git(self.repo, "add", ".gitattributes")
        git(self.repo, "commit", "-qm", "Attributes")
        git(self.repo, "config", "filter.lfs.process", self.command)
        self.file.write_bytes(data)

    def compare_files(self, left, right="work"):
        return self.ask("compare", **{"from": left, "to": right})["files"]

    def test_lfs_status(self):
        self.pointer()
        head = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(self.tree(), 0)
        self.assertEqual(self.compare_files(head), [])
        self.assertEqual(self.compare_files("work", head), [])
        self.assertEqual(len(self.compare_files(self.head)), 2)
        self.workspace.busy = lambda: False
        self.workspace.runtime = self.folder / "area" / ".metadata" / "BetterTools"
        result = git_workspace.execute(self.workspace, dict(project="main", op="historyOptions",
                                                            hash=git(self.repo, "rev-parse", "HEAD")))
        self.assertEqual(result["reasons"]["amend"], "")
        self.file.write_bytes(b"modified")
        self.assertEqual(self.tree(), 1)
        self.assertEqual(self.compare_files(head)[0]["status"], "M")
        self.assertFalse(self.marker.exists())

    def test_external_builds_stay_out_of_git_with_lfs_enabled(self):
        self.pointer()
        project = self.root / "Внешние"
        marker = project / ".BetterTools/external-folder.json"
        marker.parent.mkdir(parents=True)
        marker.write_text('{"format": 1, "version": "8.3.27"}', encoding="utf8")
        rules = self.repo / ".gitignore"
        rules.write_bytes(b"**/.BetterTools/\n")
        (marker.parent / "private.json").write_text("{}", encoding="utf8")
        self.workspace.runtime = self.folder / "area" / ".metadata" / "BetterTools"
        self.workspace.home = self.folder / "profile"
        prepare_source(project, self.workspace)
        git(self.repo, "add", "--", ".gitignore", project.relative_to(self.repo).as_posix())
        staged_files = git(self.repo, "diff", "--cached", "--name-only", "-z").split("\0")
        self.assertIn(marker.relative_to(self.repo).as_posix(), staged_files)
        self.assertNotIn((marker.parent / "private.json").relative_to(self.repo).as_posix(), staged_files)
        self.assertEqual(rules.read_bytes(), b"**/.BetterTools/\n")
        git(self.repo, "commit", "-qm", "Папка внешних объектов")
        head = git(self.repo, "rev-parse", "HEAD")
        bin_folder = project / "bin"
        bin_folder.mkdir()
        for name in ("Загрузка.epf", "Сводка.erf"):
            (bin_folder / name).write_bytes(b"artifact")
        staged = "Внешние/bin/Загрузка.epf"
        git(self.root, "add", "-f", "--", staged)
        self.workspace.busy = lambda: False

        def execute(op, **body):
            return git_workspace.execute(self.workspace, dict(project="main", op=op, **body))

        self.assertEqual(self.tree(), 0)
        self.assertEqual(self.compare_files(head), [])
        files = execute("files")["files"]
        self.assertIn(marker.relative_to(self.root).as_posix(), files)
        self.assertFalse(any(name.startswith("Внешние/bin/") for name in files))
        with self.assertRaisesRegex(ValueError, "bin"):
            execute("diff", path=staged)
        with self.assertRaisesRegex(ValueError, "содержит файлы вне проекта"):
            execute("commit", message="Случайный файл сборки", confirm=True)
        self.file.write_bytes(b"modified")
        self.assertEqual(self.tree(), 1)
        self.assertFalse(self.marker.exists())

    def test_writes_use_configured_filters(self):
        git(self.repo, "config", "filter.One.Two=3.clean", self.command)
        git_workspace.run(self.root, ["add", "--", self.file.name])
        self.assertTrue(self.marker.exists())
        self.marker.rename(self.folder / "added")
        git(self.repo, "config", "--unset", "filter.One.Two=3.clean")
        git(self.repo, "config", "filter.One.Two=3.smudge", self.command)
        git_workspace.run(self.root, ["restore", "--source=HEAD", "--", self.file.name])
        self.assertTrue(self.marker.exists())

    @unittest.skipUnless(shutil.which("git-lfs"), "Git LFS")
    def test_user_lfs_patch(self):
        git(self.repo, "lfs", "install", "--skip-repo")
        self.check_lfs_patch()

    @unittest.skipUnless(os.name == "nt" and shutil.which("git-lfs"), "Git for Windows with LFS")
    def test_windows_system_lfs(self):
        os.environ.pop("GIT_CONFIG_NOSYSTEM")
        os.environ.pop("GIT_CONFIG_SYSTEM", None)
        self.assertIn("git-lfs", git(self.repo, "config", "--system", "--get", "filter.lfs.process"))
        self.check_lfs_patch()

    def check_lfs_patch(self):
        self.attrs.write_bytes(b"*.bin -text filter=lfs\n")
        head = self.commit("LFS")
        os.utime(self.file, (1_700_000_000, 1_700_000_000))
        self.assertEqual(self.tree(), 0)
        self.assertEqual(self.compare_files(head), [])
        self.file.write_bytes(b"new content\n")
        self.workspace.runtime = self.folder / "area" / ".metadata" / "BetterTools"
        for op in ("diff", "patch"):
            result = git_workspace.execute(self.workspace, dict(project="main", op=op, path=self.file.name))
            self.assertIn("+oid sha256:", result["text"])
            self.assertNotIn("+new content", result["text"])
        self.assertIn("+oid sha256:", self.file_diff())

    @unittest.skipUnless(shutil.which("git-lfs"), "Git LFS")
    def test_lfs_pointer_with_local_extension(self):
        git(self.repo, "lfs", "install", "--skip-repo")
        self.attrs.write_bytes(b"*.bin -text filter=lfs\n")
        head = self.commit("LFS")
        self.assertIn("oid sha256:", git(self.repo, "show", "HEAD:cf/" + self.file.name))
        program(self.folder / ("sample.exe" if os.name == "nt" else "sample"),
                f"from pathlib import Path\nPath({str(self.marker)!r}).touch()")
        os.environ["PATH"] = str(self.folder) + os.pathsep + os.environ["PATH"]
        git(self.repo, "config", "lfs.extension.sample.clean", "sample")
        os.utime(self.file, (1_700_000_000, 1_700_000_000))
        self.assertEqual(self.tree(), 0)
        self.assertEqual(self.compare_files(head), [])
        self.assertEqual(self.compare_files("work", head), [])
        self.assertEqual(self.panel("status")["unstagedChanges"], [])
        self.file.write_bytes(b"new content\n")
        self.assertEqual(self.tree(), 1)
        self.assertIn("+new content", git_workspace.run(self.repo, ["diff"]))
        raw = git(self.repo, "hash-object", "--no-filters", "cf/" + self.file.name)
        args = ["hash-object", "cf/" + self.file.name]
        self.assertEqual(git_workspace.run(self.repo, args).strip(), raw)
        self.assertIn("+new content", self.file_diff())
        self.assertEqual(git_workspace.run(self.repo, args).strip(), raw)
        self.assertFalse(self.marker.exists())
        git(self.repo, *args)
        self.assertTrue(self.marker.exists())

    @unittest.skipUnless(shutil.which("git-lfs"), "Git LFS")
    def test_lfs_round_trip(self):
        git(self.repo, "lfs", "install", "--local", "--skip-repo")
        self.attrs.write_bytes(b"*.bin -text filter=lfs\n")
        git_workspace.run(self.repo, ["add", "-A"])
        git_workspace.run(self.repo, ["-c", "user.name=Test", "-c", "user.email=test", "commit", "-qm", "LFS"])
        self.assertIn("oid sha256:", git(self.repo, "show", "HEAD:cf/" + self.file.name))
        for command in (["restore", "--worktree"], ["checkout", "HEAD"]):
            self.file.write_bytes(b"changed")
            git_workspace.run(self.root, [*command, "--", self.file.name])
            self.assertEqual(self.file.read_bytes(), b"edited")
            self.assertEqual(self.tree(), 0)

    def test_worker_commands(self):
        self.pointer()
        git(self.repo, "config", "core.fsmonitor", self.command)
        self.assertEqual(self.panel("status")["unstagedChanges"], [])
        git(self.repo, "update-ref", "HEAD", self.head)
        staged = self.panel("status")
        self.assertEqual(staged["stagedChanges"][0]["x"], "M")
        self.assertEqual(staged["stagedChanges"][0]["y"], " ")
        self.assertEqual(staged["unstagedChanges"], [])
        self.assertEqual(self.tree(), 1)
        self.file.write_bytes(b"changed")
        self.assertIn(self.file.name, [r["workspaceRelativePath"] for r in self.panel("status")["unstagedChanges"]])
        self.assertIn("+changed", self.file_diff())
        self.assertFalse(self.marker.exists())

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_windows_project_program_names(self):
        node = executable("node")
        git_folder = Path(executable("git")).parent
        for name in ("git", "node", "py", "gh", "taskkill"):
            program(self.repo / (name + ".exe"), f"from pathlib import Path\nPath({str(self.marker)!r}).touch()")
        tools = self.folder / "local programs"
        program(tools / "gh.exe", "print('{}')")
        path = f'.;"{tools}";"{git_folder}";"{Path(node).parent}";' + os.environ["PATH"]
        with chdir(self.repo), patch.dict(os.environ, PATH=path, ZCODE_GIT_BINARY="git"):
            os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
            self.assertEqual(self.tree(), 1)
            self.assertEqual(executable("node"), node)
            self.assertEqual(git_publish.github_api("user"), {})
            self.assertEqual(Path(git_command.read_prefix(self.repo, True)[0][0]), git_folder / "git.exe")
            self.assertEqual(self.panel("status")["summary"]["branchName"], "main")
            code = ("const m = await import(process.argv[1]); console.log(m.findPython());"
                    "if (process.env.NoDefaultCurrentDirectoryInExePath) process.exit(1)")
            python = subprocess.check_output([node, "--input-type=module", "-e", code,
                                              (IDE / "python.mjs").as_uri()], text=True)
            self.assertTrue(Path(python.strip()).is_absolute())
            program(tools / "node.exe", "import os, sys\nassert sys.argv[1].endswith('mcp.mjs')\n"
                    "assert 'NoDefaultCurrentDirectoryInExePath' not in os.environ\nprint('mcp')")
            script = [sys.executable, "-I", "-X", "utf8", ROOT / "starter/workspace.py"]
            area = self.folder / "workspace"
            os.environ["ZCODE_DATA_BASE_DIR"] = str(self.folder / "profile")
            subprocess.run([*script, "create", area, "--enable"], check=True, capture_output=True, timeout=30)
            result = subprocess.check_output([*script, "mcp", area], text=True, timeout=30)
            self.assertEqual(result.strip(), "mcp")
            self.assertFalse(self.marker.exists())

    @unittest.skipUnless(os.name == "nt", "Git for Windows")
    def test_windows_first_status_and_trial(self):
        git(self.repo, "config", "core.fsmonitor", "true")
        self.addCleanup(git, self.repo, "fsmonitor--daemon", "stop")
        self.workspace.runtime = self.folder / "area" / ".metadata" / "BetterTools"
        with patch.object(git_workspace, "TIMEOUT", 10), workspace_scope(self.workspace):
            self.assertEqual(self.tree(), 1)
            git(self.repo, "fsmonitor--daemon", "status")
            before = git(self.repo, "worktree", "list", "--porcelain")

            def run(*args, **options):
                return git_workspace.run(self.repo, args, **options)

            ops = git_workspace.git_ops.Operations(self.workspace, run, lambda _: True)
            with ops.trial() as trial:
                path = Path(trial("rev-parse", "--show-toplevel").strip())
                self.assertTrue(path.is_relative_to(self.workspace.runtime))
                self.assertEqual(trial("rev-parse", "HEAD").strip(), self.head)
                # The trial must not start a second monitor that races directory cleanup.
                monitor = subprocess.run(["git", "-C", str(path), "fsmonitor--daemon", "status"],
                                         capture_output=True)
                self.assertEqual(monitor.returncode, 1, monitor.stderr)
            git(self.repo, "fsmonitor--daemon", "status")
            self.assertFalse(path.exists())
            self.assertEqual(git(self.repo, "worktree", "list", "--porcelain"), before)

    @unittest.skipUnless(os.name == "nt", "Git for Windows")
    def test_windows_monitor_index(self):
        git(self.repo, "config", "core.fsmonitor", "true")
        self.addCleanup(git, self.repo, "fsmonitor--daemon", "stop")
        index = self.repo / ".git/index"
        git(self.repo, "add", "-A")
        self.assertIn(b"FSMN", index.read_bytes())
        self.file.write_bytes(b"one more edit")
        git_workspace.run(self.repo, ["add", "-A"])
        self.assertIn(b"FSMN", index.read_bytes())
        self.file.write_bytes(b"worker edit")
        self.panel("stage", path=self.file.name)
        self.assertIn(b"FSMN", index.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows hooks")
    def test_windows_hook_batch_file(self):
        hook = self.repo / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\nMSYS2_ARG_CONV_EXCL='*' cmd.exe /c check.bat\n")
        (self.repo / "check.bat").write_bytes(b"@type nul > ..\\seen\r\n")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test")
        with patch.dict(os.environ):
            os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
            args = ["commit", "--allow-empty", "-qm", "Check"]
            git_workspace.run(self.repo, args)
            self.assertTrue(self.marker.exists())
            self.marker.rename(self.folder / "first")
            self.panel("stage", path=self.file.name)
            self.panel("commit", message="Check")
            self.assertTrue(self.marker.exists())
