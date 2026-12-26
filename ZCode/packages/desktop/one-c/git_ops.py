"""Write operations from Git history, under the same workspace writer as the index."""

from hashlib import sha256
from pathlib import Path
import re
from uuid import uuid4

from storage import is_service_path

DIRTY = "Сначала зафиксируйте или спрячьте изменения"
BUSY = "Сначала завершите текущую операцию Git"
STALE = "Состояние Git изменилось. Откройте меню заново."
PUBLISHED = "Коммит уже есть на сервере"
COMMANDS = {"pick": "cherry-pick", "revert": "revert"}
OPS = {"historyOptions", "historyAction", "abortHistory", "finishHistory", "stash", "stashApply", "stashDrop"}


def check_remote(git, head):
    """Remote-tracking refs may be stale or cover just one branch. Fail closed on unknown tips."""
    for remote in git("remote").splitlines():
        if remote.startswith("-"):
            raise ValueError("Проверьте имя удалённого репозитория.")
        try:
            urls = set(git("remote", "get-url", "--push", "--all", remote).splitlines())
            urls.update(git("remote", "get-url", "--all", remote).splitlines())
            for url in urls:
                lines = git("ls-remote", "--", url, "HEAD", "refs/heads/*", "refs/tags/*").splitlines()
                tips = {line.split("\t")[0] for line in lines}
                # Exclude every advertised history. If HEAD disappears, at least one includes it.
                if tips and not git("--no-replace-objects", "rev-list", "-1", head, "--stdin",
                                    data="".join("^" + oid + "\n" for oid in tips).encode()):
                    raise ValueError(PUBLISHED)
        except ValueError as error:
            if str(error) == PUBLISHED:
                raise
            raise ValueError('Не удалось проверить сервер. Выполните "Получить" и повторите попытку.') from None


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
        self.changes = self.status()

    def status(self):
        rows = self.git("--no-optional-locks", "status", "--porcelain", "--no-renames", "-z",
                        "--untracked-files=all", "--ignore-submodules=none", errors="strict")
        return {row[3:]: row[:2] for row in rows.split("\0") if row}

    def outside(self, path):
        return (not path.startswith(self.prefix) or not self.in_project(path[len(self.prefix):])
                or is_service_path(Path(path)) or path.endswith("/"))

    def blocked(self):
        markers = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge",
                   "sequencer", "index.lock", "BISECT_START")
        if any((self.directory / name).exists() for name in markers) or self.pending():
            return BUSY
        if self.workspace.busy():
            return "Дождитесь завершения операции платформы 1С"
        return ""

    def references(self, value, ref):
        """Use exact full names. Never interpret a tag or a remote ref as a checkout target."""
        fields = "%(refname)%00%(objectname)%00%(*objectname)%00%(worktreepath)%00%(symref)"
        rows = self.git("for-each-ref", "--format=" + fields, "refs/heads", "refs/tags", "refs/remotes")
        matches = {}
        for line in rows.splitlines():
            name, oid, peeled, worktree, symref = line.split("\0")
            if not symref and (peeled or oid) == value and (not ref or name == ref):
                matches[name] = (oid, worktree)
        if ref and ref not in matches:
            raise ValueError(STALE)
        return matches

    def overwrite_reason(self, command, *revisions):
        # Ignored files do not make status dirty. A merge can still overwrite them.
        paths = self.git(command, "--no-renames", "--name-only", "-z", *revisions, "--", errors="strict").split("\0")
        ignored = self.git("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z",
                           errors="strict")
        protected = {Path(name) for name in ignored.split("\0") if name}
        for name in paths:
            if not name:
                continue
            path = Path(name)
            if is_service_path(path) or path in protected or not protected.isdisjoint(path.parents):
                return "Изменения затрагивают служебные или игнорируемые файлы"
        return ""

    def options(self, body):
        from git_history import commit_hash

        value = commit_hash(body.get("hash"))
        if self.git("cat-file", "-t", value).strip() != "commit":
            raise ValueError("Выберите коммит.")
        refs = self.references(value, body.get("ref"))
        local = {key: pair for key, pair in refs.items() if key.startswith(("refs/heads/", "refs/tags/"))}
        choices = [key for key, (_, used) in local.items() if not used]
        ref = body.get("ref") or (choices[0] if len(choices) == 1 else "")
        used = local.get(ref, ("", ""))[1]
        tag = ref.startswith("refs/tags/")
        branch = ref.startswith("refs/heads/")
        ref_reason = ("Выберите ветку или метку слева" if ref not in local else
                      "Текущая ветка" if ref == "refs/heads/" + self.branch else
                      "Ветка открыта в другом рабочем дереве" if used else "")
        included = self.head and not self.git("rev-list", "-1", value, "--not", self.head, "--")
        busy = self.blocked()
        clean = busy or (DIRTY if self.changes else "")
        attached = "" if self.branch and self.head else "Сначала перейдите на ветку"
        parents = self.git("show", "-s", "--format=%P", "--no-show-signature", value, "--").split()
        single = clean or attached or ("У слияния несколько родителей" if len(parents) > 1 else "")
        shallow = self.git("rev-parse", "--is-shallow-repository").strip() == "true"
        if shallow and not parents:
            single = single or "Нужна полная история"
        switch = clean or ref_reason or ("" if branch else "Выберите ветку")
        if not switch and self.head:
            switch = self.overwrite_reason("diff", self.head, value)
        if not single:
            single = self.overwrite_reason("diff-tree", "--root", "--no-commit-id", "-r", value)
        amend = busy or attached or self.amend_reason(value, shallow)
        reasons = dict(branch=clean, tag=clean, switch=switch,
                       delete=clean or attached or ref_reason or ("" if included else "Коммит ещё не в текущей ветке"),
                       pick=single or ("Коммит уже в текущей ветке" if included else ""),
                       revert=single or ("" if included else "Коммита нет в текущей ветке"), amend=amend)
        index = self.git("diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "-z") if not amend else ""
        token = sha256(repr((self.top, self.branch, self.head, value, ref, local.get(ref), index)).encode()).hexdigest()
        message = self.git("show", "-s", "--no-show-signature", "--encoding=UTF-8", "--format=%B", value, "--")
        return dict(token=token, reasons=reasons, branch=self.branch, ref=ref, tag=tag,
                    message=message.rstrip("\n"), staged=list(self.changes) if not amend else [])

    def amend_reason(self, value, shallow):
        if value != self.head:
            return "Выберите последний коммит"
        if shallow:
            return "Нужна полная история"
        if any(code[1] != " " for code in self.changes.values()):
            return "Есть изменения вне индекса"
        if any(self.outside(path) for path in self.changes):
            return "В индексе есть файлы вне проекта"
        if self.git("for-each-ref", "--contains", value, "--count=1", "--format=%(refname)", "refs/remotes"):
            return PUBLISHED
        return ""

    def action(self, body):
        action = body.get("action")
        options = self.options(body)
        reason = options["reasons"].get(action, "Неизвестная операция Git")
        if reason:
            raise ValueError(reason)
        if body.get("token") != options["token"]:
            raise ValueError(STALE)
        value = body["hash"]
        name = options["ref"].split("/", 2)[-1]
        if action in ("switch", "delete"):
            self.git("check-ref-format", options["ref"])
            if name.startswith("-"):
                raise ValueError("Проверьте имя ветки или метки.")
        if action in ("branch", "tag"):
            name = body.get("name")
            if not isinstance(name, str) or not name.isprintable() or name.startswith("-") or name == "HEAD":
                raise ValueError("Укажите имя ветки или метки.")
            self.git("check-ref-format", ("refs/heads/" if action == "branch" else "refs/tags/") + name)
            if action == "branch":
                self.git("branch", "--", name, value)
            else:
                self.git("tag", "-m", name, "--", name, value)
        elif action == "switch":
            self.git("switch", "--no-guess", "--no-overwrite-ignore", "--", name)
        elif action == "delete":
            self.git("tag" if options["tag"] else "branch", "-d", "--", name)
        elif action == "amend":
            message = body.get("message")
            if not isinstance(message, str) or not message.strip() or "\0" in message:
                raise ValueError("Введите сообщение коммита.")
            check_remote(self.git, self.head)
            checked = Operations(self.workspace, self.original_git, self.in_project).options(body)
            if checked["reasons"]["amend"] or checked["token"] != options["token"]:
                raise ValueError(STALE)
            self.git("commit", "--amend", "-F", "-", data=message.encode())
        else:
            return self.attempt(action, COMMANDS[action], "--no-edit", value)
        return {}

    def stash(self, body):
        op = body["op"]
        reason = self.blocked()
        if reason or not self.head:
            raise ValueError(reason or "Сначала создайте коммит.")
        if op == "stash":
            if not self.changes or any(self.outside(p) for p in self.changes):
                raise ValueError("Нужны изменения только в выбранном проекте.")
            message = body.get("message", "")
            if not isinstance(message, str) or "\0" in message:
                raise ValueError("Проверьте сообщение.")
            self.git("stash", "push", "--include-untracked", *(["-m", message] if message else []),
                     "--", self.prefix or ".")
            return {}
        ref = body.get("ref")
        if not isinstance(ref, str) or not re.fullmatch(r"stash@\{\d+\}", ref):
            raise ValueError("Выберите сохранённые изменения.")
        value = self.git("rev-parse", "--verify", ref).strip()
        if value != body.get("stashHash", value):
            raise ValueError(STALE)
        if op == "stashDrop":
            self.git("stash", "drop", ref)
            return {}
        if self.changes:
            raise ValueError(DIRTY)
        reason = self.overwrite_reason("diff", value + "^1", value)
        if reason:
            raise ValueError(reason)
        return self.attempt("stash", "stash", "apply", value)

    def fingerprint(self, changes):
        from git_workspace import file_stamps

        stamps = file_stamps(self.top / name for name in changes)
        index = self.git("diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "-z")
        return sha256(repr((changes, stamps, index)).encode()).hexdigest()

    def attempt(self, action, *args):
        try:
            self.git(*args)
            return {}
        except ValueError:
            conflicts = self.conflicts()
            if not conflicts and not (self.directory / "CHERRY_PICK_HEAD").exists():
                raise
            changes = self.status()
            path = next((p[len(self.prefix):] for p in conflicts if p and not self.outside(p)), "")
            pending = dict(action=action, id=uuid4().hex, path=path, files=conflicts)
            if action == "stash":
                pending["stash"] = args[-1]
            self.workspace.git_pending = getattr(self.workspace, "git_pending", {})
            self.workspace.git_pending[self.top] = (self.head, self.branch, pending, self.fingerprint(changes))
            return dict(pending=pending)

    def conflicts(self):
        return [p for p in self.git("diff", "--name-only", "--diff-filter=U", "-z").split("\0") if p]

    def pending(self):
        record = getattr(self.workspace, "git_pending", {}).get(self.top)
        if not record:
            return None
        pending = record[2]
        marker = {"pick": "CHERRY_PICK_HEAD", "revert": "REVERT_HEAD"}.get(pending["action"])
        if record[:2] != (self.head, self.branch) or (marker and not (self.directory / marker).exists()):
            del self.workspace.git_pending[self.top]
            return None
        changed = self.fingerprint(self.changes) != record[3]
        return dict(pending, files=self.conflicts(), abortReason="После конфликта файлы изменились" if changed else "")

    def finish(self, body):
        pending = self.pending()
        if not pending or pending["id"] != body.get("pendingId"):
            raise ValueError(STALE)
        action = pending["action"]
        abort = body["op"] == "abortHistory"
        if abort and pending["abortReason"]:
            raise ValueError(pending["abortReason"])
        if not abort and pending["files"]:
            raise ValueError("Разрешите конфликты и добавьте файлы в индекс.")
        if action != "stash":
            self.git(COMMANDS[action], "--abort" if abort else "--continue")
        elif abort:
            # Stash has no --abort. The tree was clean and the exact conflict snapshot still matches.
            # Applying .gitignore can expose pre-existing files as untracked. Only the third
            # parent of the stash identifies untracked files that Git actually brought back.
            parent = self.git("rev-parse", "--revs-only", pending["stash"] + "^3").strip()
            saved = set(self.git("ls-tree", "-r", "--name-only", "-z", parent, "--").split("\0")) if parent else set()
            new = [name for name, code in self.changes.items() if code == "??" and name in saved]
            tracked = [name for name, code in self.changes.items() if code != "??"]
            paths = ("--pathspec-from-file=-", "--pathspec-file-nul")
            if new:
                self.git("add", "-N", *paths, data="\0".join(new).encode())
            self.git("restore", "--source=HEAD", "--staged", "--worktree", *paths,
                     data="\0".join(tracked + new).encode())
        del self.workspace.git_pending[self.top]
        return {}

    def execute(self, body):
        op = body["op"]
        if op == "historyOptions":
            return self.options(body)
        if op == "historyAction":
            return self.action(body)
        if op in ("abortHistory", "finishHistory"):
            return self.finish(body)
        return self.stash(body)
