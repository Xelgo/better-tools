"""Restore an object, its module, form or template from a commit. Git and its index stay as they are.

What is rare or cannot be proven safe is refused before anything is written."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
from unicodedata import normalize
from uuid import uuid4
from xml.etree import ElementTree as ET

import creation
from data_types import ALL_GROUPS
from form_resources import picture_paths
from git_history import MAX_FILES, History, commit_hash, part_titles, repository_path, split_owner
from git_workspace import LIMIT, STATUS_LIMIT, file_path
from metadata import NAME, validate_name, xml
from metadata_merge import CONFIG, UUID, accepted, descriptor_path, foreign, has_lock, read, validate_structure
from object_kinds import KINDS, object_path
from project_writes import WRITTEN, commit as publish, copy_of, digest, folder_of, prune, written_files
from projects import prefix
from sources import linked
from storage import checked, temporary_directory, workspace_method

SIZE = 64 * 1024 * 1024
CHANGED = "Файлы изменились после сравнения. Откройте его ещё раз."
SCOPE = "Восстановить можно объект целиком, модуль, форму или макет."
TEXT = (".bsl", ".xml")
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]) *(?:\..*)?", re.I | re.S)
# The content that a filter of Git keeps instead of the file: a pointer of Git LFS, a file closed by git-crypt.
STANDINS = (b"version https://git-lfs.github.com/spec/", b"\0GITCRYPT\0")
REFERENCE = re.compile(r"(?:\w+:)?([A-Za-z]+)\.(\w+)(?:\.(Form|Template)\.(\w+))?(?:\.[\w.]+)?")


def same(rel, old, new):
    """Line endings alone are not a change: a text on the disk keeps its own."""
    if old is None or new is None or not rel.endswith(TEXT):
        return old == new
    return old.replace(b"\r\n", b"\n") == new.replace(b"\r\n", b"\n")


def described(rel):
    return rel.endswith(".xml") and "Ext" not in rel.split("/")


def unit(rel):
    """The description or the module, the folder that goes with it, and the title."""
    owner = split_owner(rel)
    if not owner or rel == CONFIG:
        raise ValueError(SCOPE)
    kind, name, descriptor = owner
    title = (KINDS.get(kind, "") + " " + name).strip()
    if rel == descriptor:
        return rel, rel[:-4] + "/", title, descriptor
    if rel.endswith(".bsl"):
        return rel, "", title + ": " + part_titles(descriptor, rel)[1], descriptor
    found = re.match(r"(?:\w+/\w+/)+?(?:Forms|Templates)/\w+(?=\.xml$|/Ext/)", rel)
    if not found:
        raise ValueError(SCOPE)
    return found[0] + ".xml", found[0] + "/", title + ": " + part_titles(descriptor, found[0] + ".xml")[0], descriptor


def present_files(root, file, folder):
    """The files of the object on the disk. Another repository or project inside belongs to somebody else."""
    names = [file] if (root / file).exists() else []
    queue = [checked(root / folder)] if folder and (root / folder).is_dir() else []
    size = 0
    while queue:
        with os.scandir(queue.pop()) as entries:
            for entry in entries:
                path = Path(entry.path)
                rel = path.relative_to(root).as_posix()
                if linked(entry):
                    raise ValueError("В каталоге объекта есть ссылка: " + rel)
                if entry.name.lower() in (".git", CONFIG.lower()):
                    raise ValueError("В каталоге объекта находится другой репозиторий или проект: " + rel)
                if entry.name.startswith(".") or foreign(entry.name):
                    continue
                if entry.is_dir():
                    queue.append(path)
                else:
                    names.append(rel)
                    size += entry.stat().st_size
        if len(names) > MAX_FILES or size > SIZE:
            raise ValueError("Объект слишком большой для восстановления")
    return {rel: read(root, rel) for rel in names}


def check_names(root, names):
    """The paths come from Git. Any of them may point outside or be the same file as another name."""
    def fold(name):
        return normalize("NFC", name).casefold()

    listed, spelled = {}, {}
    for rel in names:
        if not accepted(rel) or any(RESERVED.fullmatch(name) for name in rel.split("/")):
            raise ValueError("Файл из коммита нельзя записать в проект: " + rel)
        folder, path = root, ""
        for name in rel.split("/"):
            path += "/" + name
            if spelled.setdefault(fold(path), path) != path:
                raise ValueError("Имена в коммите отличаются только регистром букв: " + rel)
            if folder not in listed:
                present = os.listdir(folder) if folder.is_dir() else ()
                listed[folder] = {fold(item): item for item in present}, set(present)
            folded, present = listed[folder]
            if name not in present and fold(name) in folded:
                raise ValueError(f'В проекте есть "{folded[fold(name)]}": имя отличается от "{name}" только регистром букв')
            folder /= name
        file_path(root, rel, literal=True)


def check_filters(history, names):
    """A filter is a command of the user, and its result cannot be foreseen."""
    rows = history.git("check-attr", "-z", "--stdin", "filter", "working-tree-encoding", "ident",
                       data=("\0".join(names) + "\0").encode()).split("\0")
    for path, _, value in zip(*[iter(rows)] * 3):
        if value not in ("unspecified", "unset"):
            raise ValueError("Файл обрабатывает фильтр Git, например LFS. Восстановите его средствами Git: " + path)


def committed(history, commit, file, folder):
    """The files of the commit with the line endings of an ordinary checkout."""
    scope = [history.prefix + name for name in (file, folder.rstrip("/")) if name]
    rows, size = {}, 0
    for row in history.git("ls-tree", "-r", "-l", "-z", commit, "--", *scope, limit=STATUS_LIMIT).split("\0"):
        if not row:
            continue
        meta, path = row.split("\t", 1)
        mode, kind, oid, length = meta.split()
        rel = path[len(history.prefix):]
        name = rel.rpartition("/")[2]
        if name.startswith(".") or foreign(name):
            continue
        if mode not in ("100644", "100755") or "\ufffd" in path:
            raise ValueError("В коммите вместо файла ссылка, подмодуль или недопустимое имя: " + rel)
        rows[rel] = f"{mode} {kind} {oid}\t{path}"
        size += int(length)
    if len(rows) > MAX_FILES or size > SIZE:
        raise ValueError("Объект слишком большой для восстановления")
    if file not in rows:
        raise ValueError("В этом коммите нет файла " + file)
    check_names(history.folder, rows)
    check_filters(history, [history.prefix + rel for rel in rows])
    with temporary_directory(prefix="bt-git-") as temp:
        out = Path(temp).resolve() / "files"
        out.mkdir()
        options = ("-c", "core.splitIndex=false", "-c", "core.fsmonitor=false", "-c", "core.longpaths=true")
        index = out.with_name("index")
        history.git(*options, "update-index", "-z", "--index-info", index=index,
                    data=("\0".join(rows.values()) + "\0").encode())
        history.git(*options, "checkout-index", "--all", "--prefix=" + out.as_posix() + "/", index=index)
        found = {rel: (out / (history.prefix + rel)).read_bytes() for rel in rows}
    for rel, raw in found.items():
        if raw.startswith(STANDINS):
            raise ValueError("В коммите вместо файла его замена, например указатель LFS: " + rel)
    return found


def identities(raw, field="uuid"):
    """The identifiers of the object and of its inline parts by their kinds and names."""
    found = {}

    def visit(item, path):
        path += item.tag, item.findtext("Properties/Name", "")
        found[path] = (item.get("uuid") if field == "uuid" else item.findtext("Properties/" + field) or "").lower()
        for child in item.findall("ChildObjects/*"):
            if child.get("uuid"):
                visit(child, path)
    if raw:
        visit(xml(raw)[0], ())
    return found


def reference_names(raw, kind):
    return [(item.text or "").strip() for item in xml(raw)[0].findall("ChildObjects/" + kind)]


def check_support(dump, writes, parent):
    """The present owners decide. A new part has no present one, its own description names it."""
    rules = dump.support
    if rules.error:
        raise ValueError("Не удалось прочитать правила поддержки, поэтому восстановить файлы нельзя.")
    if not rules.rules and rules.mode(""):
        return
    known = {}
    for rel, (old, new) in writes.items():
        owner = descriptor_path(rel)
        if owner not in known:
            before, after = writes.get(owner, (read(dump.root, owner),) * 2)
            known[owner] = identities(after) | identities(before)
        ids = known[owner]
        top = next(iter(ids), None)
        needed = [ids.get(top)]
        if rel != owner and not rel.startswith(owner[:-4] + "/Ext/") and owner != CONFIG:
            needed.append(ids.get((top or ()) + ("Command", rel.split("/")[-3])))
        closed = not all(uid and rules.mode(uid) for uid in needed)
        # A closed attribute could change its type or place together with the open object.
        if closed or rel == owner and rel != parent and any(raw and has_lock(xml(raw)[0], rules) for raw in (old, new)):
            raise ValueError("На замке поддержки сам объект или его часть, восстановить нельзя: " + rel)


def check(workspace, project, dump, writes, parent):
    """What has to be true for the restoring as well as for its undoing."""
    workspace.check_kind(project)
    paths = {dump.root / rel: pair for rel, pair in writes.items()}
    for other in workspace.nested(dump):
        if any(path.is_relative_to(other) for path in paths):
            raise ValueError("Файл принадлежит другому проекту рабочей области: " + Path(other).name)
    for path, (old, _) in paths.items():
        if old is not None and not os.access(path, os.W_OK):
            raise ValueError("Файл доступен только для чтения: " + path.name)
    check_support(dump, writes, parent)
    validate_structure(dump.root, paths)


class Plan:
    """What the restoring would write. It is built again before the writing, so the page keeps only its digest."""

    def __init__(self, workspace, body, gone=None):
        history = self.history = History(workspace, body, gone)
        if history.external:
            raise ValueError("Внешние обработки и отчёты восстановите средствами Git.")
        project = history.project["id"]
        self.dump = workspace.resolve(prefix(project) + CONFIG)[0]
        self.root, self.parent = self.dump.root, ""
        self.commit = commit_hash(body["hash"])
        self.file, self.folder, self.title, self.descriptor = unit(repository_path(body["path"]))
        if self.folder and any(Path(other).is_relative_to(self.root / self.folder) for other in workspace.nested(self.dump)):
            raise ValueError("В каталоге объекта находится другой проект рабочей области")
        self.new = committed(history, self.commit, self.file, self.folder)
        old = present_files(self.root, self.file, self.folder)
        self.writes = {rel: (old.get(rel), self.new.get(rel)) for rel in sorted(old.keys() | self.new.keys())
                       if not same(rel, old.get(rel), self.new.get(rel))}
        self.check_content()
        self.check_owners()
        self.register()
        self.check_adoption()
        check(workspace, project, self.dump, self.writes, self.parent)
        self.missing = self.missing_references()
        state = [self.commit, self.file, self.missing,
                 [(rel, digest(old), digest(new)) for rel, (old, new) in self.writes.items()]]
        self.digest = sha256(json.dumps(state).encode()).hexdigest()

    def before(self, rel):
        """The description of an owner in the commit."""
        if not self.history.git("ls-tree", self.commit, "--", self.history.prefix + rel):
            raise ValueError("В этом коммите нет файла " + rel)
        return self.history.git("cat-file", "blob", self.commit + ":" + self.history.prefix + rel, limit=STATUS_LIMIT).encode()

    def check_content(self):
        for rel, (_, new) in self.writes.items():
            if new is None:
                continue
            try:
                if rel.endswith(".bsl"):
                    new.decode("utf-8-sig")
                root = xml(new) if rel.endswith(".xml") else None
            except (UnicodeDecodeError, ET.ParseError, LookupError):
                raise ValueError("Файл в коммите повреждён или не в кодировке UTF-8: " + rel) from None
            if described(rel):
                name = Path(rel).stem
                if (root.tag != "MetaDataObject" or len(root) != 1 or root[0].findtext("Properties/Name") != name
                        or not UUID.fullmatch(root[0].get("uuid", "").lower())
                        or not ("/" + rel).endswith("/" + object_path(root[0].tag, validate_name(name)))):
                    raise ValueError("Описание в коммите не соответствует имени файла: " + rel)
            elif rel.endswith("/Ext/Form.xml") and root.tag == "Form":
                if lost := picture_paths(new, rel) - self.new.keys():
                    raise ValueError("В коммите нет картинки формы: " + min(lost))

    def check_owners(self):
        """The commit and the project must hold the same objects, from the configuration down to each part."""
        owner = descriptor_path(self.file)
        names = owner[:-4].split("/")
        above = [CONFIG, *("/".join(names[:size]) + ".xml" for size in range(2, len(names) + 1, 2))]
        if self.folder:
            above.pop()
        for rel in dict.fromkeys(above):
            raw = read(self.root, rel)
            if raw is None:
                raise ValueError("Объекта этого файла сейчас нет. Сначала восстановите объект целиком.")
            ids, former = identities(raw), identities(self.before(rel))
            if next(iter(ids.values())) != next(iter(former.values())):
                raise ValueError("В коммите другая конфигурация." if rel == CONFIG else
                                 "В коммите другой объект с таким же именем: у него другой идентификатор")
        if above[-1] != CONFIG:
            creation.owner_chain(self.dump, above[-1])
        if not self.folder and owner != CONFIG and not self.file.startswith(owner[:-4] + "/Ext/"):
            command = next(iter(ids)) + ("Command", self.file.split("/")[-3])
            if not ids.get(command) or ids[command] != former.get(command):
                raise ValueError("Команды этого модуля сейчас нет, или она создана заново. Восстановите объект целиком.")
        for rel, (old, new) in self.writes.items():
            if old and new and described(rel):
                now, former = identities(old), identities(new)
                if next(iter(now)) != next(iter(former)) or any(now[key] != former[key] for key in now.keys() & former.keys()):
                    raise ValueError("Объект или его часть с таким же именем создали заново, у них другой идентификатор: " + rel)

    def register(self):
        """An object without its line in the composition does not exist for 1C."""
        if not self.folder:
            return
        parent = CONFIG if self.file.count("/") == 1 else self.file.rsplit("/", 2)[0] + ".xml"
        described_now = xml(self.new[self.file])[0]
        kind, name, uid = described_now.tag, Path(self.file).stem, described_now.get("uuid").lower()
        raw = read(self.root, parent)
        names = reference_names(raw, kind)
        returned = self.file in self.writes and self.writes[self.file][0] is None
        for other in (self.root / self.file).parent.glob("*.xml") if returned else ():
            rel = other.relative_to(self.root).as_posix()
            if rel != self.file and self.dump.owner_id(rel) == uid:
                raise ValueError(f'Этот объект сейчас называется "{other.stem}". Под прежним именем он не восстанавливается.')
        if any(other != name and other.casefold() == name.casefold() for other in names) or names.count(name) > 1:
            raise ValueError(f'В составе уже есть "{name}" с другим регистром букв или дважды.')
        if name in names:
            return
        # The neighbours in the commit show the former place.
        former = reference_names(self.before(parent), kind)
        followers = former[former.index(name) + 1:] if name in former else ()
        self.parent = parent
        self.writes[parent] = raw, creation.register(raw, kind, name, followers)

    def check_adoption(self):
        """An adopted object belongs to the object of the main configuration with that identifier."""
        for rel, (_, new) in self.writes.items():
            if not new or not described(rel) or rel in (self.parent, CONFIG):
                continue
            adopted = {key: uid for key, uid in identities(new, "ExtendedConfigurationObject").items() if uid}
            if not adopted:
                continue
            base = getattr(self.dump, "base_dump", None)
            origin = identities(read(base.root, rel)) if base else {}
            if any(origin.get(key) != uid for key, uid in adopted.items()):
                raise ValueError("Объект основной конфигурации, который заимствован в этой версии, удалён, создан заново "
                                 "или недоступен: " + rel)

    def missing_references(self):
        """The objects that the restored descriptions name and the project does not have."""
        def exists(rel):
            return self.writes[rel][1] is not None if rel in self.writes else (self.root / rel).is_file()

        found = {}

        def visit(item):
            if item.tag == "BaseForm":  # The form of the main configuration, its objects are not here.
                return
            match = REFERENCE.fullmatch((item.text or "").strip())
            kind = match and ALL_GROUPS.get(match[1], match[1])
            if kind in KINDS and NAME.fullmatch(match[2]):
                rel, part, name = object_path(kind, match[2]), match[3], match[4]
                if not exists(rel):
                    found[KINDS[kind] + " " + match[2]] = None
                elif part and not exists(rel[:-4] + "/" + object_path(part, name)):
                    found[f"{KINDS[kind]} {match[2]}: {'форма' if part == 'Form' else 'макет'} {name}"] = None
            for child in item:
                visit(child)
        for rel, (_, new) in self.writes.items():
            if new and rel.endswith(".xml") and rel != self.parent:
                visit(xml(new))
        return sorted(found)

    def view(self):
        files = [dict(path=self.history.prefix + rel, name=rel,
                      status="A" if old is None else "D" if new is None else "M",
                      label=part_titles(self.descriptor, rel)[1] if rel != self.parent else
                      "строка в составе " + ("конфигурации" if rel == CONFIG else "объекта"))
                 for rel, (old, new) in self.writes.items()]
        return dict(title=self.title, hash=self.commit, digest=self.digest, owner=self.descriptor, files=files,
                    missing=self.missing)


def shown(raw):
    try:
        text = (raw or b"").decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    return None if "\0" in text or len(raw or b"") > LIMIT else text


def sides(rel, old, new):
    """Exactly the two versions of the plan, with a note about what the text does not show."""
    left, right = shown(old), shown(new)
    if left is None or right is None:
        size = ["нет" if raw is None else f"{len(raw):,} Б".replace(",", " ") for raw in (old, new)]
        return dict(note=f"Содержимое этого файла не показывается. В рабочей копии: {size[0]}, в коммите: {size[1]}.")
    marks = [raw.startswith(b"\xef\xbb\xbf") for raw in (old, new) if raw]
    only = left.replace("\r\n", "\n") == right.replace("\r\n", "\n")
    note = f"Меняется {'только' if only else 'и'} отметка UTF-8 (BOM) в начале файла." if len(set(marks)) > 1 else ""
    return dict(left=left, right=right, note=note)


def prepare(*args):
    try:
        return Plan(*args)
    except (ET.ParseError, IndexError):
        raise ValueError("Описание объекта или его владельца повреждено, восстановить его здесь нельзя.") from None


@workspace_method
def plan(workspace, body, gone):
    result = prepare(workspace, body, gone)
    if body["op"] == "restorePair":
        if result.digest != body["digest"]:
            raise ValueError(CHANGED)
        return sides(body["name"], *result.writes[body["name"]])
    if not result.writes:
        raise ValueError(result.title + ": рабочая копия не отличается от версии в коммите")
    return result.view()


def write(workspace, dump, writes, **about):
    """All or nothing. The replaced files stay in the workspace, so the restoring can be undone."""
    token = uuid4().hex
    if any(old is None or new is None for old, new in writes.values()):
        workspace.release_indexer(dump)
    publish({dump.root / rel: pair for rel, pair in writes.items()}, token, source=dump.root, **about)
    for rel, (_, new) in writes.items():
        if new is None:
            prune(dump.root / rel)
    return dict(token=token)


def undo(workspace, project, body):
    dump = workspace.resolve(prefix(project) + CONFIG)[0]
    folder = folder_of(dump.root, body["token"])
    try:
        saved, files = written_files(dump.root, folder, WRITTEN)
    except FileNotFoundError:
        raise ValueError("Это восстановление уже отменено или не закончено.") from None
    if "parent" not in saved:
        raise ValueError("Это не восстановление из коммита")
    changed = [path.relative_to(dump.root).as_posix() for path, _, new, raw in files if digest(raw) != new]
    if changed:
        raise ValueError("Файлы изменились после восстановления, вернуть прежние нельзя: " + ", ".join(changed))
    writes = {path.relative_to(dump.root).as_posix(): (raw, copy_of(dump.root, folder, path, old))
              for path, old, _, raw in reversed(files)}
    check(workspace, project, dump, writes, saved["parent"])
    return write(workspace, dump, writes, title="Отмена. " + saved["title"])


@workspace_method
def execute(workspace, body):
    """Runs under the lock of the editor."""
    project = workspace.require(workspace.state["projects"], body["project"])["id"]
    if body.get("confirm") is not True:
        raise ValueError("Подтвердите операцию Git")
    if workspace.busy(project):
        raise ValueError("Дождитесь завершения операции платформы 1С.")
    if body["op"] == "undoRestore":
        return undo(workspace, project, body)
    current = prepare(workspace, body)
    if not current.writes or current.digest != body.get("digest"):
        raise ValueError(CHANGED)
    return write(workspace, current.dump, current.writes, title=current.title, parent=current.parent)
