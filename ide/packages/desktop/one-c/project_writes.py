"""Publish a group of project files. The originals and the journal stay together in the workspace."""

from language import tr
from contextlib import ExitStack, contextmanager, suppress
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat
from uuid import uuid4
from xml.etree import ElementTree as ET

from creation import replace_checked
from storage import (ProjectBusy, checked, project_data, project_identity, project_lock, publication_dir, remember_source,
                     workspace_method, workspace_runtime, write_json)

STALE = tr.mark("Исходники или правила поддержки изменились. Повторите сравнение.")
JOURNAL = "unfinished.json"
WRITTEN = "written.json"
CONFIG = "Configuration.xml"
RULES = "Ext/ParentConfigurations.bin"
PASTE_LIMIT = 128 * 1024 * 1024
PASTE_TITLE = tr.mark("Вставка объектов")
SUBSYSTEM_TITLE = tr.mark("Изменение подсистем объекта")
ATTRIBUTE_TITLE = tr.mark("Переименование реквизита {fqn}")
INVALID = tr.mark("Не удалось проверить журнал записи.")
UNSAFE = tr.mark("Файлы изменились после записи. Вернуть прежние версии автоматически нельзя.")


class Changed(ValueError):
    """Somebody else has changed the file meanwhile."""


def digest(raw):
    return None if raw is None else sha256(raw).hexdigest()


def stamp(info):
    return [info.st_dev, info.st_ino, info.st_mtime_ns, stat.S_IMODE(info.st_mode)]


