"""The history of a repository for the Git panel. Nothing here changes the repository."""

from language import tr
import os
from pathlib import Path
import re

from base_changes import ORDER, ROOT, part
from git_command import matches_pointer, read_settings
from git_connection import project_folder
from sources import git_excluded
from git_workspace import LIMIT, STATUS_LIMIT, file_path, file_stamps, run
from metadata import EXTRAS, MODULES
from object_kinds import KINDS, LABELS, plural
from storage import workspace_method

WORK = "work"  # The working copy as a side of a comparison.
HASH = re.compile("[0-9a-f]{40}(?:[0-9a-f]{24})?")
PAGE = 200
MAX_PAGE = 2000
MAX_FILES = 5000  # A first commit may add the whole configuration. The page says how many files are not shown.
FOLDERS = {plural(kind): kind for kind in KINDS}
FIRST = {"External": 0, "Configuration": 1}
GROUPS = {"External": tr.mark("Внешний объект"), "Configuration": tr.mark("Конфигурация")}


def commit_hash(value):
    if not isinstance(value, str) or not HASH.fullmatch(value):
        raise ValueError(tr("Укажите полный хеш коммита"))
    return value


def repository_path(value):
    if not isinstance(value, str) or not value or not value.isprintable() or value.startswith("/") or ".." in value.split("/"):
        raise ValueError(tr("Укажите путь внутри репозитория"))
    return value


def split_owner(rel, external=None):
    """Kind, name and description file of the metadata object that owns the file, None for other files."""
    if external:
        if rel == external.name or rel.startswith(external.stem + "/"):
            return "External", external.stem, external.name
        return None
    names = rel.split("/")
    if rel == ROOT or names[0] == "Ext" and len(names) > 1:
        return "Configuration", tr("Конфигурация"), ROOT
    kind = FOLDERS.get(names[0])
    if not kind or len(names) < 2 or len(names) == 2 and not names[1].endswith(".xml"):
        return None
    size = 2
    while kind == "Subsystem" and len(names) > size + 1 and names[size] == "Subsystems":
        size += 2
    owner = "/".join(names[:size]).removesuffix(".xml")
    return kind, ".".join(owner.split("/")[1::2]), owner + ".xml"


def part_titles(owner, rel):
    """The part of the object and its file: ("форма ФормаЭлемента", "форма ФормаЭлемента: модуль")."""
    if rel == owner:
        title = tr("свойства и состав") if owner == ROOT else tr("описание")
        return title, title
    key, title, kind = part(owner, rel)
    title = title[0].lower() + title[1:]
    if kind in ("bsl", "xml"):
        return title, title
    rest = rel[len(key):].removeprefix("/")
    known = {".xml": tr("описание"), "Ext/Form.xml": tr("макет"), "Ext/Form/Module.bsl": tr("модуль")}.get(rest)
    if not known:
        stem, _, suffix = rest.removeprefix("Ext/").rpartition(".")
        known = {"bsl": MODULES, "xml": EXTRAS}.get(suffix, {}).get(stem, rest)
        if known != rest:
            caption = tr(known)
            known = caption[0].lower() + caption[1:]
    return title, title + ": " + known


def composition(files, prefix, external=None):
    """Group the rows (status, path, previous path) by objects in the order of the navigator."""
    objects, other, outside = {}, [], []
    for index, (status, path, old) in enumerate(files):
        rel = path[len(prefix):] if path.startswith(prefix) else None
        owner = rel and split_owner(rel, external)
        if not owner:
            # The project of an external object is its own files, not the whole folder.
            (other if rel is not None and not external else outside).append(index)
            continue
        kind, name, descriptor = owner
        item = objects.setdefault(descriptor, dict(
            kind=kind, name=name, path=descriptor, title=tr(KINDS.get(kind, "")), group=tr(LABELS.get(kind) or GROUPS[kind]),
            status="M", was="", parts=[], files=[]))
        title, label = part_titles(descriptor, rel)
        if title not in item["parts"]:
            item["parts"].append(title)
        item["files"].append(dict(index=index, label=label))
        if rel == descriptor:
            item["status"] = status
            before = split_owner(old[len(prefix):], external) if old.startswith(prefix) else None
            if status == "R" and before and before[1] != name:
                item["was"] = before[1]
    rows = sorted(objects.values(), key=lambda item: (
        FIRST.get(item["kind"], 2), ORDER.get(item["kind"], 0), item["name"].casefold()))
    return dict(objects=rows, other=other, outside=outside)


