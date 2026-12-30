"""Workspace Git operations. Only registered project roots are accepted."""

from language import tr
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import nullcontext, suppress
from datetime import datetime, timedelta, timezone
from hashlib import file_digest, sha256
import shutil
import json
import os
from pathlib import Path
import re
import subprocess
from threading import Lock
from time import monotonic, time_ns
from uuid import uuid4
from weakref import WeakValueDictionary

import git_ops
import storage
from git_command import git_command, matches_pointer, read_prefix, read_settings, status_rows, worktree_root
from git_connection import RULES, connect, project_folder, repository
from git_publish import create_github, creation_offer
from object_kinds import GENERAL, LABELS, plural
from reader_core import GIT_WORKER
from source_git import repository_address
from sources import encode_text, external_bin, git_excluded
from storage import EXTERNAL_FOLDER_MARKER, add_ignore_rules, temporary_directory, workspace_method

SERVICE = {"status", "fileDiff", "stage", "unstage", "commit", "push", "create", "switch"}
READ = {"pushInfo", "capabilities", "status", "files", "fileDiff", "diff", "patch", "compare", "blame", "historyOptions",
        "filePair", "moduleHead"}
TIMEOUT = 120
LIMIT = 8 * 1024 * 1024
STATUS_LIMIT = 64 * 1024 * 1024
FOLDERS = {plural(kind): kind for kind in LABELS}
_fetch_locks = WeakValueDictionary()
_fetch_guard = Lock()


class Cancelled(Exception):
    """The page no longer needs the answer."""


def run_until(gone, args, data, options, limit):
    """Threads serve the pipes, so Git is stopped in time whatever it is waiting for. The output ends just after the limit."""
    pipe = subprocess.PIPE
    with subprocess.Popen(args, stdin=pipe, stdout=pipe, stderr=pipe, **options) as process, ThreadPoolExecutor(3) as pool:
        def feed():
            # Git may end without reading all of it.
            with suppress(OSError), process.stdin:
                process.stdin.write(data)
        try:
            pool.submit(feed)
            output, error = pool.submit(process.stdout.read, limit + 1), pool.submit(process.stderr.read)
            deadline = monotonic() + TIMEOUT
            while True:
                pending = wait((output, error), 0.1).not_done
                if output.done() and len(output.result()) > limit:
                    process.stdout.close()  # Nothing may wait for a reader of the rest.
                    return subprocess.CompletedProcess(args, 0, output.result(), b"")
                if not pending:
                    return subprocess.CompletedProcess(args, process.wait(), output.result(), error.result())
                if gone():
                    raise Cancelled
                if monotonic() > deadline:
                    raise subprocess.TimeoutExpired(args, TIMEOUT)
        finally:
            process.kill()