def inspect(path, writing=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Changed(tr("Нужен обычный файл без ссылок: {name}", {'name': path.name}))
    if writing and (not info.st_mode & 0o222 or not os.access(path, os.W_OK)):
        raise Changed(tr("Файл доступен только для чтения: {name}", {'name': path.name}))
    return stamp(info)


def fingerprint(path):
    if inspect(checked(path)) is None:
        return None
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def folder_of(root, token):
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
        raise ValueError(tr("Неизвестная операция"))
    return checked(project_data(root) / "merge" / token)


def copy_of(folder, index, expected):
    if expected is None:
        return None
    path = checked(folder / f"{index}.copy")
    if not inspect(path) or digest(raw := path.read_bytes()) != expected:
        raise ValueError(tr("Копия прежнего файла повреждена: {name}", {'name': path.name}))
    return raw


@contextmanager
def locked(roots):
    with ExitStack() as stack:
        for root in sorted(roots):
            stack.enter_context(project_lock(root))
        yield


def remove_empty(folders):
    for folder in reversed(folders):
        with suppress(OSError):
            folder.rmdir()


def put(path, old, new, *, mode=None, original=None, verify=None, stage=None, record=None):
    """The staged file is on the target volume. Never fall back to writing a new name in place."""
    def check():
        if verify:
            verify()
        current = inspect(path, True)
        if (current is None) != (old is None) or current and (
                original and current != original or path.read_bytes() != old):
            raise Changed(tr(STALE))

    if new is None:
        check()
        path.unlink()
        return
    if stage is None:
        checked(path.parent).mkdir(parents=True, exist_ok=True)
        stage = publication_dir(path) / (".bt-" + uuid4().hex)
    stream = stage.open("xb")
    moved = False
    try:
        with stream:
            if record:
                record(stage)
            stream.write(new)
        if mode:
            if os.name != "nt":
                stage.chmod(mode[3] & 0o777)
            if mode[2] is not None:
                os.utime(stage, ns=(mode[2], mode[2]))
        if old is None:
            if verify:
                verify()
            try:
                (os.rename if os.name == "nt" else os.link)(stage, path)
                moved = os.name == "nt"
            except FileExistsError:
                raise Changed(tr(STALE)) from None
        else:
            check()
            try:
                os.replace(stage, path)
            except PermissionError:
                if os.name != "nt":
                    raise
                replace_checked(stage, path, check)
            moved = True
    finally:
        if not moved:
            stage.unlink(missing_ok=True)


def split(writes, source):
    roots, by_dir, paths = [], {}, {}
    for path in writes:
        if path.parent not in by_dir:
            root = source or next(p for p in path.parents if (p / CONFIG).is_file())
            if root not in roots:
                roots.append(root)
            by_dir[path.parent] = root, roots.index(root)
        root, number = by_dir[path.parent]
        paths[path] = number, path.relative_to(root).as_posix()
    return roots, paths


def dependencies(paths):
    """Descriptions that are not themselves part of the change still identify the owners."""
    from metadata_merge import descriptor_path
    names = {CONFIG, RULES}
    for rel in paths:
        owner = descriptor_path(rel)
        while owner != CONFIG and owner not in names and "/" in owner:
            names.add(owner)
            if owner.count("/") < 3:
                break
            owner = owner.rsplit("/", 2)[0] + ".xml"
    return names - set(paths)


def prepare(roots, paths, writes, folder, step, about):
    if (folder / JOURNAL).exists():
        raise ValueError(tr("Прошлая запись этих файлов прервана. Откройте IDE заново и проверьте проект."))
    if folder.exists():
        # A comparison can be applied again after a failed attempt. Keep all its copies.
        folder.rename(folder.with_name(uuid4().hex))
    folder.mkdir(parents=True)
    files, parents, volumes = [], {}, {}
    scratch = workspace_runtime()
    if scratch:
        scratch = checked(scratch / "tmp")
        scratch.mkdir(exist_ok=True)
        device = scratch.stat().st_dev
    for index, (path, (old, new)) in enumerate(writes.items()):
        step()
        number, rel = paths[path]
        parent = path.parent
        if parent not in parents:
            base = checked(parent)
            while not base.exists():
                base = base.parent
            info = base.stat()
            local = not scratch or info.st_dev != device
            parents[parent] = (stamp(info)[:2] if base == parent else None, parent if local else scratch, info.st_dev, base)
        if os.name != "nt" and (old is None or new is None):
            _, temp, dev, base = parents[parent]
            volumes[dev] = base if temp == parent else temp
        before = inspect(path, True)
        if (before is None) != (old is None):
            raise Changed(tr(STALE))
        if old is not None:
            remember_source(roots[number], path, old)
            with (folder / f"{index}.copy").open("xb") as copy:
                copy.write(old)
        files.append([number, rel, digest(old), digest(new), before])
    # Probe each target volume before changing even the first source.
    for directory in volumes.values():
        probe = directory / (".bt-" + uuid4().hex)
        stream = probe.open("xb")
        try:
            stream.close()
            link = probe.with_name(probe.name + "-link")
            try:
                os.link(probe, link)
            except OSError as error:
                raise ValueError(tr("Диск проекта не позволяет безопасно создать файл. Перенесите проект на другой диск.")) from error
            link.unlink()
        finally:
            probe.unlink()
    projects = []
    for i, root in enumerate(roots):
        names = {rel for number, rel in paths.values() if number == i}
        guards = {rel: fingerprint(root / rel) for rel in dependencies(names)}
        projects.append([project_identity(root), guards])
    write_json(folder / JOURNAL, dict(version=2, token=folder.name, projects=projects, files=files, **about))
    return parents, files


def stage_name(token, index):
    return f".bt-{token}-{index}"


def commit(writes, token, activity=None, update_identities=None, identities=None, source=None,
           *, title="", parent=None, modes=None, guard=None, remove=(), held=False, scope=None, paste=False):
    """One manifest and one append-only progress file, including for a configuration with extensions."""
    roots, paths = split(writes, source)
    if not roots:
        return
    folder = folder_of(roots[0], token)

    def step():
        if activity:
            activity.control.check()

    def append(row):
        line = json.dumps(row).encode() + b"\n"
        if log.write(line) != len(line):
            raise OSError(tr("Не удалось записать журнал."))

    def publish(index, path, old, new):
        number, rel, _, _, before = files[index]
        parent_dir = path.parent
        key, temp, dev, base = parents[parent_dir]
        if key is None:
            missing = []
            for base in parent_dir, *parent_dir.parents:
                if base.exists():
                    break
                missing.append(base)
            for base in reversed(missing):
                checked(base).mkdir()
                created.append(base)
                append(["dir", number, base.relative_to(roots[number]).as_posix(), stamp(base.stat())[:2]])
            key = stamp(checked(parent_dir).stat())[:2]
            parents[parent_dir] = key, temp, dev, base

        def verify():
            if stamp(parent_dir.stat())[:2] != key:
                raise Changed(tr(STALE))
            if guard:
                guard[0](path)

        def record(stage):
            append(["stage", index, temp == parent_dir, *stamp(stage.stat())[:2]])

        mode = (modes or {}).get(path, [0, 0, None, before[3]] if before else None)
        put(path, old, new, original=before, mode=mode, verify=verify,
            stage=temp / stage_name(token, index), record=record)
        after = stamp(path.stat()) if new is not None else None
        completed.append((path, old, new, before, after))
        if guard:
            guard[1](path)
        append(["done", index, after])

    with ExitStack() as locks:
        if not held:
            locks.enter_context(locked(roots))
        parents, files = prepare(roots, paths, writes, folder, step,
                                  dict(title=title, parent=parent, registry=bool(identities), scope=scope, paste=paste))
        completed, created = [], []
        registered = False
        try:
            with (folder / "steps").open("xb", buffering=0) as log:
                for index, (path, (old, new)) in enumerate(writes.items()):
                    step()
                    publish(index, path, old, new)
                if update_identities and identities:
                    update_identities(identities)
                    registered = True
                append(["complete"])
        except Exception as error:
            if registered:
                raise ValueError(tr("{error}. Проверьте реестр и файлы. Прежние версии: {folder}", {'error': format(error), 'folder': format(folder)})) from error
            changed, failed = [], []
            for path, old, new, before, after in reversed(completed):
                try:
                    checked(path)
                    put(path, new, old, mode=before, original=after)
                except Changed:
                    changed.append(paths[path][1])
                except (OSError, ValueError):
                    failed.append(paths[path][1])
            remove_empty(created)
            if not failed and not changed:
                (folder / JOURNAL).rename(folder / "cancelled.json")
                raise
            text = str(error).rstrip(". ") + ". "
            if failed:
                text += tr("Не удалось вернуть прежние файлы: {join}. ", {'join': (", ".join(failed[:5]))})
            if changed:
                text += tr("Файлы изменила другая программа: {join}. ", {'join': (", ".join(changed[:5]))})
            raise ValueError(tr("{text}Прежние версии: {str}", {'text': text, 'str': (str(folder))})) from error
        remove_empty(remove)
        replace_checked(folder / JOURNAL, folder / WRITTEN, lambda: None)


def require(value):
    if not value:
        raise ValueError(tr(INVALID))


def numbers(values, length):
    return isinstance(values, list) and len(values) == length and all(type(n) is int for n in values)


def valid_hash(value):
    return value is None or isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def manifest(workspace, project, folder, name):
    """Resolve only registered projects, never an address supplied by a journal."""
    from git_restore import RESERVED, unit
    from metadata_merge import accepted
    path = checked(folder / name)
    if inspect(path) is None:
        raise FileNotFoundError(path)
    data = json.loads(path.read_bytes())
    require(data["version"] == 2 and data["token"] == folder.name and isinstance(data["title"], str)
            and isinstance(data["registry"], bool) and isinstance(data["files"], list) and data["files"]
            and isinstance(data["projects"], list) and data["projects"])
    roots, names = [], []
    for identity, guards in data["projects"]:
        entry = workspace.require(workspace.state["projects"], identity[0])
        root = Path(entry["path"])
        require(entry["kind"] != "external" and identity == project_identity(root) and root not in roots)
        roots.append(root)
        names.append(set())
    require(roots[0] == Path(project["path"]) and project["kind"] != "external")
    for number, rel, old, new, before in data["files"]:
        require(type(number) is int and 0 <= number < len(roots) and isinstance(rel, str)
                and (accepted(rel) or rel == RULES) and not any(RESERVED.fullmatch(p) for p in rel.split("/"))
                and rel not in names[number] and valid_hash(old) and valid_hash(new)
                and (old is not None or new is not None)
                and (before is None if old is None else numbers(before, 4) and 0 <= before[3] <= 0o7777))
        names[number].add(rel)
    for group, (_, guards) in zip(names, data["projects"]):
        require(group and isinstance(guards, dict) and guards.keys() == dependencies(group)
                and all(valid_hash(value) for value in guards.values()))
        require(len({os.path.normcase(rel) for rel in group}) == len(group))
    parent = data["parent"]
    if data.get("paste"):
        require(len(roots) == 1 and parent in names[0] and data["scope"] is None)
        base = "" if parent == CONFIG else parent[:-4] + "/"
        for _, rel, old, new, _ in data["files"]:
            require(new is not None and (old is not None if rel == parent else old is None and rel.startswith(base)))
    elif parent is not None:
        file, members = data["scope"]
        require(isinstance(file, str) and accepted(file) and isinstance(members, dict) and len(roots) == 1)
        descriptor, directory, _, _ = unit(file)
        require(file == descriptor and (parent == "" or parent in names[0] and directory
                and parent == (CONFIG if file.count("/") == 1 else file.rsplit("/", 2)[0] + ".xml")))
        require(all(rel in (file, parent) or directory and rel.startswith(directory) for rel in names[0]))
        require(all(accepted(rel) and (rel == file or directory and rel.startswith(directory))
                    and valid_hash(value) for rel, value in members.items()))
    else:
        require(data["scope"] is None)
    return data, roots


def progress(folder, roots, files):
    path = checked(folder / "steps")
    staged, done, dirs = {}, {}, []
    if not inspect(path):
        return done, dirs, False, None
    complete = False
    for line in path.read_bytes().splitlines():
        kind, *row = json.loads(line)
        require(not complete)
        index = len(done)
        if kind == "complete":
            require(not row and index == len(files))
            complete = True
            continue
        number, rel, _, new, _ = files[index]
        target = roots[number] / rel
        if kind == "dir":
            i, name, key = row
            require(i == number and isinstance(name, str) and rel.startswith(name + "/") and numbers(key, 2))
            dirs.append((roots[i] / name, key))
        elif kind == "stage":
            i, local, *key = row
            require(i == index and index not in staged and new is not None and type(local) is bool and numbers(key, 2))
            base = target.parent if local else workspace_runtime() / "tmp"
            staged[index] = base / stage_name(folder.name, index), key, target
        else:
            i, after = row
            require(kind == "done" and i == index and (after is None if new is None else
                    numbers(after, 4) and index in staged and after[:2] == staged[index][1]))
            done[index] = after
    return done, dirs, complete, staged.get(len(done))


def clean_stage(pending):
    if not pending:
        return
    stage, key, target = pending
    try:
        info = checked(stage).lstat()
    except FileNotFoundError:
        return
    require(stat.S_ISREG(info.st_mode) and key[1] and stamp(info)[:2] == key)
    require(info.st_nlink == 1 or info.st_nlink == 2 and os.path.samestat(info, checked(target).lstat()))
    stage.unlink()


def reversal(workspace, data, roots, folder, done, *, preview=False, undo=False):
    """Preflight the entire group. At startup only descriptions have to stay in memory."""
    from git_restore import SIZE, boundary, check, described, present_files, read, unit
    from projects import prefix
    groups = [{} for _ in roots]
    writes, modes = {}, {}
    # Bound both the list offered at startup and the actual undo. A Git plan can have
    # one object and its parent descriptor on each side.
    remaining = 4 * SIZE
    limit = PASTE_LIMIT if data.get("paste") else SIZE
    require(not data["registry"])
    for i, (number, rel, old, new, before) in enumerate(data["files"]):
        root = roots[number]
        target = root / rel
        require(rel != RULES)
        boundary(root, target)
        now = fingerprint(target)
        if now == old and not undo:
            continue
        if i not in done or now != new or inspect(target, True) != done[i]:
            raise Changed(tr(UNSAFE) + " " + rel)
        for item, expected in ((target, new), (folder / f"{i}.copy", old)):
            if expected is not None:
                length = checked(item).stat().st_size
                require(length <= min(limit, remaining))
                remaining -= length
        if preview and not described(rel):
            if old is not None:
                require(fingerprint(folder / f"{i}.copy") == old)
            pair = (None if new is None else b"", None if old is None else b"")
        else:
            current = read(root, rel, limit)
            require(digest(current) == new)
            pair = current, copy_of(folder, i, old)
        groups[number][rel] = pair
        writes[target] = pair
        modes[target] = before
    for root, group, (identity, guards) in zip(roots, groups, data["projects"]):
        key = identity[0]
        dump = workspace.resolve(prefix(key) + CONFIG)[0]
        check(workspace, key, dump, group, data["parent"])
        for rel, expected in guards.items():
            if fingerprint(root / rel) != expected:
                raise Changed(tr(UNSAFE) + " " + rel)
    if data["scope"]:
        file, members = data["scope"]
        directory = unit(file)[1]
        paths = {row[1] for row in data["files"]}
        if present_files(roots[0], file, directory, except_paths=paths) != members:
            raise Changed(tr(UNSAFE))
    return writes, modes


def operation_title(title):
    if title in (PASTE_TITLE, tr.mark("Отмена. Вставка объектов"),
                 SUBSYSTEM_TITLE, tr.mark("Отмена. Изменение подсистем объекта")):
        return tr(title)
    # MCP leaves a Russian title in the journal, even in an English workspace.
    prefix = ATTRIBUTE_TITLE.partition("{")[0]
    if title.startswith(prefix):
        return tr(ATTRIBUTE_TITLE, {"fqn": title[len(prefix):]})
    return title


def recover(workspace, project, folder, *, preview=False, undo=False, paste=False):
    from git_restore import publication_guard
    name = WRITTEN if undo else JOURNAL
    data, roots = manifest(workspace, project, folder, name)
    with ExitStack() as locks:
        locks.enter_context(locked(roots))
        if any(workspace.busy(identity[0]) for identity, _ in data["projects"]):
            raise ProjectBusy(tr("Дождитесь завершения операции платформы 1С."))
        done, dirs, complete, pending = progress(folder, roots, data["files"])
        if undo:
            require(complete and data["parent"] is not None and data.get("paste", False) is paste)
        elif complete:
            replace_checked(folder / JOURNAL, folder / WRITTEN, lambda: None)
            return None
        else:
            clean_stage(pending)
        created = [path for path, key in dirs if checked(path).is_dir() and stamp(path.stat())[:2] == key]
        if preview:
            # An idle journal cannot acquire new steps. Let the editor save while we hash.
            locks.close()
        writes, modes = reversal(workspace, data, roots, folder, done, preview=preview, undo=undo)
        if preview and writes:
            return dict(title=operation_title(data["title"]), done=len(writes), total=len(data["files"]))
        if preview:
            locks.enter_context(locked(roots))
            if not (folder / name).is_file():
                return None
        if writes:
            token = uuid4().hex
            guard = publication_guard(workspace, roots, writes)
            commit(dict(reversed(writes.items())), token, title="Отмена. " + data["title"], modes=modes,
                   guard=guard, held=True, remove=created)
            from workspace_mcp import sources_changed
            for i, (identity, _) in enumerate(data["projects"]):
                paths = [rel for n, rel, *_ in data["files"] if n == i and roots[i] / rel in writes]
                sources_changed(workspace, workspace.dumps.get(identity[0]), paths)
        else:
            remove_empty(created)
        (folder / name).rename(folder / "reverted.json")
        return dict(token=token) if undo else None


INVALID_DATA = (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError, ET.ParseError)


@workspace_method
def unfinished(workspace):
    rows = []
    for project in workspace.state["projects"]:
        if project["kind"] == "external":
            continue
        root = Path(project["path"])
        for journal in sorted((project_data(root) / "merge").glob("*/" + JOURNAL)):
            row = dict(project=project["id"], token=journal.parent.name, folder=str(journal.parent),
                       label=project["label"], title="", done=0, total=0)
            try:
                folder = folder_of(root, row["token"])
                if result := recover(workspace, project, folder, preview=True):
                    rows.append(dict(row, **result))
            except (OSError, ProjectBusy):
                rows.append(dict(row, retry=True))
            except INVALID_DATA:
                rows.append(row)
    return rows


@workspace_method
def finish(workspace, body):
    project = workspace.require(workspace.state["projects"], body["project"])
    require(project["kind"] != "external")
    root = Path(project["path"])
    folder = folder_of(root, body["token"])
    if body.get("keep") is True:
        with project_lock(root):
            checked(folder / JOURNAL).rename(folder / "kept.json")
    else:
        try:
            recover(workspace, project, folder)
        except ProjectBusy:
            raise
        except INVALID_DATA as error:
            raise ValueError(tr("{UNSAFE} Прежние версии: {folder}", {'UNSAFE': tr(UNSAFE), 'folder': format(folder)})) from error
    return dict(message="")
