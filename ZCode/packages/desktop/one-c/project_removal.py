"""Delete registered project sources only on explicit detach with deleteSources=True."""

from collections import deque
from contextlib import ExitStack, suppress
import json
import os
from pathlib import Path
import re
import stat
import threading
from time import time
from uuid import uuid4
from xml.etree import ElementTree as ET

from language import localized, tr
from process_log import ProcessLog
from reader_processes import OperationStopped
from sources import METADATA_DIRS, external_descriptor, identify, linked
from storage import checked, exclusive_lock, load_registry, rename_new, workspace_scope, write_json


def protected_paths(state, project, registry, *, moving=()):
    yield registry.parent
    for file in registry.parent.glob("*.json"):
        if file == registry:
            continue
        _, saved = load_registry(file)
        for row in saved["projects"]:
            yield Path(row["path"])
            if row.get("source"):
                yield Path(row["source"])
        if saved.get("workspacePath"):
            yield Path(saved["workspacePath"])
    for row in state["projects"]:
        if row["id"] != project["id"] and row["id"] not in moving:
            yield Path(row["path"])
        if row.get("source"):
            yield Path(row["source"])
    if state["workspacePath"] != project["path"]:
        yield Path(state["workspacePath"])
    for app in state["apps"]:
        if app["base"]["kind"] == "file":
            yield Path(app["base"]["folder"])


def source_paths(project, workspace):
    path = Path(project["path"])
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError(tr("Путь к исходникам изменился"))
    if project["kind"] == "external":
        if path.suffix.lower() != ".xml" or path.name.lower() == "configuration.xml" or not path.is_file():
            raise ValueError(tr("Неверный путь к XML внешнего объекта"))
        folder = path.with_suffix("")
        targets = [path]
        if folder.is_dir():
            if folder.resolve() != folder or folder.is_symlink():
                raise ValueError(tr("Нельзя удалять исходники по ссылке"))
            entries = list(folder.iterdir())
            # 同名配置的 Ext 目录不能当作外部对象的文件删除。
            if (folder / "Configuration.xml").is_file():
                raise ValueError(tr("В одноимённой папке есть Configuration.xml. Удалите проект только из рабочей области."))
            parts = [p for p in entries if p.is_dir() and p.name.lower() in {"ext", "forms", "templates", "commands"}]
            if len(entries) == len(parts) and folder != workspace:
                targets.append(folder)
            else:
                targets.extend(parts)
    else:
        if not (path / "Configuration.xml").is_file():
            raise ValueError(tr("Не найден каталог выгрузки конфигурации"))
        # 同名外部处理或报表也使用此目录中的模块和表单。
        try:
            external_descriptor(path.with_name(path.name + ".xml"))
        except (ValueError, ET.ParseError, LookupError):
            pass
        else:
            raise ValueError(tr("В этой папке есть файлы внешней обработки или отчёта. "
                             "Удалите проект только из рабочей области."))
        entries = list(path.iterdir())
        targets = [p for p in entries if (p.is_dir() and p.name.lower() in METADATA_DIRS)
                   or (p.is_file() and p.name.lower() in ("configuration.xml", "configdumpinfo.xml"))]
        # Only an entirely source-owned directory can be removed as a unit.
        if len(entries) == len(targets) and path != workspace and path.parent != path:
            targets = [path]
    return sorted(targets)


def removal_targets(state, project, registry):
    # 只记录顶层删除目标。预先遍历整棵目录树会让大型配置在确认前后重复等待。
    root = Path(project["path"])
    protected = list(protected_paths(state, project, registry))
    targets = []
    for target in source_paths(project, Path(state["workspacePath"])):
        if any(p == root or p.is_relative_to(target) for p in protected):
            raise ValueError(tr("Исходники используются другой рабочей областью, проектом или базой. "
                             "Можно удалить проект только из текущей области."))
        if target.resolve(strict=True) != target or target.is_symlink():
            raise ValueError(tr("Нельзя удалять исходники по ссылке"))
        targets.append((target, target.lstat(), target == root))
    # 注册后，同一路径下的项目可能已被替换。
    if project.get("sourceUuid"):
        try:
            current = identify(root.parent, root)["uuid"]
        except ET.ParseError:
            raise ValueError(tr("Не удалось прочитать UUID проекта. Удалите проект только из рабочей области.")) from None
        if project["sourceUuid"] != current:
            raise ValueError(tr("UUID проекта изменился. Удалите проект только из рабочей области."))
    return targets