def run(root, args, data=None, worker=False, diff=False, limit=LIMIT, gone=None, index=None, errors="replace",
        english=False, identities=None, work_base=None, output=None, project_sources=False):
    if work_base:
        # A staged deletion hides the working file from git diff. Use a private index for this pair.
        with temporary_directory(prefix="git-pair-") as folder:
            index = Path(folder) / "index"
            run(root, ["--no-optional-locks", "read-tree", work_base], gone=gone, index=index)
            return run(root, args, gone=gone, index=index)
    try:
        if worker in READ:
            prefix, env = read_prefix(worktree_root(root), True)
            args = [*prefix, "--literal-pathspecs"]
        elif project_sources:
            # 重导入时旧目录可能尚未删完。只允许这里的固定路径表达式，用户路径仍按字面处理。
            pattern = ":(exclude,glob,icase)**/" + storage.REMOVAL_PATTERN + "*"
            args, env = git_command(root, [*args, "--", ".", pattern, pattern + "/**"])
        else:
            args, env = git_command(root, ["--literal-pathspecs", *args])
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(tr("Не удалось прочитать настройки Git.")) from None
    env.update(GIT_EDITOR="true", GIT_MERGE_AUTOEDIT="no")
    if english:
        env["LC_ALL"] = "C"
    if index:
        # A separate index: the one of the repository stays as it is.
        env["GIT_INDEX_FILE"] = str(index)
    if identities:
        for role in ("author", "committer"):
            value = identities.get(role)
            if role not in identities:
                continue
            match = isinstance(value, str) and re.fullmatch(r"([^<>]+) <([^<>\s]+)>", value)
            if not match or not value.isprintable() or not match[1].strip():
                raise ValueError(tr("Укажите имя и почту в формате Имя <email>."))
            env[f"GIT_{role.upper()}_NAME"] = match[1].strip()
            env[f"GIT_{role.upper()}_EMAIL"] = match[2]
    if worker:
        if not GIT_WORKER.is_file():
            raise ValueError(tr("Не найден модуль Git. Проверьте сборку IDE."))
        args = [GIT_WORKER, *args]
    try:
        options = dict(cwd=root, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        result = (run_until(gone, args, data or b"", options, limit) if gone else
                  subprocess.run(args, input=data or b"", stdout=output or subprocess.PIPE,
                                 stderr=subprocess.PIPE, timeout=TIMEOUT, **options))
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(tr("Не удалось запустить Git или превышено время ожидания. Обновите состояние.")) from None
    if result.returncode and not (diff and result.returncode == 1):
        error = (result.stderr or result.stdout or b"").decode("utf8", "replace")
        raise ValueError(safe_error(error))
    if output is not None:
        return
    if len(result.stdout) > limit:
        raise ValueError(tr("Ответ Git больше {value} МБ.", {'value': format(limit // (1024 * 1024))}))
    return result.stdout.decode("utf8", errors) if errors else result.stdout


def initialize_project(project, initial_commit):
    """Only called for a freshly published source tree, never for an attached project."""
    folder = project_folder(project)
    root = repository(folder)
    created = root is None
    if created:
        run(folder, ["init", "-q", "--template="])
        run(folder, ["symbolic-ref", "HEAD", "refs/heads/main"])
        with (folder / ".gitattributes").open("xb") as attributes:
            attributes.write(RULES[".gitattributes"])
        root = folder
        rules = RULES[".gitignore"].splitlines()
        if (folder / EXTERNAL_FOLDER_MARKER).is_file():
            # 保留共享目录的可移植标记，不能用通用规则重新忽略它。
            rules.remove(b"**/.BetterTools/")
        add_ignore_rules(folder / ".gitignore", [*rules, b"*.[eE][pP][fF]", b"*.[eE][rR][fF]"])
    result = dict(root=str(root), created=created)
    if initial_commit:
        # 用户索引只在提交成功后更新，避免作者信息缺失或钩子拒绝时留下暂存文件。
        if run(folder, ["diff", "--cached", "--name-only", "--", "."]):
            raise ValueError(tr("В индексе уже есть изменения этого проекта."))
        with temporary_directory(prefix="git-template-") as temp:
            index = Path(temp) / "index"
            run(folder, ["add"], index=index, project_sources=True)
            run(folder, ["commit", "--only", "-m", "Начальный шаблон " + project["label"]], index=index, project_sources=True)
        result["commit"] = run(folder, ["rev-parse", "HEAD"]).strip()
        run(folder, ["reset", "-q", result["commit"]], project_sources=True)
    return result


def safe_error(text):
    return re.sub(r"(?:https?|ssh)://\S+", tr("[адрес]"), text.strip())[:1200] or tr("Ошибка Git")


def file_stamps(paths, *, content=False):
    values = []
    for path in paths:
        try:
            if content:
                if not path.is_file() or path.resolve() != path:
                    raise FileNotFoundError
                with storage.open_shared(path) as stream:
                    values.append(file_digest(stream, "sha256").hexdigest())
            info = os.stat(path)
            values.append(f"{info.st_mtime_ns}.{info.st_ino}.{info.st_size}")
        except OSError:
            values.append("-")
    return " ".join(values)


def restore_stamp(path):
    # On Windows ctime denotes creation, not modification. Also hash on coarse
    # filesystems and while another write could still fall in the same clock tick.
    if os.name == "posix":
        try:
            info = path.stat()
        except OSError:
            return "-"
        if info.st_ctime_ns % 1_000_000 and info.st_ctime_ns < time_ns() - 1_000_000_000:
            return f"stat:{info.st_dev}.{info.st_ino}.{info.st_size}.{info.st_mtime_ns}.{info.st_ctime_ns}"
    return file_stamps([path], content=True)


def tree_stamps(workspace):
    """The source watcher skips .git. A checkout or commit need not touch any sources."""
    stamps = {}
    for root, directory in set(workspace.git_paths.values()):
        if root is None:
            continue
        stamps[str(root)] = file_stamps(directory / name for name in ("HEAD", "index", "logs/HEAD"))
    return stamps


def tree_marks(path, external):
    """Keys for file rows, their descriptors and groups, even when the object no longer exists."""
    yield path
    parts = path.split("/")
    base = ""
    if external:
        yield external.name
        base = parts.pop(0) + "/"
    elif parts[0] == "Ext":
        yield "General"
        yield "Configuration.xml"
    elif parts[0] in FOLDERS:
        kind = FOLDERS[parts[0]]
        if kind in GENERAL:
            yield "General"
        elif kind in ("DocumentNumerator", "Sequence"):
            yield "Document"
    while len(parts) >= 2 and parts[0] in FOLDERS:
        folder, name, *parts = parts
        yield base + FOLDERS[folder]
        base += folder + "/" + name.removesuffix(".xml")
        yield base + ".xml"
        base += "/"


def tree_status(root, projects):
    """One NUL-delimited snapshot. A move marks both the old and the new branch."""
    scopes = {}
    for project in projects:
        folder = project_folder(project)
        prefix = folder.relative_to(root).as_posix()
        external = Path(project["path"]) if project["kind"] == "external" else None
        scopes[project["id"]] = ("" if prefix == "." else prefix + "/", external)
    paths = {prefix or "." for prefix, _ in scopes.values()}
    output = run(root, ["--no-optional-locks", "status", "--porcelain=v2", "--branch", "--no-ahead-behind",
                        "--untracked-files=all", "--no-renames", "-z", "--", *paths],
                 limit=STATUS_LIMIT)
    branch = oid = ""
    for row in output.split("\0", 2)[:2]:
        if row.startswith("# branch.head "):
            branch = row.removeprefix("# branch.head ")
        elif row.startswith("# branch.oid "):
            oid = row.removeprefix("# branch.oid ")[:7]
    files = [name for _, name in status_rows(root, output)
             if not name.endswith("/") and not git_excluded(root / name)]
    result = {}
    for key, (prefix, external) in scopes.items():
        nested = tuple(other for other, obj in scopes.values() if not obj and other != prefix and other.startswith(prefix))
        marks = set()
        count = 0
        for name in files:
            if not name.startswith(prefix) or name.startswith(nested):
                continue
            rel = name[len(prefix):]
            if external and rel != external.name and not rel.startswith(external.stem + "/"):
                continue
            count += 1
            marks.update(tree_marks(rel, external))
        result[key] = dict(folder=root.name, branch=oid if branch == "(detached)" else branch,
                           count=count, marks=list(marks))
    return result


def navigator(workspace, body):
    # Snapshot the bindings only. Reading Git must never hold the editor's write lock.
    with workspace.guard:
        if workspace.state["revision"] != body.get("revision"):
            return {}
        groups = {}
        for project in workspace.state["projects"]:
            paths = workspace.git_paths.get(project_folder(project))
            if paths and paths[0] and str(paths[0]) in body["roots"]:
                groups.setdefault(paths, []).append(project)
    result = {}
    for (root, directory), projects in groups.items():
        try:
            if not (directory / "index.lock").exists() and root.resolve(strict=True) == root:
                result.update(tree_status(root, projects))
        except (OSError, ValueError):
            result.update({p["id"]: None for p in projects})
    return result


def file_path(root, name, *, literal=False):
    if (not isinstance(name, str) or not name.isprintable() or any(c in name for c in (":\\" if literal else ":\\*?[]"))
            or any(part in ("", ".", "..") or part.rstrip(" .") != part or part.lower() == ".git"
                   for part in name.split("/"))):
        raise ValueError(tr("Выберите файл внутри проекта"))
    target = root / name
    if git_excluded(target):
        if external_bin(target):
            raise ValueError(tr("Файлы сборки в bin исключены из операций Git."))
        raise ValueError(tr("Служебный файл исключён из операций Git."))
    if target.resolve() != target or target.is_dir():
        raise ValueError(tr("Укажите файл без символических ссылок"))
    return name


def name_arg(value):
    if not isinstance(value, str) or not value or value.startswith("-") or not value.isprintable():
        raise ValueError(tr("Укажите имя ветки или ссылку Git"))
    return value


def push_urls(git, remote):
    return git("remote", "get-url", "--push", "--all", name_arg(remote)).splitlines()


def push_target(git, remote):
    urls = push_urls(git, remote)
    if len(urls) != 1:
        return dict(name=remote, url="", stamp=None)
    url = urls[0]
    display = re.sub(r"^(\w+://)[^/]*@", r"\1", url).split("?")[0].split("#")[0]
    return dict(name=remote, url=display, stamp=sha256(url.encode()).hexdigest())


def push_info(git):
    head = git("rev-parse", "--revs-only", "HEAD").strip()
    branch = git("branch", "--show-current").strip()
    remote = target = ""
    if branch and head:
        upstream = git("for-each-ref", "--format=%(upstream:remotename)%00%(upstream:remoteref)",
                       "refs/heads/" + branch).strip()
        remote, _, target = upstream.partition("\0")
    return dict(head=head, branch=branch, tracking=remote, target=target.removeprefix("refs/heads/"),
                remotes=[push_target(git, name) for name in git("remote").splitlines()])


def check_source(git, body):
    head = git("rev-parse", "--revs-only", "HEAD").strip()
    source = git("branch", "--show-current").strip()
    if not head or head != body.get("head", head) or source != body.get("source", source):
        raise ValueError(tr("HEAD изменился. Заново откройте окно отправки."))
    return source


def push_address(git, body):
    remote = name_arg(body["remote"])
    if "address" in body:
        address, _ = repository_address(body["address"])
        if remote not in git("remote").splitlines():
            git("check-ref-format", "refs/remotes/" + remote + "/HEAD")
            if git("ls-remote", "--get-url", "--", address).strip() != address:
                raise ValueError(tr("Git подменяет адрес. Сначала настройте репозиторий и проверьте адрес отправки."))
            return address, False
        expected = sha256(address.encode()).hexdigest()
    else:
        if remote not in git("remote").splitlines():
            raise ValueError(tr("Выберите удалённый репозиторий."))
        expected = body.get("stamp")
    urls = push_urls(git, remote)
    if len(urls) != 1:
        raise ValueError(tr("Для отправки выберите репозиторий с одним адресом push."))
    if expected is not None and sha256(urls[0].encode()).hexdigest() != expected:
        raise ValueError(tr("Адрес репозитория изменился или имя занято. Заново откройте окно отправки."))
    return urls[0], True


def push_head(git, body):
    remote = name_arg(body["remote"])
    branch = name_arg(body["branch"])
    try:
        git("check-ref-format", "refs/heads/" + branch)
    except ValueError:
        raise ValueError(tr("Укажите корректное имя целевой ветки Git.")) from None
    source = check_source(git, body)
    address, exists = push_address(git, body)
    offer = creation_offer(git, address)
    if "createRemote" in body:
        if not offer or offer != body["createRemote"]:
            raise ValueError(tr("Состояние репозитория изменилось. Проверьте адрес и повторите отправку."))
    elif offer:
        return dict(offer=offer)

    created = False
    try:
        check_source(git, body)
        if not exists:
            git("remote", "add", remote, address)
        if push_urls(git, remote) != [address]:
            raise ValueError(tr("Изменился адрес отправки."))
        if offer and offer["method"] == "github":
            create_github(offer, body.get("visibility"))
            created = True
            check_source(git, body)
            if push_urls(git, remote) != [address]:
                raise ValueError(tr("Изменился адрес отправки."))
        track = ["--set-upstream"] if source and body.get("track") is True else []
        git("push", "--no-follow-tags", *track, "--", remote, "HEAD:refs/heads/" + branch)
    except ValueError as exc:
        saved = tr("Проект создан на GitHub. ") if created else ""
        if offer and offer["method"] == "push":
            saved = tr("Проверьте разрешение на создание проекта при первом push и доступ к группе. ")
        raise ValueError(tr("{saved}Не удалось отправить HEAD. {str}", {'saved': saved, 'str': (str(exc))})) from None
    return {}


def blame(git, file, path, body, gone):
    def read(*args, **options):
        try:
            return git("--no-optional-locks", *args, gone=gone, **options)
        except ValueError:
            raise ValueError(tr("Не удалось прочитать историю файла в Git.")) from None

    if file.suffix.lower() not in (".bsl", ".xml") or not file.is_file():
        raise ValueError(tr("Нет истории файла в Git."))
    if read("rev-parse", "--is-shallow-repository").strip() != "false":
        raise ValueError(tr("Нужна полная история Git."))
    text = body.get("text")
    if not isinstance(text, str) or len(text) > LIMIT or text.count("\n") > 100000:
        raise ValueError(tr("Файл слишком большой для просмотра истории строк."))
    with file.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if b"\0" in raw or "\0" in text or len(raw) > LIMIT:
        raise ValueError(tr("История доступна только для текстовых файлов до 8 МБ."))
    data = encode_text(raw, text)
    if len(data) > LIMIT:
        raise ValueError(tr("Файл больше 8 МБ."))
    # An unchanged file keeps its mixed line endings. Monaco also counts a lone CR as a line, Git does not.
    if b"\r" not in raw.replace(b"\r\n", b"") and data == encode_text(raw, raw.decode("utf-8-sig")):
        data = raw
    if not read("ls-tree", "HEAD", "--", path):
        raise ValueError(tr("Файла ещё нет в последнем коммите Git."))
    # Incremental output contains ranges in arbitrary order and no source text.
    result = read("blame", "--incremental", "--contents", "-", "--", path, data=data)
    ranges, commits = [], {}
    for match in re.finditer(r"^([0-9a-f]{40,64}) \d+ (\d+) (\d+)$", result, re.M):
        sha, start, count = match.groups()
        if sha.strip("0"):
            commits[sha] = None
        else:
            sha = ""
        ranges.append([int(start), int(count), sha])
    if commits:
        # One batch, including the full body of each message, even for a long history.
        details = read("log", "--no-walk=unsorted", "--no-show-signature", "--no-notes", "-z",
                       "--encoding=UTF-8", "--format=%H%x00%aN%x00%aE%x00%at%x00%B", "--stdin",
                       data="\n".join(commits).encode("ascii"))
        fields = details.removesuffix("\0").split("\0")
        for i in range(0, len(fields), 5):
            sha, name, email, date, message = fields[i:i + 5]
            commits[sha] = dict(name=name, email=email, time=int(date), message=message.rstrip())
    return dict(ranges=ranges, commits=commits)


@workspace_method
def execute(workspace, body, *, gone=None):
    state = workspace.state
    if body.get("revision", state["revision"]) != state["revision"]:
        raise ValueError(tr("Состав проектов изменился. Обновите рабочую область."))
    project = workspace.require(state["projects"], body["project"])
    root = project_folder(project)
    if root.resolve(strict=True) != root:
        raise ValueError(tr("Изменился путь проекта."))
    if body["op"] in ("fetch", "pull"):
        common = run(root, ("rev-parse", "--git-common-dir")).rstrip("\n")
        directory = (root / common).resolve(strict=True)
        with _fetch_guard:
            lock = _fetch_locks.setdefault(directory, Lock())
        # Worktrees share remote refs. Take the repository lock first, then the writer only for pull.
        with lock, workspace.writer if body["op"] == "pull" else nullcontext():
            if state["revision"] != workspace.state["revision"] or root.resolve(strict=True) != root:
                raise ValueError(tr("Состав проектов изменился. Обновите рабочую область."))
            return _execute(workspace, body, project, root, gone)
    return _execute(workspace, body, project, root, gone)


def file_versions(root, body, scoped_file, git, revision):
    """None denotes a missing side, distinct from an empty file."""
    path = scoped_file(body.get("path"), literal=True)
    if body["op"] == "moduleHead" and not path.lower().endswith(".bsl"):
        raise ValueError(tr("Выберите модуль BSL"))
    if not path.lower().endswith((".bsl", ".xml", ".mdo")):
        raise ValueError(tr("Выберите файл BSL, XML или MDO"))

    source = body.get("source", "HEAD")
    if body["op"] == "filePair" and body.get("asPatch"):
        options = ["--no-ext-diff", "--no-textconv", "--no-color"]
        if source == "file":
            other = scoped_file(body.get("other"), literal=True)
            return dict(text=git("diff", "--no-index", *options, "--", other, path, diff=True))
        if source == ":staged":
            return dict(text=git("diff", "--cached", *options, "--", path))
        revisions = []
        if source == ":index":
            present = git("ls-files", "--", path)
        else:
            commit = git("rev-parse", "--verify", "--quiet", "HEAD", diff=True).strip() if source == "HEAD" else revision(source)
            present = commit and git("ls-tree", "-z", commit, "--", path)
            revisions.append(commit)
        if not present and (root / path).is_file():
            return dict(text=git("diff", "--no-index", *options, "--", "/dev/null", path, diff=True))
        if not present:
            raise ValueError(tr("Файл не найден"))
        uncached = revisions and (root / path).is_file() and not git("ls-files", "-z", "--", path)
        return dict(text=git("diff", *options, *revisions, "--", path, work_base=commit if uncached else None))

    def working(name):
        file = root / name
        if not file.is_file():
            return None
        with file.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError(tr("Файл больше 8 МБ."))
        return raw.decode("utf-8")

    def stored(ref):
        # Resolve the scoped path in the project directory, even for a nested project.
        if ref == ":index":
            record = git("ls-files", "--stage", "-z", "--", path)
            if not record:
                return None
            mode, oid, stage = record.partition("\t")[0].split()
            if stage != "0":
                raise ValueError(tr("В индексе есть конфликт. Выберите версию HEAD."))
        else:
            commit = git("rev-parse", "--verify", "--quiet", "HEAD", diff=True).strip() if ref == "HEAD" else revision(ref)
            if not commit:
                return None
            record = git("ls-tree", "-z", commit, "--", path)
            if not record:
                return None
            mode, _, oid = record.partition("\t")[0].split()
        if mode not in ("100644", "100755"):
            raise ValueError(tr("Укажите файл без символических ссылок"))
        return git("cat-file", "blob", oid, errors="strict")

    def text(value):
        if value is None:
            return None
        if "\0" in value:
            raise ValueError(tr("Двоичный файл. Сравнение текста недоступно."))
        return value.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")

    try:
        if body["op"] == "moduleHead":
            return {"text": text(stored("HEAD")) or ""}
        left = stored(":index") if source == ":staged" else working(path)
        if source == "file":
            right = working(scoped_file(body.get("other"), literal=True))
            if left is None or right is None:
                raise ValueError(tr("Файл не найден"))
        else:
            right = stored("HEAD" if source == ":staged" else source)
        if left is None and right is None:
            raise ValueError(tr("Файл не найден"))
        pair = dict(left=text(left), right=text(right))
        if left is not None and right is not None and pair["left"] == pair["right"]:
            summary = ""
            if source != "file":
                refs = ["--cached"] if source == ":staged" else [] if source == ":index" else [revision(source)]
                summary = git("diff", "--no-ext-diff", "--no-textconv", "--summary", "--numstat",
                              *refs, "--", path, english=True)
            if left != right and (source == "file" or (summary and not summary.startswith("0\t0\t"))):
                pair["note"] = tr("Текст совпадает. Отличаются BOM или переводы строк.")
            elif any(line.startswith(" mode change ") for line in summary.splitlines()):
                pair["note"] = tr("Текст совпадает. Отличаются права доступа.")
        return pair
    except UnicodeDecodeError:
        raise ValueError(tr("Файл не в кодировке UTF-8. Сравнение текста недоступно.")) from None


RESTORE_LIMIT = 20


def backup_index(git, staged, folder):
    # Spool one batch in workspace storage. Keep memory independent of the total blob size.
    folder.mkdir()
    spool = folder.parent / "batch"
    with spool.open("x+b") as stream:
        git("cat-file", "--batch", data="".join(oid + "\n" for oid in staged.values()).encode(), output=stream)
        stream.seek(0)
        for number, oid in staged.items():
            header = stream.readline(128).split()
            if len(header) != 3 or header[:2] != [oid.encode(), b"blob"] or not header[2].isdigit():
                raise ValueError(tr("Не удалось сохранить копию индекса Git."))
            remaining = int(header[2])
            with (folder / number).open("xb") as target:
                while remaining:
                    part = stream.read(min(remaining, 1024 * 1024))
                    if not part:
                        raise ValueError(tr("Не удалось сохранить копию индекса Git."))
                    target.write(part)
                    remaining -= len(part)
            if stream.read(1) != b"\n":
                raise ValueError(tr("Не удалось сохранить копию индекса Git."))
    spool.unlink()


def remove_backup(folder):
    # Windows 会把源文件的只读属性带到副本。只修改副本，清理失败时保留原来的错误。
    def retry(function, path, error):
        if function is os.unlink and isinstance(error[1], PermissionError) and not os.path.islink(path):
            os.chmod(path, 0o600)
            function(path)
        else:
            raise error[1]

    with suppress(OSError, ValueError):
        shutil.rmtree(folder, onerror=retry)


def finish_backup(backup):
    # 只按同一项目的完整清单计数，未完成或无法读取的备份不参与轮换。
    def manifest(path):
        return json.loads(storage.checked(path / "manifest.json").read_bytes())

    try:
        (backup / "complete").touch(exist_ok=False)
        project = manifest(backup)["project"]
        folders = list(backup.parent.iterdir())
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return
    copies = []
    for path in folders:
        if not re.fullmatch(r"\d{8}-\d{6}-\d{6}-[a-f0-9]{8}", path.name):
            continue
        with suppress(OSError, ValueError, KeyError, TypeError, RecursionError):
            if storage.checked(path / "complete").is_file():
                data = manifest(path)
                created = datetime.fromisoformat(data["created"])
                if data["project"] == project and created.tzinfo:
                    copies.append((created, path))
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    for created, path in sorted(copies)[:-RESTORE_LIMIT]:
        if created <= cutoff and path != backup:
            remove_backup(path)


def restore_head(git, paths, root, stamps, workspace):
    # A directory pathspec or a path missing in HEAD must never erase new files.
    head = git("rev-parse", "--verify", "--quiet", "HEAD", diff=True).strip()
    if not head:
        raise ValueError(tr("В репозитории ещё нет коммитов."))
    data = b"".join(path.encode("utf8") + b"\0" for path in paths)
    scope = paths if len(data) < 12000 else ["."]
    records = git("ls-tree", "-rz", head, "--", *scope, limit=STATUS_LIMIT, errors="strict")
    files = {row.partition("\t")[2]: row.partition("\t")[0].split()[-1]
             for row in records.split("\0") if row.startswith(("100644 ", "100755 "))}
    index = {}
    selected = set(paths)
    parents = {parent.as_posix() for path in paths for parent in Path(path).parents}
    # ls-files -- a/b 看不到索引里的文件 a。按顶层目录查询，再排除无关的同级路径。
    index_scope = {path.partition("/")[0] for path in scope}

    def index_state():
        return git("ls-files", "--stage", "-z", "--", *index_scope, limit=STATUS_LIMIT, errors="surrogateescape")

    previous = index_state()
    for row in previous.split("\0"):
        record, _, name = row.partition("\t")
        if name in parents or any(name[:m.start()] in selected for m in re.finditer("/", name)):
            raise ValueError(tr("Файлы или индекс изменились. Обновите состояние Git."))
        if name in selected:
            mode, oid, stage = record.split()
            if stage != "0":
                raise ValueError(tr("Сначала разрешите конфликт в файле {path}.", {"path": name}))
            if mode not in ("100644", "100755"):
                raise ValueError(tr("Укажите файл без символических ссылок"))
            index[name] = oid
    verified = {}
    for path in paths:
        file = root / path
        if file.is_symlink():
            raise ValueError(tr("Укажите файл без символических ссылок"))
        for parent in file.parents:
            if parent == root:
                break
            if parent.exists() and not parent.is_dir():
                raise ValueError(tr("Вместо папки найден файл {path}.", {"path": str(parent)}))
        if path not in files:
            raise ValueError(tr("В HEAD нет файла «{path}». Выбранные файлы не изменены.", {"path": path}))
        stamp = stamps.get(path) if isinstance(stamps, dict) else None
        verified[path] = file_stamps([file], content=True)
        current = restore_stamp(file) if isinstance(stamp, str) and stamp.startswith("stat:") else verified[path]
        if stamp != current or (file.exists() and (not file.is_file() or verified[path] == "-")):
            raise ValueError(tr("Файл {path} изменился. Обновите состояние Git.", {"path": path}))

    now = datetime.now(timezone.utc)
    backup = storage.checked(workspace.runtime / "git-restore" / (now.strftime("%Y%m%d-%H%M%S-%f-") + uuid4().hex[:8]))
    names = {str(i): path for i, path in enumerate(paths, 1)}
    staged = {i: index[path] for i, path in names.items() if path in index and index[path] != files[path]}

    def unchanged():
        return (previous == index_state()
                and all(not (root / path).is_symlink() and verified[path] == file_stamps([root / path], content=True)
                        for path in paths))

    backup.mkdir(parents=True)
    try:
        for number, path in names.items():
            file = root / path
            if file.is_file():
                target = backup / "worktree" / number
                target.parent.mkdir(exist_ok=True)
                storage.copy_exclusive(file, target)
        if staged:
            backup_index(git, staged, backup / "index")
        storage.write_json(backup / "manifest.json", dict(project=str(root), created=now.isoformat(), paths=names))
        if not unchanged():
            raise ValueError(tr("Файлы или индекс изменились. Обновите состояние Git."))
    except Exception:
        remove_backup(backup)
        raise
    try:
        git("restore", "--source=" + head, "--staged", "--worktree", "--overlay",
            "--pathspec-from-file=-", "--pathspec-file-nul", data=data)
    except ValueError as error:
        same = False
        with suppress(OSError, ValueError):
            same = unchanged()
        if same:
            remove_backup(backup)
            raise
        finish_backup(backup)
        raise ValueError(tr("Часть файлов и индекс могли измениться. Копия сохранена в {path}. {error}",
                            {"path": str(backup), "error": str(error)})) from None
    # A successful restore may also have been a no-op. Never discard a copy
    # if we cannot confirm that both the files and the index stayed intact.
    if not staged:
        with suppress(OSError, ValueError):
            if unchanged():
                remove_backup(backup)
                return {}
    finish_backup(backup)
    return dict(backup=str(backup))


def _execute(workspace, body, project, root, gone):
    external = Path(project["path"]) if project["kind"] == "external" else None
    scope = [external.name, external.stem] if external else ["."]

    def in_project(name):
        return ((not external or name == external.name or name.startswith(external.stem + "/"))
                and not git_excluded(root / name))

    def scoped_file(name, *, literal=False):
        if not in_project(file_path(root, name, literal=literal)):
            raise ValueError(tr("Выберите файл внешней обработки или отчёта."))
        return name

    op = body["op"]
    if op not in READ:
        if workspace.busy():
            raise ValueError(tr("Дождитесь завершения операции платформы 1С."))
        if op not in ("stage", "unstage") and body.get("confirm") is not True:
            raise ValueError(tr("Подтвердите операцию Git"))

    def git(*args, **options):
        return run(root, args, **options)

    def revision(ref):
        return git("rev-parse", "--verify", "--end-of-options", name_arg(ref) + "^{commit}").strip()

    def checked_target(ref):
        commit = revision(ref)
        reason = git_ops.Operations(workspace, git, in_project).branch_overwrite_reason(commit, op)
        if reason:
            raise ValueError(reason)
        return commit

    if op in git_ops.OPS:
        return git_ops.Operations(workspace, git, in_project).execute(body)
    if op not in READ and op not in ("ours", "theirs", "stage", "stageProject", "unstage", "unstageProject"):
        if getattr(workspace, "git_pending", None) and op != "connect" and git_ops.Operations(workspace, git, in_project).pending():
            raise ValueError(tr(git_ops.BUSY))
    if op in ("filePair", "moduleHead"):
        return file_versions(root, body, scoped_file, git, revision)
    if op == "blame":
        path = scoped_file(body.get("path"), literal=True)
        return blame(git, root / path, path, body, gone)
    if op == "connect":
        return connect(workspace, project, body, run)
    if op == "pushInfo":
        return push_info(git)
    if op == "files":
        names = git("ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", *scope, limit=STATUS_LIMIT)
        return dict(files=[name for name in names.split("\0") if name and in_project(name)])
    if op == "capabilities":
        branches = git("branch", "--format=%(HEAD)%(refname:short)").splitlines()
        return dict(remote=bool(git("remote")), stash=bool(git("stash", "list", "-1")),
                    committed=bool(branches), otherBranch=any(not b.startswith("*") for b in branches))
    if op in ("stageProject", "unstageProject", "restoreHead") or (op in ("stage", "unstage") and "paths" in body):
        rows = body.get("paths")
        if not isinstance(rows, list) or not rows:
            raise ValueError(tr("Выберите файлы для изменения индекса."))
        paths = list(dict.fromkeys(scoped_file(name, literal=True) for name in rows))
        if op == "restoreHead":
            return restore_head(git, paths, root, body.get("stamps"), workspace)
        add = op in ("stageProject", "stage")
        if not add:
            # 重命名在面板只占一行，但取消暂存必须同时恢复同一项目中的旧路径。
            records = git("diff", "--cached", "--relative", "--name-status", "--find-renames",
                          "--diff-filter=R", "-z", "--", *scope, limit=STATUS_LIMIT).split("\0")
            chosen = set(paths)
            for old, new in zip(records[1::3], records[2::3], strict=True):
                if new in chosen and old not in chosen:
                    paths.append(scoped_file(old, literal=True))
        if op in ("stageProject", "unstageProject"):
            top = Path(git("rev-parse", "--show-toplevel").rstrip())
            if top != root and not git("rev-list", "--all", "-1"):
                # Only the first commit may include the wizard's exact, unmodified templates.
                for name, content in RULES.items():
                    rule = top / name
                    rel = os.path.relpath(rule, root)
                    if add:
                        if rule.is_file() and not rule.is_symlink() and rule.read_bytes() == content:
                            paths.append(rel)
                    elif git("ls-files", "-z", "--", rel) and git("show", ":" + name).encode() == content:
                        paths.append(rel)
        # Feed literal paths via stdin to avoid the Windows command-line limit and partial batches.
        args = ("add", "-A") if add else ("reset", "-q")
        git(*args, "--pathspec-from-file=-", "--pathspec-file-nul",
            data=b"".join(p.encode("utf8") + b"\0" for p in paths))
        return {}
    if op in ("stage", "unstage", "ignore", "restore", "compare", "fileDiff", "ours", "theirs") or body.get("path"):
        path = scoped_file(body.get("path"))
    # Git answers with nothing both for a file without changes and for a wrong name.
    if (op == "fileDiff" and not (root / path).is_file() and not git("ls-files", "--", path)
            and not git("diff", "--cached", "--name-only", "--", path)):
        raise ValueError(tr("Файл не найден"))
    if op in ("create", "switch"):
        git("check-ref-format", "--branch", name_arg(body["branch"]))
        if op == "switch":
            if warning := git_ops.check_switch(git):
                return warning
            checked_target("refs/heads/" + body["branch"])
    if op == "deleteBranch":
        branch = name_arg(body["branch"])
        git("check-ref-format", "--branch", branch)
        git("branch", "-d", "--", branch)
        return {}
    if op == "unstage" and not git("rev-list", "--all", "-1"):
        git("rm", "--cached", "--", path)
        return {}
    if op in SERVICE:
        if op == "commit":
            if not isinstance(body.get("message"), str) or not body["message"].strip():
                raise ValueError(tr("Введите сообщение коммита"))
            # Do not silently include staged files from adjacent projects.
            staged = git("diff", "--cached", "--name-only", "-z", "--no-renames", limit=STATUS_LIMIT).split("\0")
            prefix = git("rev-parse", "--show-prefix").strip()

            def permitted(name):
                if name.startswith(prefix) and in_project(name[len(prefix):]):
                    return True
                return (name in RULES and not git("rev-list", "--all", "-1")
                        and git("show", ":" + name).encode() == RULES[name])

            if not any(staged) or any(p and not permitted(p) for p in staged):
                raise ValueError(tr("Индекс пуст или содержит файлы вне проекта. Проверьте индекс репозитория."))
        result = json.loads(run(root, [], json.dumps(body).encode(), worker=op,
                                identities=body if op == "commit" else None,
                                limit=STATUS_LIMIT if op == "status" else LIMIT))
        if result.get("error"):
            raise ValueError(safe_error(result["error"]))
        if op == "fileDiff" and not result.get("text"):
            result["text"] = tr("Нет различий")
        if op == "status":
            for role in ("author", "committer"):
                with suppress(ValueError):
                    result[role] = git("var", f"GIT_{role.upper()}_IDENT").strip().rsplit(" ", 2)[0]
            for key in ("stagedChanges", "unstagedChanges"):
                result[key] = [row for row in result[key] if in_project(row["workspaceRelativePath"])
                               and not row["workspaceRelativePath"].endswith("/")]
            # With local filters disabled Git may compare a materialised LFS file to a pointer.
            changes = result["unstagedChanges"]
            lfs = "lfs" in read_settings(worktree_root(root)).drivers
            matches = {row["workspaceRelativePath"] for row in changes
                       if (oid := row.pop("indexOid", None)) and lfs
                       and matches_pointer(root / row["workspaceRelativePath"], oid)}
            if matches:
                changes[:] = [row for row in changes if row["workspaceRelativePath"] not in matches]
                for row in result["stagedChanges"]:
                    if row["workspaceRelativePath"] in matches:
                        row["y"] = " "
            changes.sort(key=lambda row: row["workspaceRelativePath"])
            candidates = {row["workspaceRelativePath"] for row in changes + result["stagedChanges"]
                          if not row.get("isUntracked") and not row.get("isConflicted") and row.get("x") not in ("A", "R")}
            result["stamps"] = {name: restore_stamp(root / name) for name in candidates}
            result["refs"] = git("for-each-ref", "--format=%(refname:short)", "refs/tags", "refs/remotes").splitlines()
            result["remotes"] = git("remote").splitlines()
            stashes = git("stash", "list", "--format=%H%x00%gd %s").splitlines()
            result["stashes"] = [row.partition("\0")[2] for row in stashes]
            result["stashHashes"] = [row.partition("\0")[0] for row in stashes]
            if getattr(workspace, "git_pending", None):
                result["pending"] = git_ops.Operations(workspace, git, in_project).pending()
        return result

    if op == "compare":
        other = scoped_file(body["other"])
        if not (root / path).is_file() or not (root / other).is_file():
            raise ValueError(tr("Файл не найден"))
        return {"text": git("diff", "--no-index", "--", other, path, diff=True)}
    if op in ("patch", "diff", "restore"):
        ref = body.get("ref", "HEAD")
        commit = None if ref == ":index" else revision(ref)
        if op == "restore":
            prefix = git("rev-parse", "--show-prefix").strip()
            git("cat-file", "-e", (commit or "") + ":" + prefix + path)
            git("restore", "--worktree", *([f"--source={commit}"] if commit else []), "--", path)
        else:
            args = ["diff"]
            if op == "patch":
                args.append("--binary")
            if commit:
                args.append(commit)
            text = git(*args, "--", *([path] if body.get("path") else scope))
            if not text and body.get("path") and not (root / path).is_file():
                raise ValueError(tr("Файл не найден"))
            return {"text": text}
    elif op in ("ours", "theirs"):
        if not git("ls-files", "-u", "--", path):
            raise ValueError(tr("В этом файле нет конфликта"))
        git("checkout", "--" + op, "--", path)
    elif op == "apply":
        if external:
            raise ValueError(tr("Применение патча доступно для конфигураций и расширений."))
        data = body["patch"].encode("utf8")
        git("apply", "--check", "-", data=data)
        git("apply", "-", data=data)
    elif op == "ignore":
        git("rev-parse", "--show-toplevel")
        ignore = root / ".gitignore"
        if ignore.is_symlink() or ignore.resolve() != ignore:
            raise ValueError(tr("Проверьте .gitignore"))
        with ignore.open("a", encoding="utf8", newline="\n") as out:
            out.write("\n/" + path + "\n")
    elif op == "remoteAdd":
        address, _ = repository_address(body["address"])
        git("remote", "add", name_arg(body["remote"]), address)
    elif op == "pushBranch":
        return push_head(git, body)
    elif op in ("fetch", "pull"):
        remote = body["remote"]
        if name_arg(remote) not in git("remote").splitlines():
            raise ValueError(tr("Выберите удалённый репозиторий"))
        if op == "fetch":
            git("fetch", remote)
        else:
            branch = name_arg(body["branch"])
            git("check-ref-format", "--branch", branch)
            ref = "refs/worktree/pull"
            try:
                git("fetch", "--no-write-fetch-head", remote, f"+refs/heads/{branch}:{ref}")
                git("merge", "--ff-only", checked_target(ref))
            finally:
                git("update-ref", "-d", ref)
    elif op == "reset":
        git("reset", "--mixed", revision(body["ref"]))
    elif op == "merge":
        git("merge", "--no-edit", checked_target(body["ref"]))
    elif op == "rebase":
        git("rebase", checked_target(body["ref"]))
    elif op in ("mergeAbort", "rebaseAbort", "rebaseContinue"):
        git("merge" if op == "mergeAbort" else "rebase", "--continue" if op == "rebaseContinue" else "--abort")
    else:
        raise ValueError(tr("Неизвестная операция Git"))
    return {}
