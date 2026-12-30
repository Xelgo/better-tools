"""Write operations from Git history, under the same workspace writer as the index."""

from language import tr
from contextlib import contextmanager
from functools import cached_property
from hashlib import sha256
import os
from pathlib import Path
import re
from unicodedata import normalize
from uuid import uuid4

from git_command import status_rows
from sources import git_excluded
from storage import temporary_directory

DIRTY = tr.mark("Сначала зафиксируйте или спрячьте изменения")
BUSY = tr.mark("Сначала завершите текущую операцию Git")
STALE = tr.mark("Состояние Git изменилось. Откройте меню заново.")
PUBLISHED = tr.mark("Коммит уже есть на сервере")
COMMANDS = {"pick": "cherry-pick", "revert": "revert"}
MARKERS = {"pick": "CHERRY_PICK_HEAD", "revert": "REVERT_HEAD"}
OPS = {"historyOptions", "historyAction", "abortHistory", "finishHistory", "stash", "stashApply", "stashDrop"}


def check_remote(git, head):
    """Remote-tracking refs may be stale or cover just one branch. Fail closed on unknown tips."""
    for remote in git("remote").splitlines():
        if remote.startswith("-"):
            raise ValueError(tr("Проверьте имя удалённого репозитория."))
        try:
            urls = set(git("remote", "get-url", "--push", "--all", remote).splitlines())
            urls.update(git("remote", "get-url", "--all", remote).splitlines())
            for url in urls:
                lines = git("ls-remote", "--", url, "HEAD", "refs/heads/*").splitlines()
                tips = {line.split("\t")[0] for line in lines}
                # Exclude every advertised history. If HEAD disappears, at least one includes it.
                if tips and not git("--no-replace-objects", "rev-list", "-1", head, "--stdin",
                                    data="".join("^" + oid + "\n" for oid in tips).encode()):
                    raise ValueError(PUBLISHED)
        except ValueError as error:
            if str(error) == PUBLISHED:
                raise ValueError(tr(PUBLISHED)) from None
            raise ValueError(tr('Не удалось проверить сервер. Выполните "Получить" и повторите попытку.')) from None


def check_switch(git):
    if git("branch", "--show-current").strip():
        return {}
    head = git("rev-parse", "HEAD").strip()
    lost = git("log", "--no-show-signature", "--format=%h %s", head, "--not",
               "--branches", "--tags", "--remotes", "--").splitlines()
    return dict(lost=lost, head=head) if lost else {}