def check_stop(stopped):
    if stopped.is_set():
        raise OperationStopped


def delete_directory(path, *, project_root=False, stopped, deleted=None):
    # 先完整预检，删除时再逐层检查，避免预检后出现的嵌套项目被删除。
    check_stop(stopped)
    with os.scandir(checked(path)) as entries:
        children = list(entries)
    for entry in children:
        check_stop(stopped)
        name = entry.name.lower()
        if (linked(entry) or name == ".git" or name.endswith((".1cd", ".epf", ".erf"))
                or (name == "configuration.xml" and not project_root)
                or not (entry.is_dir(follow_symlinks=False) or entry.is_file(follow_symlinks=False))):
            raise ValueError(tr("Нельзя удалить защищённый путь {path}", {'path': format(entry.path)}))
    count = 0
    for entry in children:
        check_stop(stopped)
        if entry.is_dir(follow_symlinks=False):
            child = Path(entry.path)
            if child.resolve(strict=True) != child:
                raise ValueError(tr("Нельзя удалять исходники по ссылке {child}", {'child': format(child)}))
            count += delete_directory(child, stopped=stopped, deleted=deleted)
        else:
            if deleted:
                os.unlink(entry.path)
                deleted()
            count += 1
    if deleted:
        path.rmdir()
    return count


def identity(info):
    return [info.st_dev, info.st_ino, info.st_mode]


def verify_target(path, expected, *, partial=False):
    info = checked(path).lstat()
    if (identity(info) != expected["identity"] or path.resolve(strict=True) != path
            or (not partial or not stat.S_ISDIR(info.st_mode)) and info.st_mtime_ns != expected["mtime"]):
        raise ValueError(tr("Путь изменился после подтверждения"))
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise ValueError(tr("Недопустимый тип файла в исходниках"))
    return stat.S_ISDIR(info.st_mode)


def remaining_paths(record, data):
    # 只从操作记录推导同级临时名。绝不扫描项目或继续删除原路径。
    for number, item in enumerate(data["targets"]):
        original = Path(item["path"])
        if not original.is_absolute() or not original.name or ".." in original.parts:
            raise ValueError(tr("Путь к исходникам изменился"))
        yield original, original.with_name(f".bt-removing-{record.stem}-{number}"), item


def restore(record, data, error):
    paths = []
    reason = str(error)
    for original, temporary, item in remaining_paths(record, data):
        if os.path.lexists(temporary):
            try:
                verify_target(temporary, item, partial=True)
                rename_new(temporary, original)
                reason = reason.replace(str(temporary), str(original))
            except (OSError, ValueError, RuntimeError):
                paths.append(str(temporary))
                continue
        elif "total" in data:
            continue
        if os.path.lexists(original):
            paths.append(str(original))
    with suppress(OSError):
        record.unlink(missing_ok=True)
    return tr("Удаление исходников остановлено. {error}. Остались файлы и папки · {paths}", {
        "error": reason, "paths": ", ".join(paths) or str(record)})


def walk_targets(record, data, stopped, deleted=None):
    count = 0
    for _, path, item in remaining_paths(record, data):
        check_stop(stopped)
        if not os.path.lexists(path):
            if "total" not in data:
                raise ValueError(tr("Путь изменился после подтверждения"))
            continue
        if verify_target(path, item, partial="total" in data):
            count += delete_directory(path, project_root=item["root"], stopped=stopped, deleted=deleted)
        else:
            if deleted:
                path.unlink()
                deleted()
            count += 1
    return count


