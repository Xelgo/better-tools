"""Restore an object, its module, form or template from a commit. Git and its index stay as they are.

What is rare or cannot be proven safe is refused before anything is written."""

from language import tr, using
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from unicodedata import normalize
from uuid import uuid4
from xml.etree import ElementTree as ET

import creation
from data_types import ALL_GROUPS
from form_resources import picture_paths
from git_history import MAX_FILES, History, commit_hash, part_titles, repository_path, split_owner
from git_workspace import LIMIT, STATUS_LIMIT, file_path
from metadata import NAME, validate_name, xml
from metadata_merge import CONFIG, UUID, accepted, descriptor_path, foreign, has_lock, references, validate_structure
from object_kinds import KINDS, object_path
from project_writes import RULES, commit as publish, dependencies, digest, fingerprint, folder_of, recover
from projects import prefix
from sources import linked
from storage import checked, project_lock, temporary_directory, workspace_method

SIZE = 64 * 1024 * 1024
CHANGED = tr.mark("Файлы изменились после сравнения. Откройте его ещё раз.")
SCOPE = tr.mark("Восстановить можно объект целиком, модуль, форму или макет.")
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
        raise ValueError(tr(SCOPE))
    kind, name, descriptor = owner
    title = (tr(KINDS.get(kind, "")) + " " + name).strip()
    if rel == descriptor:
        return rel, rel[:-4] + "/", title, descriptor
    if rel.endswith(".bsl"):
        return rel, "", title + ": " + part_titles(descriptor, rel)[1], descriptor
    found = re.match(r"(?:\w+/\w+/)+?(?:Forms|Templates)/\w+(?=\.xml$|/Ext/)", rel)
    if not found:
        raise ValueError(tr(SCOPE))
    return found[0] + ".xml", found[0] + "/", title + ": " + part_titles(descriptor, found[0] + ".xml")[0], descriptor


def read(root, rel, remaining=None):
    path = checked(root / rel)
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(tr("Нужен обычный файл без ссылок: {str}", {'str': (str(rel))}))
    limit = SIZE if remaining is None else remaining
    if info.st_size <= limit:
        with path.open("rb") as stream:
            raw = stream.read(min(info.st_size, limit) + 1)
        if len(raw) == info.st_size:
            return raw
    raise ValueError(tr("Файл слишком большой или изменился: {str}", {'str': (str(rel))}))


def boundary(root, path):
    checked(path)
    for folder in path.parents:
        if folder == root:
            return
        if os.path.lexists(folder / ".git") or os.path.lexists(folder / CONFIG):
            raise ValueError(tr("В каталоге объекта находится другой репозиторий или проект: {name}", {'name': folder.name}))
    raise ValueError(tr("Файл вне проекта"))