def name_status(output, *, lfs_root=None, reverse=False):
    """For local LFS use --raw to get the commit blob and both modes in the same diff."""
    fields = iter(output.split("\0"))
    rows = []
    for status in fields:
        if status:
            old = next(fields)
            if lfs_root:
                before, after, left, right, status = status[1:].split()
                if (status == "M" and before == after and before.startswith("100")
                        and matches_pointer(lfs_root / old, right if reverse else left)):
                    continue
            # Another type of the file and a conflict are changes as well.
            rows.append((status[0], next(fields), old) if status[0] in "RC" else
                        ("M" if status[0] in "TU" else status[0], old, ""))
    return rows


def any_case(text):
    """Git ignores the case of Cyrillic letters only in some locales, so the pattern names both cases."""
    def letter(char):
        cases = dict.fromkeys((char.lower(), char.upper()))
        if char.isascii():
            return "\\" + char if char in "\\.^$*+?()[]{}|" else char
        return "(" + "|".join(cases) + ")" if len(cases) > 1 else char
    return "".join(map(letter, text))


def commit_rows(output):
    fields = output.split("\0")
    return [dict(hash=row[0], parents=row[1].split(), author=row[2], time=int(row[3]), subject=row[4])
            for row in zip(*[iter(fields)] * 5)]


ROW = "--format=%H%x00%P%x00%an%x00%ct%x00%s"
PLAIN = ("-z", "--encoding=UTF-8", "--no-show-signature")