class Operations:
    def __init__(self, workspace, git, in_project):
        top, prefix, directory = git("rev-parse", "--show-toplevel", "--show-prefix", "--absolute-git-dir").splitlines()
        self.original_git = git
        self.top, self.directory = Path(top), Path(directory)
        self.git = lambda *args, **kw: git("-C", top, *args, **kw)
        self.prefix, self.in_project = prefix, in_project
        self.workspace = workspace
        self.head = self.git("rev-parse", "--revs-only", "HEAD").strip()
        self.branch = self.git("branch", "--show-current").strip()

    @cached_property
    def changes(self):
        return self.status()

    def status(self):
        rows = self.listing("--no-optional-locks", "status", "--porcelain=v2", "--no-renames", "-z",
                            "--untracked-files=all")
        return {path: code for code, path in status_rows(self.top, rows)}

    def listing(self, *args, git=None):
        from git_workspace import STATUS_LIMIT

        return (git or self.git)(*args, limit=STATUS_LIMIT, errors="strict")

    def outside(self, path):
        return (not path.startswith(self.prefix) or not self.in_project(path[len(self.prefix):])
                or git_excluded(self.top / path) or path.endswith("/"))

    def blocked(self):
        if (self.directory / "index.lock").exists():
            return tr("Индекс Git заблокирован. Проверьте git status и файл index.lock.")
        for action, marker in MARKERS.items():
            if (self.directory / marker).exists():
                command = "git " + COMMANDS[action]
                return tr("Не завершена операция {command}. Проверьте git status, затем {command2} --continue или {command3} --abort.", {'command': format(command), 'command2': format(command), 'command3': format(command)})
        if any((self.directory / name).exists() for name in
               ("MERGE_HEAD", "rebase-apply", "rebase-merge", "sequencer", "BISECT_START")):
            return tr(BUSY)
        if self.workspace.busy():
            return tr("Дождитесь завершения операции платформы 1С")
        return ""

    def references(self, value, ref):
        """Use exact full names. Never interpret a tag or a remote ref as a checkout target."""
        fields = "%(refname)%00%(objectname)%00%(*objectname)%00%(worktreepath)%00%(symref)"
        rows = self.listing("for-each-ref", "--format=" + fields, "refs/heads", "refs/tags", "refs/remotes")
        matches = {}
        for line in rows.splitlines():
            name, oid, peeled, worktree, symref = line.split("\0")
            if not symref and (peeled or oid) == value and (not ref or name == ref):
                matches[name] = (oid, worktree)
        if ref and ref not in matches:
            raise ValueError(tr(STALE))
        return matches

    def branch_overwrite_reason(self, target, op="switch"):
        self.replace_dump_indexes = False
        if not self.head:
            paths = self.listing("ls-tree", "-r", "--name-only", "-z", target, "--").split("\0")
        elif op in ("merge", "pull"):
            bases = self.git("merge-base", "--all", self.head, target, diff=True).splitlines()
            base = bases[0] if len(bases) == 1 else self.head
            # A deletion on both sides leaves an ignored copy on disk.
            paths = self.paths("diff", "--diff-filter=d", base, target)
        elif op == "rebase":
            replay = f"{target}..{self.head}"
            if (not self.git("rev-list", "-1", f"{self.head}..{target}", "--")
                    and not self.git("rev-list", "-1", "--merges", replay, "--")):
                return ""
            paths = self.paths("diff", self.head, target)
            paths.extend(self.paths("log", "--diff-filter=d", "--format=", "--no-show-signature", replay))
        else:
            paths = self.paths("diff", self.head, target)
        return self.overwrite_reason(paths, target=target)

    def overwrite_reason(self, paths, *, target=None):
        # Without exclusions Git lists both ignored and untracked files. A file may
        # replace a directory or the other way round, including after a rename.
        ignore_case = self.git("config", "--bool", "--default=false", "core.ignorecase").strip() == "true"

        def key(name):
            name = name.rstrip("/")
            return normalize("NFC", name).casefold() if ignore_case else name

        def ancestors(path):
            while "/" in path:
                path = path.rsplit("/", 1)[0]
                yield path

        names = {name: key(name) for name in paths if name}
        changed = set(names.values())
        if not changed:
            return ""
        blocked = set() if target else {folded for name, folded in names.items() if git_excluded(self.top / name)}
        # Keep the command short. A literal pathspec misses case variants and files in place of directories.
        scope = ()
        if not ignore_case and sum(len(p) + 3 for p in changed) < 8000:
            folders = {self.top / parent for p in changed for parent in ancestors(p)}
            # Git does not look for a path inside a nested repository.
            if all(not folder.is_symlink() and folder.is_dir() and not (folder / ".git").exists() for folder in folders):
                scope = changed
        others = self.listing("ls-files", "--others", "-z", "--", *scope)
        if others:
            parents = {parent for path in changed for parent in ancestors(path)}
            for name in others.rstrip("\0").split("\0"):
                path = key(name)
                if target and path in changed:
                    if name.endswith("/") and self.git("ls-tree", "-z", target, "--", name[:-1]).startswith("160000 "):
                        continue
                    if Path(name).name in ("ConfigDumpInfo.xml", "DumpFilesIndex.txt") and name not in self.changes:
                        self.replace_dump_indexes = True
                        continue
                if path in changed or path in parents or not changed.isdisjoint(ancestors(path)):
                    blocked.add(name)
        return tr("Git может заменить или удалить файлы · {join}", {'join': (", ".join(sorted(blocked)))}) if blocked else ""

    def paths(self, command, *revisions):
        return self.listing(command, "--no-renames", "--name-only", "-z", *revisions, "--").split("\0")

    def hooks_path(self):
        return self.top / self.git("rev-parse", "--git-path", "hooks").rstrip("\n")

    @contextmanager
    def trial(self, *, amend=False):
        # Work in the active workspace, even when the sources are on another volume.
        hooks = self.hooks_path()
        config = ["-c", "core.longpaths=true"]
        with temporary_directory() as folder:
            path = str(Path(folder) / "trial")

            def run(*args, **kw):
                return self.git("-C", path, *config, *args, **kw)

            try:
                self.git(*config, "-c", "core.hooksPath=" + folder, "worktree", "add", "-q",
                         "--detach", "--no-checkout", path, self.head)
                config.extend(["-c", "core.hooksPath=" + str(hooks)])
                # Only suppress the built-in daemon. Older Git treats "false" as a hook name.
                monitor = run("config", "--default", "false", "--get", "core.fsmonitor").strip().lower()
                if monitor in ("true", "yes", "on", "1") and "fsmonitor--daemon" in run("version", "--build-options"):
                    config.extend(["-c", "core.fsmonitor=false"])
                if not (amend and (hooks / "pre-commit").is_file()):
                    # Only the linked worktree owns this file. Leave the repository config alone.
                    sparse = Path(run("rev-parse", "--absolute-git-dir").strip()) / "info/sparse-checkout"
                    sparse.parent.mkdir(exist_ok=True)
                    sparse.write_bytes(b"!/*\n")
                    config.extend(["-c", "core.sparseCheckout=true", "-c", "core.sparseCheckoutCone=false"])
                run("read-tree", "-m", "-u", "HEAD")
                yield run
            finally:
                self.git("-c", "core.longpaths=true", "worktree", "remove", "-f", "-f", path)

    def recheck(self, paths):
        if self.head != self.git("rev-parse", "HEAD").strip() or self.branch != self.git("branch", "--show-current").strip():
            raise ValueError(tr(STALE))
        reason = self.blocked() or self.overwrite_reason(paths)
        if reason or self.status():
            raise ValueError(reason or tr(STALE))

    def options(self, body):
        from git_history import commit_hash

        value = commit_hash(body.get("hash"))
        if self.git("cat-file", "-t", value).strip() != "commit":
            raise ValueError(tr("Выберите коммит."))
        refs = self.references(value, body.get("ref"))
        local = {key: pair for key, pair in refs.items() if key.startswith(("refs/heads/", "refs/tags/"))}
        choices = [key for key, (_, used) in local.items() if not used]
        ref = body.get("ref") or (choices[0] if len(choices) == 1 else "")
        if not ref and len(local or refs) == 1:
            ref = next(iter(local or refs))
        used = local.get(ref, ("", ""))[1]
        tag = ref.startswith("refs/tags/")
        branch = ref.startswith("refs/heads/")
        ref_reason = (tr("Это ветка сервера") if ref.startswith("refs/remotes/") else
                      tr("Выберите ветку или метку слева") if ref not in local else
                      tr("Текущая ветка") if ref == "refs/heads/" + self.branch else
                      tr("Ветка открыта в другом рабочем дереве") if used else "")
        included = self.head and not self.git("rev-list", "-1", value, "--not", self.head, "--")
        busy = self.blocked()
        clean = busy or (DIRTY if self.changes else "")
        attached = "" if self.branch and self.head else tr("Сначала перейдите на ветку")
        parents = self.git("show", "-s", "--format=%P", "--no-show-signature", value, "--").split()
        single = clean or attached or (tr("У слияния несколько родителей") if len(parents) > 1 else "")
        shallow = self.git("rev-parse", "--is-shallow-repository").strip() == "true"
        if shallow and not parents:
            single = single or tr("Нужна полная история")
        switch = clean or ref_reason or ("" if branch else tr("Выберите ветку"))
        if not switch:
            switch = self.branch_overwrite_reason(value)
        if not single:
            single = self.overwrite_reason(self.paths("diff-tree", "--root", "--no-commit-id", "-r", value))
        amend = busy or attached or self.amend_reason(value, shallow)
        delete = clean or attached or ref_reason or ("" if included else tr("Коммит ещё не в текущей ветке"))
        if branch and not delete:
            upstream = self.git("for-each-ref", "--format=%(upstream)", "--count=1", ref).strip()
            if (upstream and self.git("rev-parse", "--revs-only", upstream)
                    and self.git("rev-list", "-1", value, "--not", upstream, "--")):
                delete = tr("Коммит ещё не входит в {removeprefix}", {'removeprefix': (upstream.removeprefix("refs/remotes/"))})
        reasons = dict(branch=busy, tag=busy, switch=switch, delete=delete,
                       pick=single or (tr("Коммит уже в текущей ветке") if included else ""),
                       revert=single or ("" if included else tr("Коммита нет в текущей ветке")), amend=amend)
        index = self.listing("diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "-z") if not amend else ""
        token = sha256(repr((self.top, self.branch, self.head, value, ref, local.get(ref), index)).encode()).hexdigest()
        message = self.git("show", "-s", "--no-show-signature", "--encoding=UTF-8", "--format=%B", value, "--")
        return dict(token=token, reasons=reasons, branch=self.branch, ref=ref, tag=tag,
                    message=message.rstrip("\n"), staged=list(self.changes) if not amend else [])

    def amend_reason(self, value, shallow):
        if value != self.head:
            return tr("Выберите последний коммит")
        if shallow:
            return tr("Нужна полная история")
        if any(code[1] != " " for code in self.changes.values()):
            return tr("Есть изменения вне индекса")
        if any(self.outside(path) for path in self.changes):
            return tr("В индексе есть файлы вне проекта")
        if self.git("for-each-ref", "--contains", value, "--count=1", "--format=%(refname)", "refs/remotes"):
            return tr(PUBLISHED)
        return ""

    def action(self, body):
        action = body.get("action")
        options = self.options(body)
        reason = options["reasons"].get(action, tr("Неизвестная операция Git"))
        if reason:
            if reason == DIRTY:
                reason = tr(DIRTY) + " · " + ", ".join(self.changes)
            raise ValueError(reason)
        if body.get("token") != options["token"]:
            raise ValueError(tr(STALE))
        value = body["hash"]
        name = options["ref"].split("/", 2)[-1]
        if action in ("switch", "delete"):
            self.git("check-ref-format", options["ref"])
            if name.startswith("-"):
                raise ValueError(tr("Проверьте имя ветки или метки."))
        if action in ("branch", "tag"):
            name = body.get("name")
            if not isinstance(name, str) or not name.isprintable() or name.startswith("-") or name == "HEAD":
                raise ValueError(tr("Укажите имя ветки или метки."))
            try:
                self.git("check-ref-format", ("refs/heads/" if action == "branch" else "refs/tags/") + name)
            except ValueError:
                raise ValueError(tr("Проверьте имя ветки или метки. Пробелы и две точки подряд недопустимы.")) from None
            if action == "branch":
                self.git("branch", "--", name, value)
            else:
                self.git("tag", "-m", name, "--", name, value)
        elif action == "switch":
            if warning := check_switch(self.git):
                return warning
            flags = [] if self.replace_dump_indexes else ["--no-overwrite-ignore"]
            self.git("switch", "--no-guess", *flags, "--", name)
        elif action == "delete":
            self.git("tag" if options["tag"] else "branch", "-d", "--", name)
        elif action == "amend":
            message = body.get("message")
            if not isinstance(message, str) or not message.strip() or "\0" in message:
                raise ValueError(tr("Введите сообщение коммита."))
            self.amend(body, message)
        else:
            return self.attempt(action, value)
        return {}

    def amend(self, body, message):
        revision = body.get("revision", self.workspace.state["revision"])
        remotes = self.git("remote", "-v")
        check_remote(self.git, self.head)
        with self.workspace.writer:
            if revision != self.workspace.state["revision"] or remotes != self.git("remote", "-v"):
                raise ValueError(tr(STALE))
            self.commit_amend(body, message)

    def commit_amend(self, body, message):
        self.check_amend(body)
        tree = self.git("write-tree").strip()
        with self.trial(amend=True) as trial:
            trial("read-tree", "-u", "-m", "HEAD", tree)
            trial("commit", "--amend", "-F", "-", data=message.encode())
            commit = trial("rev-parse", "HEAD").strip()
            if trial("rev-parse", "HEAD^{tree}").strip() != tree:
                raise ValueError(tr("Хук изменил состав коммита. Проверьте индекс и выполните git commit --amend вручную."))
        self.check_amend(body)
        self.git("update-ref", "-m", "commit (amend): " + message.splitlines()[0][:100], "HEAD", commit, self.head)

    def check_amend(self, body):
        checked = Operations(self.workspace, self.original_git, self.in_project).options(body)
        if checked["reasons"]["amend"] or checked["token"] != body["token"]:
            raise ValueError(tr(STALE))

    def push_stash(self, message):
        paths = []
        deleted = []
        for path, code in self.changes.items():
            if self.outside(path):
                if code[0] not in " ?":
                    raise ValueError(tr("В индексе есть файл вне проекта · {path}", {'path': path}))
                continue
            if "D" in code and (self.top / path).is_dir() and self.listing(
                    "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", path):
                raise ValueError(tr("Вместо файла есть папка с игнорируемыми файлами · {path}", {'path': path}))
            paths.append(path)
            if code[0] == "D":
                deleted.append(path)
        if not paths:
            raise ValueError(tr("Нет изменений в выбранном проекте."))
        if not isinstance(message, str) or "\0" in message:
            raise ValueError(tr("Проверьте сообщение."))
        spec = ("--pathspec-from-file=-", "--pathspec-file-nul")
        if deleted:
            # With --no-renames this includes the old name. Git needs it in the index for cleanup.
            self.git("reset", "-q", *spec, data="\0".join(deleted).encode())
        try:
            self.git("stash", "push", "--include-untracked", *(["-m", message] if message else []),
                     *spec, data="\0".join(paths).encode())
        except ValueError as error:
            # The braces in stash@{0} belong to Git.
            warning = tr("Git мог создать запись stash@{0}. Перед повтором проверьте git stash list и git status. {str}")
            raise ValueError(warning.replace("{str}", str(error))) from None

    def stash(self, body):
        op = body["op"]
        reason = self.blocked()
        if reason or not self.head:
            raise ValueError(reason or tr("Сначала создайте коммит."))
        if op == "stash":
            self.push_stash(body.get("message", ""))
            return {}
        ref = body.get("ref")
        if not isinstance(ref, str) or not re.fullmatch(r"stash@\{\d+\}", ref):
            raise ValueError(tr("Выберите сохранённые изменения."))
        value = self.git("rev-parse", "--verify", ref).strip()
        if value != body.get("stashHash", value):
            raise ValueError(tr(STALE))
        if op == "stashDrop":
            self.git("stash", "drop", ref)
            return {}
        if self.changes:
            raise ValueError(tr(DIRTY) + " · " + ", ".join(self.changes))
        parent = self.git("rev-parse", "--revs-only", value + "^3").strip()
        new = self.listing("ls-tree", "-r", "--name-only", "-z", parent, "--").split("\0") if parent else []
        existing = [p for p in new if p and os.path.lexists(self.top / p)]
        if existing:
            raise ValueError(tr("Уже есть файлы или папки · {join}", {'join': (", ".join(existing))}))
        with self.trial() as trial:
            try:
                trial("stash", "apply", value)
            except ValueError:
                conflicts = self.conflicts(trial)
                if conflicts:
                    raise ValueError(tr("Конфликт при применении записи · {join}", {'join': (", ".join(conflicts))})) from None
                raise
            paths = self.paths_from_trial(trial)
        self.recheck(paths + new)
        self.git("stash", "apply", value)
        return {}

    def paths_from_trial(self, trial):
        changed = self.listing("diff", "--no-renames", "--name-only", "-z", "HEAD", "--", git=trial)
        return (changed + self.listing("ls-files", "--others", "-z", git=trial)).split("\0")

    def fingerprint(self, changes):
        from git_workspace import file_stamps

        stamps = file_stamps(self.top / name for name in changes)
        index = self.listing("diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "-z")
        return sha256(repr((changes, stamps, index)).encode()).hexdigest()

    def attempt(self, action, value):
        # Sign and run hooks only in the disposable tree. A failed revert can
        # otherwise leave a changed index without even a REVERT_HEAD to abort.
        args = (COMMANDS[action], "--no-edit", value)
        with self.trial() as trial:
            try:
                trial(*args)
            except ValueError:
                if not self.conflicts(trial):
                    raise
                result = ""
                paths = self.paths_from_trial(trial)
            else:
                result = trial("rev-parse", "HEAD").strip()
                paths = self.paths("diff", self.head, result)
        self.recheck(paths)
        if result:
            self.git("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", "--no-stat", result)
            return {}
        # Only a real conflict needs Git's sequencer in the user's worktree.
        try:
            self.git(*args)
            return {}
        except ValueError as error:
            conflicts = self.conflicts()
            if not self.in_progress(action, value):
                raise
            changes = self.status()
            path = next((p[len(self.prefix):] for p in conflicts if p and not self.outside(p)), "")
            pending = dict(action=action, id=uuid4().hex, path=path, files=conflicts, error=str(error), value=value)
            self.workspace.git_pending = getattr(self.workspace, "git_pending", {})
            self.workspace.git_pending[self.top] = (self.head, self.branch, pending, self.fingerprint(changes))
            return dict(pending=pending)

    def conflicts(self, git=None):
        files = self.listing("diff", "--name-only", "--diff-filter=U", "-z", git=git)
        return [p for p in files.split("\0") if p]

    def in_progress(self, action, value):
        return (not (self.directory / "sequencer").exists()
                and self.git("rev-parse", "--revs-only", MARKERS[action]).strip() == value)

    def pending(self):
        record = getattr(self.workspace, "git_pending", {}).get(self.top)
        if not record:
            return None
        pending = record[2]
        if record[:2] != (self.head, self.branch) or not self.in_progress(pending["action"], pending["value"]):
            self.workspace.git_pending.pop(self.top, None)
            return None
        changed = self.fingerprint(self.changes) != record[3]
        reason = tr("После конфликта файлы изменились. Сохраните правки и проверьте git status.") if changed else ""
        if not reason:
            reason = self.overwrite_reason(self.changes)
        return dict(pending, files=self.conflicts(), abortReason=reason)

    def finish(self, body):
        pending = self.pending()
        if not pending or pending["id"] != body.get("pendingId"):
            raise ValueError(tr("Git не подтверждает операцию. Проверьте git status и обновите панель."))
        action = pending["action"]
        abort = body["op"] == "abortHistory"
        if abort and pending["abortReason"]:
            raise ValueError(pending["abortReason"])
        if not abort and pending["files"]:
            raise ValueError(tr("Разрешите конфликты и добавьте файлы в индекс."))
        if not abort:
            # Only Git can finish this sequencer operation in its original worktree.
            hooks = self.hooks_path()
            if any((hooks / name).is_file() for name in ("pre-commit", "prepare-commit-msg", "commit-msg")):
                raise ValueError(tr("Хук может изменить файлы. Проверьте индекс и выполните git {value} --continue.", {'value': format(COMMANDS[action])}))
        try:
            self.git(COMMANDS[action], "--abort" if abort else "--continue")
        except ValueError as error:
            if abort:
                raise ValueError(tr("Проверьте git status и повторите git {value} --abort. {error}", {'value': format(COMMANDS[action]), 'error': format(error)})) from None
            raise
        self.workspace.git_pending.pop(self.top, None)
        return {}

    def execute(self, body):
        op = body["op"]
        if op == "historyOptions":
            result = self.options(body)
            result["reasons"] = {key: tr(DIRTY) if reason == DIRTY else reason
                                 for key, reason in result["reasons"].items()}
            return result
        if op == "historyAction":
            return self.action(body)
        if op in ("abortHistory", "finishHistory"):
            return self.finish(body)
        return self.stash(body)