def present_files(root, file, folder, *, except_paths=None, limit=None):
    """The files of the object on the disk. Another repository or project inside belongs to somebody else."""
    boundary(root, root / file)
    names = [file] if (root / file).exists() else []
    queue = [checked(root / folder)] if folder and (root / folder).is_dir() else []
    size = (root / file).stat().st_size if limit is not None and names else 0
    while queue:
        with os.scandir(queue.pop()) as entries:
            for entry in entries:
                path = Path(entry.path)
                rel = path.relative_to(root).as_posix()
                if linked(entry):
                    raise ValueError(tr("В каталоге объекта есть ссылка: {rel}", {'rel': rel}))
                if entry.name.lower() in (".git", CONFIG.lower()):
                    raise ValueError(tr("В каталоге объекта находится другой репозиторий или проект: {rel}", {'rel': rel}))
                if entry.name.startswith(".") or foreign(entry.name):
                    continue
                if entry.is_dir():
                    queue.append(path)
                else:
                    names.append(rel)
                    size += entry.stat().st_size
        if len(names) > MAX_FILES or limit is None and size > SIZE:
            raise ValueError(tr("Объект слишком большой для восстановления"))
    if limit is not None and size > limit:
        raise ValueError(tr("Объект занимает больше {size} МБ.", {"size": limit // (1024 * 1024)}))
    if except_paths is not None:
        return {rel: fingerprint(root / rel) for rel in names if rel not in except_paths}
    found, left = {}, SIZE if limit is None else limit
    for rel in names:
        found[rel] = read(root, rel, left)
        if found[rel] is None:
            raise ValueError(tr(CHANGED))
        left -= len(found[rel])
    return found


def check_names(root, names):
    """The paths come from Git. Any of them may point outside or be the same file as another name."""
    def fold(name):
        return normalize("NFC", name).casefold()

    listed, spelled = {}, {}
    for rel in names:
        if not accepted(rel) or any(RESERVED.fullmatch(name) for name in rel.split("/")):
            raise ValueError(tr("Файл из коммита нельзя записать в проект: {rel}", {'rel': rel}))
        folder, path = root, ""
        for name in rel.split("/"):
            path += "/" + name
            if spelled.setdefault(fold(path), path) != path:
                raise ValueError(tr("Имена в коммите отличаются только регистром букв: {rel}", {'rel': rel}))
            if folder not in listed:
                present = os.listdir(folder) if folder.is_dir() else ()
                listed[folder] = {fold(item): item for item in present}, set(present)
            folded, present = listed[folder]
            if name not in present and fold(name) in folded:
                raise ValueError(tr("В проекте есть \"{value}\": имя отличается от \"{name}\" только регистром букв", {'value': format(folded[fold(name)]), 'name': format(name)}))
            folder /= name
        file_path(root, rel, literal=True)


def check_filters(history, names, commit, index, options):
    """A filter is a command of the user, and its result cannot be foreseen."""
    data = ("\0".join(names) + "\0").encode()

    def attributes(*args, index=None):
        return history.git("check-attr", *args, "-z", "--stdin", "filter", "working-tree-encoding", "ident",
                           data=data, index=index).split("\0")

    def check(rows):
        for path, _, value in zip(*[iter(rows)] * 3):
            if value not in ("unspecified", "unset"):
                raise ValueError(tr("Файл обрабатывает фильтр Git, например LFS. Восстановите его средствами Git: {path}", {'path': path}))

    check(attributes())
    try:
        rows = attributes("--source=" + commit)
    except ValueError:
        # Git before 2.40. Keep the full tree separate from the files we will check out.
        try:
            history.git(*options, "read-tree", commit, index=index)
            rows = attributes("--cached", index=index)
        except ValueError as error:
            raise ValueError(tr("Не удалось проверить фильтры Git в коммите. Обновите Git до версии 2.40 или новее.")) from error
    check(rows)


def committed(history, commit, file, folder):
    """The files of the commit with the line endings of an ordinary checkout."""
    scope = [history.prefix + name for name in (file, folder.rstrip("/")) if name]
    rows, modes, size = {}, {}, 0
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
            raise ValueError(tr("В коммите вместо файла ссылка, подмодуль или недопустимое имя: {rel}", {'rel': rel}))
        rows[rel] = f"{mode} {kind} {oid}\t{path}"
        if mode == "100755":
            modes[rel] = [0, 0, None, 0o755]
        size += int(length)
    if len(rows) > MAX_FILES or size > SIZE:
        raise ValueError(tr("Объект слишком большой для восстановления"))
    if file not in rows:
        raise ValueError(tr("В этом коммите нет файла {file}", {'file': file}))
    check_names(history.folder, rows)
    paths = [history.prefix + rel for rel in rows]
    with temporary_directory(prefix="bt-git-") as temp:
        out = Path(temp).resolve() / "files"
        out.mkdir()
        options = ("-c", "core.splitIndex=false", "-c", "core.longpaths=true", "-c", "core.hooksPath=" + temp)
        check_filters(history, paths, commit, out.with_name("attributes"), options)
        index = out.with_name("index")
        history.git(*options, "update-index", "-z", "--index-info", index=index,
                    data=("\0".join(rows.values()) + "\0").encode())
        history.git(*options, "checkout-index", "--all", "--prefix=" + out.as_posix() + "/", index=index)
        found = {rel: read(out, history.prefix + rel) for rel in rows}
    for rel, raw in found.items():
        if raw.startswith(STANDINS):
            raise ValueError(tr("В коммите вместо файла его замена, например указатель LFS: {rel}", {'rel': rel}))
    return found, modes


def identities(raw, field="uuid"):
    """The identifiers of the object and of its inline parts by their kinds and names."""
    found = {}

    def visit(item, path):
        path += item.tag, item.findtext("Properties/Name", "")
        uid = item.get("uuid") if field == "uuid" else item.findtext("Properties/" + field)
        if field != "uuid" and item.findtext("Properties/ObjectBelonging") == "Adopted" and not uid:
            raise ValueError(tr("В описании нет идентификатора объекта основной конфигурации."))
        found[path] = (uid or "").lower()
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
        raise ValueError(tr("Не удалось прочитать правила поддержки, поэтому восстановить файлы нельзя."))
    if not rules.rules and rules.mode(""):
        return
    for owner in dependencies(writes) - {RULES}:
        raw = read(dump.root, owner)
        if raw is not None and not rules.mode(xml(raw)[0].get("uuid", "").lower()):
            raise ValueError(tr("Владелец на замке поддержки: {owner}", {'owner': owner}))
    known = {}
    for rel, (old, new) in writes.items():
        owner = descriptor_path(rel)
        if owner not in known:
            before, after = writes[owner] if owner in writes else (read(dump.root, owner),) * 2
            known[owner] = identities(after) | identities(before)
        ids = known[owner]
        top = next(iter(ids), None)
        needed = [ids.get(top)]
        if rel != owner and not rel.startswith(owner[:-4] + "/Ext/") and owner != CONFIG:
            needed.append(ids.get((top or ()) + ("Command", rel.split("/")[-3])))
        closed = not all(uid and rules.mode(uid) for uid in needed)
        if rel == owner and old and new and rel != parent:
            # References in ChildObjects carry only names. A move also changes the protected part.
            before, after = (references(xml(raw)[0].findall("ChildObjects/*")) for raw in (old, new))
            if before != after:
                for child in set(before) & set(after):
                    if child.startswith("#") or before.index(child) == after.index(child):
                        continue
                    name = child if owner == CONFIG else owner[:-4] + "/" + child
                    if not accepted(name):
                        raise ValueError(tr(CHANGED))
                    raw = read(dump.root, name)
                    if not raw or not rules.mode(xml(raw)[0].get("uuid", "").lower()):
                        closed = True
        # A closed attribute could change its type or place together with the open object.
        if closed or rel == owner and rel != parent and any(raw and has_lock(xml(raw)[0], rules) for raw in (old, new)):
            raise ValueError(tr("Объект или его часть на замке поддержки, восстановить нельзя: {rel}", {'rel': rel}))


def check(workspace, project, dump, writes, parent, *, showing_pair=False, limit=None):
    """What has to be true for the restoring as well as for its undoing."""
    paths = {dump.root / rel: pair for rel, pair in writes.items()}
    for other in workspace.nested(dump):
        if any(path.is_relative_to(other) for path in paths):
            raise ValueError(tr("Файл принадлежит другому проекту рабочей области: {name}", {'name': (Path(other).name)}))
    for path, (old, _) in paths.items():
        boundary(dump.root, path)
        if old is not None and (not path.stat().st_mode & 0o222 or not os.access(path, os.W_OK)):
            raise ValueError(tr("Файл доступен только для чтения: {name}", {'name': path.name}))
    workspace.check_kind(project)
    check_support(dump, writes, parent)
    check_adoption(dump, writes)
    if not showing_pair:
        check_unique(dump.root, writes, limit)
    validate_structure(dump.root, paths)


def check_unique(root, writes, limit=None):
    """A subsystem can change parents. Look beyond the directory of the restored descriptor."""
    returned, groups = set(), {}
    for rel, (old, new) in writes.items():
        if old is None and new and described(rel):
            uid = xml(new)[0].get("uuid", "").lower()
            if uid in returned:
                raise ValueError(tr("В коммите повторяется идентификатор объекта: {rel}", {'rel': rel}))
            returned.add(uid)
            folder = Path(rel).parent
            if folder.name == "Subsystems":
                folder = Path("Subsystems")
            groups.setdefault(folder, set()).add(uid.encode())
    for folder, ids in groups.items():
        for path in descriptions(checked(root / folder)):
            rel = path.relative_to(root).as_posix()
            raw = writes[rel][1] if rel in writes else read(root, rel, limit)
            if not raw:
                continue
            lower = raw.lower()
            if any(uid in lower for uid in ids) and xml(raw)[0].get("uuid", "").lower().encode() in ids:
                raise ValueError(tr("Этот объект сейчас называется \"{stem}\". Под прежним именем он не восстанавливается.", {'stem': format(path.stem)}))


def descriptions(folder):
    recursive = folder.name == "Subsystems"
    folders = [folder] if folder.is_dir() else []
    while folders:
        with os.scandir(folders.pop()) as entries:
            for entry in entries:
                if entry.name.startswith(".") or entry.name == "Ext":
                    continue
                if linked(entry):
                    raise ValueError(tr("В метаданных обнаружена ссылка: {name}", {'name': entry.name}))
                if entry.is_dir():
                    if recursive:
                        folders.append(Path(entry.path))
                elif entry.name.endswith(".xml"):
                    yield Path(entry.path)


def check_adoption(dump, writes):
    """An unchanged description also owns its modules."""
    for rel in dependencies(writes) | writes.keys():
        if not described(rel) or rel == CONFIG:
            continue
        raw = writes[rel][1] if rel in writes else read(dump.root, rel)
        adopted = {key: uid for key, uid in identities(raw, "ExtendedConfigurationObject").items() if uid}
        if adopted:
            base = getattr(dump, "base_dump", None)
            origin = identities(read(base.root, rel)) if base else {}
            if any(origin.get(key) != uid for key, uid in adopted.items()):
                raise ValueError(tr("Объект основной конфигурации, который заимствован в этой версии, удалён, создан заново или недоступен: {rel}", {
                    'rel': rel}))


def publication_guard(workspace, roots, writes):
    """Compare the currently applicable descriptions and rules just before every publication."""
    expected, guards = {}, {}
    for root in roots:
        project = next(p for p in workspace.state["projects"] if Path(p["path"]) == root)
        dump = workspace.resolve(prefix(project["id"]) + CONFIG)[0]
        base = getattr(dump, "base_dump", None)
        for path in writes:
            if not path.is_relative_to(root):
                continue
            rel = path.relative_to(root).as_posix()
            owners = dependencies([rel]) | {RULES}
            watched = {root / name for name in owners}
            if base:
                watched.update(base.root / name for name in owners | {rel} if described(name))
            guards[path] = root, watched
            for owner in watched - expected.keys():
                expected[owner] = digest(writes[owner][0]) if owner in writes else fingerprint(owner)

    def verify(path):
        root, watched = guards[path]
        boundary(root, path)
        if any(fingerprint(owner) != expected[owner] for owner in watched):
            raise ValueError(tr(CHANGED))

    def wrote(path):
        if path in expected:
            expected[path] = digest(writes[path][1])

    return verify, wrote


class Plan:
    """What the restoring would write. It is built again before the writing, so the page keeps only its digest."""

    def __init__(self, workspace, body, gone=None):
        history = self.history = History(workspace, body, gone)
        if history.external:
            raise ValueError(tr("Внешние обработки и отчёты восстановите средствами Git."))
        project = history.project["id"]
        read(history.folder, CONFIG)
        self.dump = workspace.resolve(prefix(project) + CONFIG)[0]
        self.root, self.parent = self.dump.root, ""
        self.commit = commit_hash(body["hash"])
        self.file, self.folder, self.title, self.descriptor = unit(repository_path(body["path"]))
        if self.folder and any(Path(other).is_relative_to(self.root / self.folder) for other in workspace.nested(self.dump)):
            raise ValueError(tr("В каталоге объекта находится другой проект рабочей области"))
        self.new, self.modes = committed(history, self.commit, self.file, self.folder)
        old = present_files(self.root, self.file, self.folder)
        self.writes = {rel: (old.get(rel), self.new.get(rel)) for rel in sorted(old.keys() | self.new.keys())
                       if not same(rel, old.get(rel), self.new.get(rel))}
        self.check_content()
        self.check_owners()
        self.register()
        self.members = {rel: digest(raw) for rel, raw in old.items() if rel not in self.writes}
        if body["op"] == "restoreCommit":
            paths = {self.root / rel: pair for rel, pair in self.writes.items()}
            self.guard = publication_guard(workspace, [self.root], paths)
        check(workspace, project, self.dump, self.writes, self.parent, showing_pair=body["op"] == "restorePair")
        self.missing = self.missing_references()
        state = [self.commit, self.file, sorted(self.missing), self.owners, sorted(self.members.items()),
                 [(rel, digest(old), digest(new)) for rel, (old, new) in self.writes.items()]]
        self.digest = sha256(json.dumps(state).encode()).hexdigest()

    def before(self, rel):
        """The description of an owner in the commit."""
        if not self.history.git("ls-tree", self.commit, "--", self.history.prefix + rel):
            raise ValueError(tr("В этом коммите нет файла {rel}", {'rel': rel}))
        return self.history.git("cat-file", "blob", self.commit + ":" + self.history.prefix + rel, limit=SIZE).encode()

    def check_content(self):
        for rel, new in self.new.items():
            try:
                if rel.endswith(".bsl"):
                    new.decode("utf-8-sig")
                root = xml(new) if rel.endswith(".xml") else None
            except (UnicodeDecodeError, ET.ParseError, LookupError):
                raise ValueError(tr("Файл в коммите повреждён или не в кодировке UTF-8: {rel}", {'rel': rel})) from None
            if described(rel):
                name = Path(rel).stem
                if (root.tag != "MetaDataObject" or len(root) != 1 or root[0].findtext("Properties/Name") != name
                        or not UUID.fullmatch(root[0].get("uuid", "").lower())
                        or not ("/" + rel).endswith("/" + object_path(root[0].tag, validate_name(name)))):
                    raise ValueError(tr("Описание в коммите не соответствует имени файла: {rel}", {'rel': rel}))
            elif rel.endswith("/Ext/Form.xml") and root.tag == "Form":
                if lost := picture_paths(new, rel) - self.new.keys():
                    raise ValueError(tr("В коммите нет картинки формы: {min}", {'min': (min(lost))}))
            if rel.endswith(("/Ext/Help.xml", "/Ext/Template.xml")):
                for page in root.iter("Page"):
                    lang = (page.text or "").strip()
                    if not re.fullmatch(r"[\w-]+", lang) or f"{rel[:-4]}/{lang}.html" not in self.new:
                        raise ValueError(tr("В коммите нет страницы справки или макета: {rel}", {'rel': rel}))
            if described(rel) and root[0].findtext("Properties/TemplateType") == "HTMLDocument":
                folder = rel[:-4] + "/Ext/Template/"
                if not any(name.startswith(folder) and name.endswith(".html") for name in self.new):
                    raise ValueError(tr("В коммите нет страницы HTML-макета: {rel}", {'rel': rel}))
            if rel.endswith(".html") and re.search(rb"(?:src|href)\s*=|url\s*\(", new, re.I):
                raise ValueError(tr("Восстановите страницу со ссылками на ресурсы средствами Git: {rel}", {'rel': rel}))

    def check_owners(self):
        """The commit and the project must hold the same objects, from the configuration down to each part."""
        owner = descriptor_path(self.file)
        names = owner[:-4].split("/")
        above = [CONFIG, *("/".join(names[:size]) + ".xml" for size in range(2, len(names) + 1, 2))]
        if self.folder:
            above.pop()
        self.owners = {}
        for rel in dict.fromkeys(above):
            raw = read(self.root, rel)
            if raw is None:
                raise ValueError(tr("Объекта этого файла сейчас нет. Сначала восстановите объект целиком."))
            ids, former = identities(raw), identities(self.before(rel))
            self.owners[rel] = digest(raw)
            if not next(iter(ids.values())) or next(iter(ids.items())) != next(iter(former.items())):
                raise ValueError(tr("В коммите другая конфигурация.") if rel == CONFIG else
                                 tr("В коммите другой объект с таким же именем: у него другой идентификатор"))
        if above[-1] != CONFIG:
            creation.owner_chain(self.dump, above[-1])
        if not self.folder and owner != CONFIG and not self.file.startswith(owner[:-4] + "/Ext/"):
            command = next(iter(ids)) + ("Command", self.file.split("/")[-3])
            if not ids.get(command) or ids[command] != former.get(command):
                raise ValueError(tr("Команды этого модуля сейчас нет, или она создана заново. Восстановите объект целиком."))
        for rel, (old, new) in self.writes.items():
            if old and new and described(rel):
                now, former = identities(old), identities(new)
                if next(iter(now)) != next(iter(former)) or any(now[key] != former[key] for key in now.keys() & former.keys()):
                    raise ValueError(tr("Объект или его часть с таким же именем создали заново, у них другой идентификатор: {rel}", {'rel': rel}))

    def register(self):
        """An object without its line in the composition does not exist for 1C."""
        if not self.folder:
            return
        parent = CONFIG if self.file.count("/") == 1 else self.file.rsplit("/", 2)[0] + ".xml"
        described_now = xml(self.new[self.file])[0]
        kind, name = described_now.tag, Path(self.file).stem
        raw = read(self.root, parent)
        names = reference_names(raw, kind)
        if any(other != name and other.casefold() == name.casefold() for other in names) or names.count(name) > 1:
            raise ValueError(tr("В составе уже есть \"{name}\" с другим регистром букв или дважды.", {'name': format(name)}))
        if name in names:
            return
        # The neighbours in the commit show the former place.
        former = reference_names(self.before(parent), kind)
        followers = former[former.index(name) + 1:] if name in former else ()
        self.parent = parent
        self.writes[parent] = raw, creation.register(raw, kind, name, followers)

    def missing_references(self):
        """The objects that the restored descriptions name and the project does not have."""
        def exists(rel, kind, name, owner=CONFIG):
            present = self.writes[rel][1] is not None if rel in self.writes else (self.root / rel).is_file()
            if (owner, kind) not in registered:
                raw = self.writes[owner][1] if owner in self.writes else read(self.root, owner)
                registered[owner, kind] = set(reference_names(raw, kind)) if raw else set()
            return present and name in registered[owner, kind]

        # Only the original labels enter the digest. The user may change language between preview and restore.
        found, registered = {}, {}

        def visit(item):
            if item.tag == "BaseForm":  # The form of the main configuration, its objects are not here.
                return
            match = REFERENCE.fullmatch((item.text or "").strip())
            kind = match and ALL_GROUPS.get(match[1], match[1])
            if kind in KINDS and NAME.fullmatch(match[2]):
                rel, part, name = object_path(kind, match[2]), match[3], match[4]
                if not exists(rel, kind, match[2]):
                    found[KINDS[kind] + " " + match[2]] = tr(KINDS[kind]) + " " + match[2]
                elif part and not exists(rel[:-4] + "/" + object_path(part, name), part, name, rel):
                    label = tr.mark("форма") if part == "Form" else tr.mark("макет")
                    key = f"{KINDS[kind]} {match[2]}: {label} {name}"
                    found[key] = f"{tr(KINDS[kind])} {match[2]}: {tr(label)} {name}"
            for child in item:
                visit(child)
        for rel, (_, new) in self.writes.items():
            if new and rel.endswith(".xml") and rel != self.parent:
                visit(xml(new))
        return found

    def view(self):
        files = [dict(path=self.history.prefix + rel, name=rel,
                      status="A" if old is None else "D" if new is None else "M",
                      label=part_titles(self.descriptor, rel)[1] if rel != self.parent else
                      (tr("строка в составе конфигурации") if rel == CONFIG else tr("строка в составе объекта")))
                 for rel, (old, new) in self.writes.items()]
        return dict(title=self.title, hash=self.commit, digest=self.digest, owner=self.descriptor, files=files,
                    missing=sorted(self.missing.values()))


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
        size = [tr("нет") if raw is None else tr("{size} Б", {"size": f"{len(raw):,}".replace(",", " ")}) for raw in (old, new)]
        return dict(note=tr("Содержимое этого файла не показывается. В рабочей копии: {value}, в коммите: {value2}.", {'value': format(size[0]), 'value2': format(size[1])}))
    marks = [raw.startswith(b"\xef\xbb\xbf") for raw in (old, new) if raw is not None]
    only = left.replace("\r\n", "\n") == right.replace("\r\n", "\n")
    note = ""
    if len(set(marks)) > 1:
        note = (tr("Меняется только отметка UTF-8 (BOM) в начале файла.") if only else
                tr("Меняется и отметка UTF-8 (BOM) в начале файла."))
    return dict(left=left, right=right, note=note)


def prepare(*args):
    try:
        return Plan(*args)
    except (ET.ParseError, IndexError):
        raise ValueError(tr("Описание объекта или его владельца повреждено, восстановить его здесь нельзя.")) from None


@workspace_method
def plan(workspace, body, gone):
    result = prepare(workspace, body, gone)
    if body["op"] == "restorePair":
        if result.digest != body["digest"]:
            raise ValueError(tr(CHANGED))
        return sides(body["name"], *result.writes[body["name"]])
    if not result.writes:
        raise ValueError(tr("{title}: рабочая копия не отличается от версии в коммите", {'title': result.title}))
    return result.view()


@workspace_method
def execute(workspace, body):
    """Runs under the lock of the editor."""
    project = workspace.require(workspace.state["projects"], body["project"])
    root = Path(project["path"])
    if body.get("confirm") is not True:
        raise ValueError(tr("Подтвердите операцию Git"))
    if workspace.busy(project["id"]):
        raise ValueError(tr("Дождитесь завершения операции платформы 1С."))
    if body["op"] == "undoRestore":
        try:
            return recover(workspace, project, folder_of(root, body["token"]), undo=True)
        except FileNotFoundError:
            raise ValueError(tr("Это восстановление уже отменено или не закончено.")) from None
    with project_lock(root):
        current = prepare(workspace, body)
        if not current.writes or current.digest != body.get("digest"):
            raise ValueError(tr(CHANGED))
        writes = {root / rel: pair for rel, pair in current.writes.items()}
        modes = {root / rel: mode for rel, mode in current.modes.items() if rel in current.writes and current.writes[rel][0] is None}
        if any(old is None or new is None for old, new in writes.values()):
            workspace.release_indexer(current.dump)
        token = uuid4().hex
        with using("ru"):
            journal_title = unit(current.file)[2]
        publish(writes, token, source=root, title=journal_title, parent=current.parent, held=True,
                scope=[current.file, current.members],
                modes=modes, guard=current.guard)
        return dict(token=token)