class History:
    def __init__(self, workspace, body, gone):
        with workspace.guard:
            self.project = dict(workspace.require(workspace.state["projects"], body["project"]))
        self.workspace, self.gone = workspace, gone
        self.folder = project_folder(self.project)
        if self.folder.resolve(strict=True) != self.folder:
            raise ValueError(tr("Изменился путь проекта."))
        self.external = Path(self.project["path"]) if self.project["kind"] == "external" else None
        self.top = self.folder
        top, self.prefix = self.git("rev-parse", "--show-toplevel", "--show-prefix").split("\n")[:2]
        # Paths of the history start at the root of the repository.
        self.top = Path(top)

    def git(self, *args, **options):
        return run(self.top, ["--no-optional-locks", *args], gone=self.gone, **options)

    def refs(self, _):
        directory, common, shallow = self.git(
            "rev-parse", "--absolute-git-dir", "--git-common-dir", "--is-shallow-repository").splitlines()
        # The stamp is older than the answer: a change made meanwhile is noticed at the next poll.
        self.workspace.git_folders[self.project["id"]] = (Path(directory), self.top / common)
        current = stamp(self.workspace, self.project["id"])
        head = self.git("rev-parse", "--revs-only", "HEAD").strip()
        branch = self.git("branch", "--show-current").strip()
        refs, tracks, upstream = {}, {}, ""
        fields = "%(refname)%00%(symref)%00%(objecttype)%00%(objectname)%00%(*objecttype)%00%(*objectname)%00%(upstream)"
        for line in self.git("for-each-ref", "--format=" + fields + "%00%(upstream:track,nobracket)",
                             "refs/heads", "refs/remotes", "refs/tags", limit=STATUS_LIMIT, english=True).splitlines():
            name, symref, kind, value, target, peeled, tracked, track = line.split("\0")
            if symref or "commit" not in (kind, target):
                continue
            refs[name] = value if kind == "commit" else peeled
            if tracked and track != "gone":
                counts = dict(re.findall(r"(ahead|behind) (\d+)", track))
                tracks[name] = "↑" + counts.get("ahead", "0") + " ↓" + counts.get("behind", "0")
            if name == "refs/heads/" + branch:
                upstream = tracked
        ahead = behind = 0
        if head and upstream in refs:
            ahead, behind = map(int, self.git(
                "rev-list", "--left-right", "--count", head + "..." + refs[upstream], "--").split())
        return dict(stamp=current, head=head, branch=branch, shallow=shallow == "true", root=self.top.name,
                    prefix=self.prefix, upstream=upstream if upstream in refs else "", ahead=ahead, behind=behind,
                    refs=[dict(name=name, hash=value, track=tracks.get(name, "")) for name, value in refs.items()])

    def log(self, body):
        """One page. The tips are fixed by the page, so new commits do not move the next pages."""
        tips = [commit_hash(tip) for tip in body["tips"]]
        skip, limit = int(body.get("skip", 0)), min(MAX_PAGE, max(1, int(body.get("limit", PAGE))))
        if not tips:
            return dict(commits=[], more=False)
        filters = []
        text = " ".join(str(body.get("text") or "").split())
        author = " ".join(str(body.get("author") or "").split())
        if text:
            filters.append("--grep=" + any_case(text))
        if author:
            filters.append("--author=" + any_case(author))
        for name, time in (("since", "00:00:00"), ("until", "23:59:59")):
            if value := body.get(name):
                if not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
                    raise ValueError(tr("Укажите дату"))
                filters.append(f"--{name}={value} {time}")
        paths = [repository_path(path) for path in body.get("paths") or []]
        # With paths Git skips commits. The rewritten parents keep the graph connected.
        rewrite = ["--parents"] if paths else []
        rows = commit_rows(self.git(
            "log", "--stdin", "--topo-order", *PLAIN, "--no-follow", "--regexp-ignore-case", "--extended-regexp",
            f"--skip={max(0, skip)}", f"--max-count={limit + 1}", ROW, *rewrite, *filters, "--", *paths,
            data="\n".join(tips).encode()))
        more = len(rows) > limit
        rows = rows[:limit]
        if re.fullmatch("[0-9a-fA-F]{4,64}", text):
            # The text may be a hash as well. The first page shows this commit, the next ones must not repeat it.
            first = self.by_hash(text, tips, [item for item in filters if not item.startswith("--grep=")], paths)
            known = {row["hash"] for row in first}
            rows = ([] if skip else first) + [row for row in rows if row["hash"] not in known]
        # The next page counts the commits of Git, not the added one.
        return dict(commits=rows, more=more, next=max(0, skip) + limit)

    def by_hash(self, text, tips, filters, paths):
        """The commit with this hash when the chosen branches lead to it and it meets the other filters."""
        try:
            found = self.git("rev-parse", "--verify", "--quiet", "--end-of-options", text + "^{commit}").strip()
        except ValueError:
            return []
        if self.git("rev-list", "--max-count=1", "--stdin", data="\n".join([found, *("^" + tip for tip in tips)]).encode()):
            return []
        rows = commit_rows(self.git("log", "--max-count=1", *PLAIN, "--no-follow", "--regexp-ignore-case",
                                    "--extended-regexp", ROW, *filters, found, "--", *paths))
        return [row for row in rows if row["hash"] == found]

    def object(self, body):
        """All paths of the object that owns the file, with the names it had before."""
        rel = repository_path(body["path"])
        owner = split_owner(rel, self.external)
        nested = body.get("exact") is True and rel.endswith(".xml")
        if owner and owner[0] == "Configuration" and not self.external:
            return dict(title=tr("Проект {value}", {'value': self.project["label"]}), paths=[self.prefix.rstrip("/")] if self.prefix else [])
        if not owner:
            return dict(title=rel, paths=[self.prefix + rel])
        kind, name, descriptor = owner
        title = (tr(KINDS.get(kind, "")) + " " + name).strip()
        if nested and rel != descriptor:
            title += ": " + part_titles(descriptor, rel)[0]
            descriptor = rel
        names = [self.prefix + descriptor]
        # Git follows only one file. The description is renamed together with the object.
        # The commit where the object was chosen may belong to a branch that HEAD does not contain.
        start = commit_hash(body["from"]) if body.get("from") else self.git("rev-parse", "--revs-only", "HEAD").strip()
        moves = self.git("log", "--follow", "--find-renames", "--diff-filter=R", "--name-status", *PLAIN, "--format=",
                         start, "--", names[0], limit=STATUS_LIMIT) if start else ""
        fields = iter(moves.split("\0"))
        for field in fields:
            if re.fullmatch(r"\s*R\d+", field):
                names.append(next(fields))
                next(fields)
        return dict(title=title, paths=[path for name in dict.fromkeys(names) for path in (name, name.removesuffix(".xml"))])

    def commit(self, body):
        value = commit_hash(body["hash"])
        fields = self.git("log", "--no-walk", *PLAIN,
                          "--format=%H%x00%P%x00%an%x00%ae%x00%at%x00%cn%x00%ce%x00%ct%x00%B", value, "--").split("\0")
        keys = ("hash", "parents", "author", "email", "time", "committer", "committerEmail", "committed", "message")
        info = dict(zip(keys, fields))
        parents = info["parents"].split()
        info.update(time=int(info["time"]), committed=int(info["committed"]), message=info["message"].rstrip())
        subjects = {row["hash"]: row["subject"] for row in commit_rows(
            self.git("log", "--no-walk", *PLAIN, ROW, *parents, "--"))} if parents else {}
        info["parents"] = [dict(hash=parent, subject=subjects.get(parent, "")) for parent in parents]
        chosen = body.get("parent") or (parents[0] if parents else "")
        if chosen and chosen not in parents:
            raise ValueError(tr("Выберите родителя этого коммита"))
        # A shallow clone hides the parent. Compared with nothing, such a commit would seem to add every file.
        cut = not parents and "\nparent " in self.git("cat-file", "commit", value, limit=STATUS_LIMIT).partition("\n\n")[0]
        rows = [] if cut else name_status(self.git(
            "diff-tree", "-r", "-z", "--find-renames", "-l400", "--name-status", "--no-commit-id",
            *([chosen] if chosen else ["--root"]), value, "--", limit=STATUS_LIMIT))
        return dict(info, parent=chosen, cut=cut, **self.listing(rows))

    def listing(self, rows):
        rows = [row for row in rows if not git_excluded(self.top / row[1])]
        files = rows[:MAX_FILES]
        result = composition(files, self.prefix, self.external)
        for item in result["objects"]:
            item["exists"] = (self.folder / item["path"]).is_file()
        return dict(result, total=len(rows), files=[dict(status=status, path=path, old=old) for status, path, old in files])

    def compare(self, body):
        """Two commits, or a commit and the working copy. The older commit goes to the left unless the page has swapped them."""
        sides = [value if value == WORK else commit_hash(value) for value in (body["from"], body["to"])]
        commits = [value for value in sides if value != WORK]
        if not commits or sides[0] == sides[1]:
            raise ValueError(tr("Выберите два разных коммита"))
        rows = commit_rows(self.git("log", "--no-walk", *PLAIN, ROW, *commits, "--"))
        info = {row["hash"]: row for row in rows}
        if len(commits) == 2 and body.get("ordered") is not True:
            # The clocks of two computers may differ, so an ancestor is older whatever its date is.
            base = self.git("merge-base", *commits, diff=True).strip()
            if base == sides[1] or base != sides[0] and info[sides[0]]["time"] > info[sides[1]]["time"]:
                sides.reverse()
        changes = ("-z", "--find-renames", "-l400")
        if len(commits) == 2:
            files = name_status(self.git("diff-tree", "-r", "--name-status", *changes, *sides, "--", limit=STATUS_LIMIT))
        else:
            files = self.working_changes(commits[0], changes, sides[0] == WORK)
        return dict(compare=[info.get(side) for side in sides], parent=sides[0], hash=sides[1], cut=False, **self.listing(files))

    def working_changes(self, commit, changes, reverse):
        lfs = "lfs" in read_settings(self.top).drivers
        output = ("--raw", "--no-abbrev") if lfs else ("--name-status",)
        rows = name_status(self.git(
            "diff", *changes, *output, *(["-R"] if reverse else []), commit, "--", limit=STATUS_LIMIT),
            lfs_root=self.top if lfs else None, reverse=reverse)
        absent, new = ("A", "D") if reverse else ("D", "A")
        files = {row[1]: row for row in rows}
        left = set()
        for name in self.git("ls-files", "--others", "--exclude-standard", "-z", limit=STATUS_LIMIT).split("\0"):
            if name and not name.endswith("/"):
                # A file removed only from the index is still there.
                if files.get(name, "")[:1] == (absent,):
                    left.add(name)
                files[name] = ("M" if name in left else new, name, "")
        if left:
            present = sorted(left)
            hashes = self.git("hash-object", "--stdin-paths", data="\n".join(present).encode()).split()
            rows = self.git("ls-tree", "-r", "-z", commit, limit=STATUS_LIMIT).split("\0")
            kept = {name: meta.split()[2] for meta, _, name in (row.partition("\t") for row in rows) if name in left}
            for name, value in zip(present, hashes):
                if kept.get(name) == value or lfs and name in kept and matches_pointer(self.top / name, kept[name]):
                    del files[name]
        return sorted(files.values(), key=lambda row: row[1])

    def pair(self, body):
        """Both sides of one file. An empty hash or path is the side without the file."""
        binary = tr("Двоичный файл. Сравнение текста недоступно.")
        sides = body.get("parent"), body["hash"]
        work = WORK in sides
        for value in sides:
            if value and value != WORK:
                commit_hash(value)
        if body.get("asPatch"):
            paths = list(dict.fromkeys(repository_path(p) for p in (body.get("old"), body.get("path")) if p))
            if not paths or not sides[1] or (work and (not sides[0] or sides[0] == sides[1])):
                raise ValueError(tr("Выберите два разных коммита"))
            options = ["--no-ext-diff", "--no-textconv", "--no-color", "--find-renames", "-l400"]
            if work:
                reverse = sides[0] == WORK
                commit = sides[1] if reverse else sides[0]
                for path in paths:
                    file_path(self.top, path, literal=True)
                if reverse:
                    options.append("-R")
                if len(paths) == 1 and not self.git("ls-tree", "-z", commit, "--", paths[0]):
                    return dict(text=self.git("diff", "--no-index", *options, "--", "/dev/null", paths[0], diff=True))
                uncached = (len(paths) == 1 and (self.top / paths[0]).is_file()
                            and not self.git("ls-files", "-z", "--", paths[0]))
                return dict(text=self.git("diff", *options, commit, "--", *paths, work_base=commit if uncached else None))
            return dict(text=self.git("diff-tree", "-r", "--patch", "--no-commit-id", *options,
                                      sides[0] or "--root", sides[1], "--", *paths))

        def text(value, path):
            if not value or not path:
                return ""
            repository_path(path)
            try:
                if value == WORK:
                    result = self.working_text(path)
                else:
                    result = self.git("cat-file", "blob", value + ":" + path, errors="strict")
            except UnicodeDecodeError as error:
                # Characters put in place of the wrong bytes would hide the differences.
                if b"\0" in error.object:
                    raise ValueError(binary) from None
                raise ValueError(tr("Файл не в кодировке UTF-8. Сравнение текста недоступно.")) from None
            except ValueError:
                # The tree of a commit keeps only the hash of a submodule.
                if value == WORK:
                    raise
                mode, _, link = self.git("ls-tree", value, "--", path).partition("\t")[0].partition(" commit ")
                if mode != "160000":
                    raise
                return tr("Подмодуль, коммит {link}", {'link': link})
            if "\0" in result:
                raise ValueError(binary)
            return result
        left, right = text(sides[0], body.get("old")), text(sides[1], body.get("path"))
        a, b = (s.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n") for s in (left, right))
        pair = dict(left=a, right=b)
        if a == b and body.get("old") == body.get("path") and all(sides):
            if left != right:
                pair["note"] = tr("Текст совпадает. Отличаются BOM или переводы строк.")
            elif "mode change " in self.git("diff", "--summary", *(s for s in sides if s != WORK),
                                            "--", body["path"], english=True):
                pair["note"] = tr("Текст совпадает. Отличаются права доступа.")
        return pair

    def working_text(self, path):
        folder = self.top / path
        if (folder / ".git").exists() and folder.resolve() == folder:
            return tr("Подмодуль, коммит {strip}", {'strip': (self.git("-C", path, "rev-parse", "HEAD").strip())})
        file = self.top / file_path(self.top, path, literal=True)
        if not file.is_file():
            return ""
        with file.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError(tr("Файл больше 8 МБ."))
        return raw.decode()

    def patch(self, body):
        """The whole commit as one text, compared with the parent that the panel shows."""
        value, parent = commit_hash(body["hash"]), body.get("parent")
        about = self.git("show", "--no-patch", "--no-color", "--no-show-signature", "--encoding=UTF-8", "--format=medium", value, "--")
        changes = self.git("diff-tree", "--patch", "--no-commit-id", "--find-renames", "-l400",
                           *([commit_hash(parent)] if parent else ["--root"]), value, "--")
        return dict(text=about + "\n" + changes)


@workspace_method
def execute(workspace, body, gone=lambda: False):
    op = body["op"]
    if op not in ("refs", "log", "object", "commit", "compare", "pair", "patch"):
        raise ValueError(tr("Неизвестная операция Git"))
    return getattr(History(workspace, body, gone), op)(body)


def stamp(workspace, project):
    """The source watcher skips .git. Any commit, checkout or fetch changes one of these files or folders."""
    # The page learns later than the server that a project is removed.
    if project not in workspace.git_folders or all(row["id"] != project for row in workspace.state["projects"]):
        workspace.git_folders.pop(project, None)
        return ""
    directory, common = workspace.git_folders[project]
    paths = [directory / "HEAD", *(common / name for name in ("packed-refs", "shallow", "reftable/tables.list"))]
    for kind in ("heads", "remotes", "tags"):
        paths.extend(folder for folder, _, _ in os.walk(common / "refs" / kind))
    return file_stamps(paths)