class SourceRemovals:
    """One worker per workspace. Only the brief rename phase runs inside detach."""
    def __init__(self, workspace):
        self.workspace = workspace
        self.folder = checked(workspace.runtime / "removals")
        self.stopped = threading.Event()
        self.worker = None
        self.pending = deque()
        self.running = False
        self.lock = threading.Lock()
        self.jobs = {}
        self.active = set()
        for record in self.folder.glob("*.json"):
            if re.fullmatch("[a-f0-9]{32}", record.stem):
                self.resume(record)

    def progress(self):
        with self.lock:
            cutoff = time() - 60
            self.jobs = {key: job for key, job in self.jobs.items()
                         if job["state"] != "done" or job["process"]["ended"] > cutoff}
            return list(self.jobs.values())

    def active_paths(self):
        with self.lock:
            return self.active.copy()

    def reserve(self, record):
        stack = ExitStack()
        lock = record.with_suffix(".lock")
        stack.callback(self.release, record, lock)
        stack.enter_context(exclusive_lock(lock, tr("Рабочая область открыта в другом окне")))
        return stack

    @staticmethod
    def release(record, lock):
        if not record.exists():
            with suppress(OSError):
                lock.unlink(missing_ok=True)

    def resume(self, record):
        try:
            lease = self.reserve(record)
        except (OSError, ValueError):
            return  # Another window owns this operation.
        with lease:
            try:
                data = json.loads(checked(record).read_text("utf8"))
                if data["workspace"] != str(self.workspace.file):
                    raise ValueError(tr("Корень рабочей области изменён"))
                targets = list(remaining_paths(record, data))
                if (not targets or not isinstance(data["label"], str) or type(data.get("total", 0)) is not int
                        or any(type(item["root"]) is not bool or type(item["mtime"]) is not int
                               or not isinstance(item["identity"], list) or len(item["identity"]) != 3
                               for _, _, item in targets)):
                    raise ValueError(tr("Путь к исходникам изменился"))
                protected = list(protected_paths(self.workspace.state, {"id": None, "path": ""}, self.workspace.index))
                if any(p.is_relative_to(path) for _, path, _ in targets for p in protected):
                    raise ValueError(tr("Путь изменился после подтверждения"))
                self.enqueue(record, data, lease)
            except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
                self.workspace.events.add("error", tr("Проекты"), str(error), str(record))

    def start(self, targets, label):
        record = self.folder / (uuid4().hex + ".json")
        data = dict(workspace=str(self.workspace.file), label=label, targets=[
            dict(path=str(path), identity=identity(info), mtime=info.st_mtime_ns, root=root)
            for path, info, root in targets])
        try:
            with self.reserve(record) as lease:
                # 注册表写入可能耗时。移动第一项之前重新核对整批目标。
                for path, _, item in remaining_paths(record, data):
                    verify_target(path, item)
                write_json(record, data, durable=True)
                for path, temporary, item in remaining_paths(record, data):
                    verify_target(path, item)
                    rename_new(path, temporary)
                    verify_target(temporary, item)
                self.enqueue(record, data, lease)
        except (OSError, ValueError, RuntimeError) as error:
            return restore(record, data, error)
        return None

    def enqueue(self, record, data, lease):
        label = tr("Удаление исходников · {label}", {"label": data["label"]})
        paths = {path for _, path, _ in remaining_paths(record, data)}

        def publish(process, state="running", message=label):
            item = dict(chainId=record.stem, removal=True, state=state, process=process, message=message)
            with self.lock:
                self.jobs[record.stem] = item

        activity = ProcessLog(publish, label, 1)
        activity.control.commit()
        activity.step(tr("Проверка исходников"))
        resources = lease.pop_all()

        @localized
        def run():
            try:
                with workspace_scope(self.workspace):
                    check_stop(self.stopped)
                    self.finish(record, data, activity)
                    record.unlink()
            except OperationStopped:
                return  # The record remains for the next reader.
            except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
                message = restore(record, data, error)
                self.workspace.events.add("error", tr("Проекты"), message)
                publish(activity.finish("error"), "error", message)
            else:
                publish(activity.finish("done"), "done", tr("Исходники удалены безвозвратно"))
            finally:
                resources.close()
                with self.lock:
                    self.active.difference_update(paths)

        with self.lock:
            self.active.update(paths)
            self.pending.append(run)
            if not self.running:
                self.running = True
                self.worker = threading.Thread(target=self.drain, name="source-removal", daemon=True)
                self.worker.start()

    def drain(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.running = False
                    return
                task = self.pending.popleft()
            task()

    def finish(self, record, data, activity):
        remaining = walk_targets(record, data, self.stopped)
        if "total" not in data:
            data["total"] = remaining
            write_json(record, data, durable=True)
        total = data["total"]
        done = total - remaining
        if done < 0:
            raise ValueError(tr("Путь изменился после подтверждения"))
        activity.step(tr("Удаление исходников"))
        activity.files(done, total)

        def deleted():
            nonlocal done
            done += 1
            activity.files(done, total)

        walk_targets(record, data, self.stopped, deleted)

    def close(self):
        self.stopped.set()
        if self.worker:
            self.worker.join()
