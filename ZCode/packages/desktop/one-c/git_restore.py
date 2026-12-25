"""Restore an object, its part or one file from a commit. Git and its index stay as they are."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4
from xml.etree import ElementTree as ET

import creation
from base_changes import ROOT, part
from git_history import MAX_FILES, History, commit_hash, part_titles, repository_path, split_owner
from git_workspace import STATUS_LIMIT, file_path
from merge_support import RULES
from metadata import object_path, xml
from metadata_merge import accepted, commit as publish, descriptor_path, foreign, validate_structure
from object_kinds import KINDS
from projects import prefix
from sources import linked
from storage import checked, project_data, temporary_directory, workspace_method, write_json

SIZE = 256 * 1024 * 1024
CHANGED = "Файлы изменились после сравнения. Откройте его ещё раз."
MANIFEST = "restore.json"


def hidden(rel):
    name = rel.rpartition("/")[2]
    return name.startswith(".") or foreign(name)


def digest(raw):
    return raw if raw is None else sha256(raw).hexdigest()


def same(old, new):
    """Line endings alone are not a change: the file on the disk keeps its own."""
    if old == new:
        return True
    return (old is not None and new is not None and b"\0" not in old + new
            and old.replace(b"\r\n", b"\n") == new.replace(b"\r\n", b"\n"))


def files_of(root, file, folder):
    """The files of the object on the disk. A link could lead outside the project."""
    found = {}
    if (root / file).is_file():
        found[file] = root / file
    queue = [checked(root / folder)] if folder and (root / folder).is_dir() else []
    while queue:
        with os.scandir(queue.pop()) as entries:
            for entry in entries:
                if linked(entry):
                    raise ValueError("В каталоге объекта есть ссылка: " + entry.name)
                path = Path(entry.path)
                rel = path.relative_to(root).as_posix()
                if entry.is_dir():
                    queue.append(path)
                elif not hidden(rel):
                    found[rel] = path
    return found


def check_names(root, names, external):
    """The paths come from Git. Any of them may point outside or differ from an existing name only by case."""
    listed, spelled = {}, {}
    for rel in names:
        # The folder of an external object has its own name, not that of a metadata kind.
        if rel == RULES or not accepted("Ext/" + rel if external else rel):
            raise ValueError("Файл из коммита нельзя записать в проект: " + rel)
        folder, path = root, ""
        for name in rel.split("/"):
            path += "/" + name
            if spelled.setdefault(path.casefold(), path) != path:
                raise ValueError("Имена в коммите отличаются только регистром букв: " + rel)
            if folder not in listed:
                present = os.listdir(folder) if folder.is_dir() else ()
                listed[folder] = {item.casefold(): item for item in present}, set(present)
            folded, present = listed[folder]
            if name not in present and name.casefold() in folded:
                raise ValueError(f'В проекте есть "{folded[name.casefold()]}": имя отличается от "{name}" только регистром букв')
            folder /= name
        file_path(root, rel, literal=True)


def committed(history, commit, file, folder):
    """The files of the commit with the line endings and filters of an ordinary checkout."""
    scope = [history.prefix + name for name in (file, folder.rstrip("/")) if name]
    rows = {}
    for row in history.git("ls-tree", "-r", "-z", commit, "--", *scope, limit=STATUS_LIMIT).split("\0"):
        if not row:
            continue
        meta, path = row.split("\t", 1)
        rel = path[len(history.prefix):]
        if hidden(rel):
            continue
        if meta.split()[0] not in ("100644", "100755") or "\ufffd" in path:
            raise ValueError("В коммите вместо файла ссылка или недопустимое имя: " + rel)
        rows[rel] = row
    if len(rows) > MAX_FILES:
        raise ValueError("В объекте слишком много файлов")
    check_names(history.folder, rows, history.external)
    if not rows:
        return {}
    with temporary_directory(prefix="bt-git-") as temp:
        out = Path(temp).resolve() / "files"
        out.mkdir()
        options = ("-c", "core.splitIndex=false", "-c", "core.fsmonitor=false", "-c", "core.longpaths=true")
        index = out.with_name("index")
        history.git(*options, "update-index", "-z", "--index-info", index=index,
                    data=("\0".join(rows.values()) + "\0").encode("utf8"))
        history.git(*options, "checkout-index", "--all", "--prefix=" + out.as_posix() + "/", index=index)
        found = {rel: out / (history.prefix + rel) for rel in rows}
        if sum(path.stat().st_size for path in found.values()) > SIZE:
            raise ValueError("Файлы объекта больше 256 МБ")
        return {rel: path.read_bytes() for rel, path in found.items()}


def locked_parts(raw, rules):
    """The described parts that the rules of support protect."""
    return {} if raw is None else {
        item.get("uuid").lower(): ET.tostring(item) for item in xml(raw).iter()
        if item.get("uuid") and not rules.mode(item.get("uuid").lower())}


class Plan:
    """What the restoring would write. It is built again before the writing, so the page keeps only its digest."""

    def __init__(self, workspace, body, gone=None):
        history = self.history = History(workspace, body, gone)
        self.external = history.external
        self.project = history.project["id"]
        self.dump, _, _ = workspace.resolve(prefix(self.project) + (self.external.name if self.external else ROOT))
        self.root = self.dump.root
        self.rules = self.dump.support
        self.commit = commit_hash(body["hash"])
        self.file, self.folder, self.title = self.scope(repository_path(body["path"]), body["scope"])
        self.new = committed(history, self.commit, self.file, self.folder)
        if self.file not in self.new:
            raise ValueError("В этом коммите нет файла " + self.file)
        self.old = {rel: path.read_bytes() for rel, path in files_of(self.root, self.file, self.folder).items()}
        if self.folder and any(Path(other).is_relative_to(self.root / self.folder) for other in workspace.nested(self.dump)):
            raise ValueError("В каталоге объекта находится другой проект рабочей области")
        self.check_owner()
        self.writes = {rel: (self.old.get(rel), self.new.get(rel)) for rel in sorted(self.old.keys() | self.new.keys())
                       if not same(self.old.get(rel), self.new.get(rel))}
        self.register()
        self.check_support()
        validate_structure(self.root, {self.root / rel: pair for rel, pair in self.writes.items()})
        state = [self.commit, self.rules.revision, self.file, self.folder,
                 [(rel, digest(old), digest(new)) for rel, (old, new) in self.writes.items()]]
        self.digest = sha256(json.dumps(state).encode()).hexdigest()

    def scope(self, rel, scope):
        owner = split_owner(rel, self.external)
        if not owner:
            raise ValueError("Восстановить можно только файлы объектов 1С")
        kind, name, self.descriptor = owner
        title = (KINDS.get(kind, "") + " " + name).strip()
        if scope == "object":
            if self.descriptor == ROOT:
                raise ValueError("Конфигурация целиком не восстанавливается. Выберите объект или файл.")
            return self.descriptor, self.descriptor[:-4] + "/", title
        if scope not in ("part", "file"):
            raise ValueError("Выберите объект, его часть или файл")
        if scope == "part" and rel != self.descriptor:
            key, label, kind = part(self.descriptor, rel)
            if kind not in ("bsl", "xml", "Command"):
                return key + ".xml", key + "/", title + ": " + label[0].lower() + label[1:]
        return rel, "", title + ": " + part_titles(self.descriptor, rel)[1]

    def check_owner(self):
        """A file needs the description it belongs to. An object needs its own name and identifier."""
        owner = descriptor_path(self.file)
        if not owner.endswith(".xml"):
            raise ValueError("Это не файл объекта 1С: " + self.file)
        if owner != self.file or not self.folder:
            if not (self.root / owner).is_file() or "/Commands/" in self.file and not self.dump.owner_id(self.file):
                raise ValueError("Объекта этого файла сейчас нет. Восстановите объект целиком.")
        if owner != self.file or owner == ROOT:
            return
        obj = xml(self.new[owner])[0]
        uid = obj.get("uuid", "").lower()
        # The path of an external object does not name its kind.
        named = owner == self.dump.external or owner.endswith(object_path(obj.tag, Path(owner).stem))
        if not uid or not named or obj.findtext("Properties/Name") != Path(owner).stem and owner != self.dump.external:
            raise ValueError("Описание объекта в коммите не соответствует имени файла")
        if owner in self.old:
            if xml(self.old[owner])[0].get("uuid", "").lower() != uid:
                raise ValueError("В коммите другой объект с таким же именем: у него другой идентификатор")
            return
        for other in (self.root / owner).parent.glob("*.xml"):
            with other.open("rb") as stream:
                if b'uuid="' + uid.encode() + b'"' in stream.read(4096).lower():
                    raise ValueError(f'Этот объект сейчас называется "{other.stem}". Под прежним именем он не восстанавливается.')

    def register(self):
        """An object without its line in the composition does not exist for 1C."""
        self.parent = ""
        if not self.folder or self.file == self.dump.external:
            return
        top = self.file.count("/") == 1
        parent = ROOT if top else self.file.rsplit("/", 2)[0] + ".xml"
        kind, name = xml(self.new[self.file])[0].tag, Path(self.file).stem
        if not (self.root / parent).is_file():
            raise ValueError("Сначала восстановите объект, которому принадлежит эта часть")

        def names(raw):
            return [(item.text or "").strip() for item in xml(raw)[0].findall("ChildObjects/" + kind)]

        raw = self.dump.path(parent).read_bytes()
        if name in names(raw):
            return
        if not top and not self.external:
            creation.owner_chain(self.dump, parent)
        followers = ()
        # The neighbours in the commit show the former place.
        if self.history.git("ls-tree", self.commit, "--", self.history.prefix + parent):
            before = names(self.history.git("cat-file", "blob", self.commit + ":" + self.history.prefix + parent,
                                            limit=STATUS_LIMIT).encode("utf8"))
            followers = before[before.index(name) + 1:] if name in before else ()
        self.parent = parent
        self.writes[parent] = raw, creation.register(raw, kind, name, followers)

    def check_support(self):
        for rel, (old, new) in self.writes.items():
            owner = descriptor_path(rel)
            if (self.root / owner).is_file():
                allowed = self.dump.permission(rel, support=self.rules)[0]
            elif owner not in self.new:
                raise ValueError("В коммите нет описания для файла " + rel)
            else:
                allowed = self.rules.mode(xml(self.new[owner])[0].get("uuid", "").lower())
            if allowed and rel == owner and rel != self.parent:
                allowed = locked_parts(old, self.rules) == locked_parts(new, self.rules)
            if not allowed:
                raise ValueError("Объект на замке поддержки, восстановить его нельзя: " + rel)

    def view(self):
        files = []
        for rel, (old, new) in self.writes.items():
            files.append(dict(path=self.history.prefix + rel, link=rel == self.parent,
                              status="A" if old is None else "D" if new is None else "M",
                              label="строка в составе: " + Path(rel).stem if rel == self.parent
                              else part_titles(self.descriptor, rel)[1]))
        return dict(title=self.title, hash=self.commit, digest=self.digest, owner=self.descriptor, files=files)


def prune(root, names):
    """Git does not keep empty folders. An empty folder of an object would also stop the wizard."""
    for rel in names:
        for folder in list((root / rel).parents)[:rel.count("/")]:
            try:
                folder.rmdir()
            except OSError:
                break


def write(workspace, dump, writes):
    """All or nothing. The replaced files stay in the workspace, so the restoring can be undone."""
    token = uuid4().hex
    if any(old is None or new is None for old, new in writes.values()):
        workspace.release_indexer(dump)
    write_json(project_data(dump.root) / "merge" / token / MANIFEST, dict(
        support=dump.support.revision, files={rel: [digest(old), digest(new)] for rel, (old, new) in writes.items()}))
    try:
        publish({dump.root / rel: pair for rel, pair in writes.items()}, token, source=dump.root)
    finally:
        prune(dump.root, [rel for rel in writes if not (dump.root / rel).exists()])
    return dict(token=token)


def undo(workspace, body):
    token = body["token"]
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
        raise ValueError("Неизвестное восстановление")
    project = workspace.require(workspace.state["projects"], body["project"])
    dump, _, _ = workspace.resolve(prefix(project["id"]) + (Path(project["path"]).name if project["kind"] == "external" else ROOT))
    backup = checked(project_data(dump.root) / "merge" / token)
    saved = json.loads((backup / MANIFEST).read_bytes())
    if saved["support"] != dump.support.revision:
        raise ValueError("Правила поддержки изменились, вернуть файлы нельзя.")
    writes = {}
    for rel, (old, new) in saved["files"].items():
        path = dump.root / file_path(dump.root, rel, literal=True)
        current = path.read_bytes() if path.is_file() else None
        former = (backup / rel).read_bytes() if old else None
        if digest(current) != new or digest(former) != old:
            raise ValueError("Файлы изменились после восстановления, вернуть прежние нельзя: " + rel)
        writes[rel] = current, former
    return write(workspace, dump, writes)


@workspace_method
def plan(workspace, body, gone):
    result = Plan(workspace, body, gone)
    if not result.writes:
        raise ValueError(result.title + ": рабочая копия не отличается от версии в коммите")
    return result.view()


@workspace_method
def execute(workspace, body):
    """Runs under the lock of the editor."""
    project = workspace.require(workspace.state["projects"], body["project"])["id"]
    if body.get("confirm") is not True:
        raise ValueError("Подтвердите операцию Git")
    if workspace.busy(project):
        raise ValueError("Дождитесь завершения операции платформы 1С.")
    workspace.check_kind(project)
    if body["op"] == "undoRestore":
        return undo(workspace, body)
    current = Plan(workspace, body)
    if not current.writes or current.digest != body.get("digest"):
        raise ValueError(CHANGED)
    return write(workspace, current.dump, current.writes)
