"""Delete registered project sources only on explicit detach with deleteSources=True."""

from collections import deque
from contextlib import ExitStack, contextmanager, suppress
import errno
import json
import os
from pathlib import Path
import re
import stat
import threading
from time import sleep, time
from uuid import uuid4
from xml.etree import ElementTree as ET

from language import localized, tr
from process_log import ProcessLog
from reader_processes import OperationStopped
from sources import METADATA_DIRS, external_descriptor, identify, linked
from storage import (REMOVAL_ID_LENGTH, checked, copy_exclusive, exclusive_lock, load_registry, rename_new,
                     root_key, workspace_scope, write_json)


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
    # 子项可能已经接近 MAX_PATH。保留绝对路径和链接检查，使用 Windows 扩展路径。
    if os.name == "nt" and not str(path).startswith("\\\\?\\"):
        name = str(path)
        path = Path("\\\\?\\" + ("UNC\\" + name[2:] if name.startswith("\\\\") else name))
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
        token = record.stem[:REMOVAL_ID_LENGTH]
        yield original, original.with_name(f".bt-{token}-{number}"), item


class RemovalDeferred(ValueError):
    """An unavailable source volume is not evidence that a file was removed."""


def ensure_volume(path, item):
    try:
        parent = checked(path.parent).stat()
        if (parent.st_dev == item["identity"][0]
                and parent.st_ino == item["parent"]):
            return
    except (OSError, ValueError, RuntimeError):
        pass
    raise RemovalDeferred(tr("Удаление отложено. Проверьте подключение диска и путь {path}", {"path": str(path)}))


def present(path, item):
    ensure_volume(path, item)
    try:
        info = path.lstat()
    except FileNotFoundError:
        ensure_volume(path, item)
        return False
    except OSError as error:
        raise RemovalDeferred(tr("Удаление отложено. Проверьте подключение диска и путь {path}", {"path": str(path)})) from error
    if info.st_dev != item["identity"][0]:
        raise RemovalDeferred(tr("Удаление отложено. Проверьте подключение диска и путь {path}", {"path": str(path)}))
    return True


def payload(slot, item):
    if "container" not in item:
        return slot
    info = checked(slot).lstat()
    if not stat.S_ISDIR(info.st_mode) or identity(info) != item["container"]:
        raise ValueError(tr("Путь изменился после подтверждения"))
    return slot / "0"


def remove_container(slot, item):
    if "container" in item and present(slot, item):
        payload(slot, item)
        slot.rmdir()


UNSUPPORTED = (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP)


def stage_target(record, data, original, slot, item):
    for attempt in range(3):
        verify_target(original, item)
        try:
            rename_new(original, slot)
            return
        except OSError as error:
            if error.errno in UNSUPPORTED:
                break
            if attempt == 2 or getattr(error, "winerror", None) not in (5, 32, 33) or os.path.lexists(slot):
                raise
            sleep(0.05)
    # 文件系统不支持排他重命名。先排他创建私有目录并记录其身份，再向里面移动。
    checked(slot).mkdir(mode=0o700)
    item["container"] = identity(slot.lstat())
    try:
        write_json(record, data, durable=True)
        verify_target(original, item)
        target = payload(slot, item)
        if os.path.lexists(target):
            raise FileExistsError(str(target))
        original.rename(target)
    except BaseException:
        remove_container(slot, item)
        raise


def return_target(source, original):
    try:
        rename_new(source, original)
        return
    except OSError as error:
        if error.errno not in UNSUPPORTED:
            raise
    checked(original)
    if os.name == "nt":
        source.rename(original)  # Windows rename never replaces an existing path.
    elif source.is_dir():
        # POSIX 只能替换空目录。先排他占用原名，恢复失败时只清理自己的空目录。
        original.mkdir(mode=0o700)
        reserved = original.lstat()
        try:
            source.rename(original)
        except OSError:
            with suppress(OSError):
                if os.path.samestat(original.lstat(), reserved):
                    original.rmdir()
            raise
    else:
        saved = source.lstat()
        try:
            os.link(source, original)
        except OSError as error:
            if error.errno not in (*UNSUPPORTED, errno.EPERM):
                raise
            copy_exclusive(source, original)
        current = source.lstat()
        if (identity(current) != identity(saved) or current.st_size != saved.st_size
                or current.st_mtime_ns != saved.st_mtime_ns):
            raise ValueError(tr("Путь изменился после подтверждения"))
        source.unlink()


def reconnect(record, data):
    # Device numbers can change on remount. Only trust a recorded parent together
    # with a surviving staged entry. Keep the new device check for the entire job.
    volumes = {}
    targets = list(remaining_paths(record, data))
    for _, slot, item in targets:
        try:
            parent = checked(slot.parent).stat()
            if parent.st_dev == item["identity"][0] or parent.st_ino != item["parent"]:
                continue
            entry = checked(slot).lstat()
        except (OSError, ValueError, RuntimeError):
            continue  # present() will defer if the volume is unavailable.
        expected = item.get("container", item["identity"])
        if entry.st_dev == parent.st_dev and identity(entry)[1:] == expected[1:]:
            volumes[slot.parent, item["parent"], item["identity"][0]] = parent.st_dev
    for _, slot, item in targets:
        device = volumes.get((slot.parent, item["parent"], item["identity"][0]))
        if device is not None:
            item["identity"][0] = device
            if "container" in item:
                item["container"][0] = device


def check_volumes(record, data):
    for _, path, item in remaining_paths(record, data):
        present(path, item)


def restore(record, data, error, *, busy=False, moved=None):
    reason = str(error)
    targets = list(remaining_paths(record, data))
    pending = []
    paths = []
    for original, temporary, item in targets:
        if moved is not None and original not in moved:
            if os.path.lexists(original):
                paths.append(str(original))
            continue
        if os.path.lexists(original):
            # 若在两次移动之间崩溃，仍在原处且身份完全相同的目标无需恢复。
            if moved is None and "total" not in data:
                try:
                    verify_target(original, item)
                    remove_container(temporary, item)
                    if not present(temporary, item):
                        paths.append(str(original))
                        continue
                except (OSError, ValueError, RuntimeError):
                    pass
            busy = True
        if present(temporary, item):
            pending.append((original, temporary, item))
            try:
                verify_target(payload(temporary, item), item, partial=True)
            except (OSError, ValueError, RuntimeError):
                busy = True
    # 任一原名被占用都不能把其它旧目录接到新项目下。
    if not busy:
        for original, temporary, item in pending:
            try:
                source = payload(temporary, item)
                verify_target(source, item, partial=True)
                return_target(source, original)
                remove_container(temporary, item)
                reason = reason.replace(str(source), str(original))
                paths.append(str(original))
            except (OSError, ValueError, RuntimeError):
                break
    leftovers = [str(path) for _, path, item in pending if present(path, item)]
    paths.extend(leftovers)
    message = tr("Удаление исходников остановлено. {error}. Остались файлы и папки · {paths}", {
        "error": reason, "paths": ", ".join(paths) or str(record)})
    if leftovers:
        # The caller reports the failure. Keep the record only to identify the remaining paths.
        write_json(record, dict(data, held=message), durable=True)
    else:
        record.unlink(missing_ok=True)
    return message


def walk_targets(record, data, stopped, deleted=None):
    count = 0
    for _, path, item in remaining_paths(record, data):
        check_stop(stopped)
        if not present(path, item):
            if "total" not in data:
                raise ValueError(tr("Путь изменился после подтверждения"))
            continue
        slot = path
        path = payload(slot, item)
        if "container" in item:
            try:
                path.lstat()
            except FileNotFoundError:
                if "total" not in data:
                    raise
                if deleted:
                    remove_container(slot, item)
                continue
        if verify_target(path, item, partial="total" in data):
            count += delete_directory(path, project_root=item["root"], stopped=stopped, deleted=deleted)
        else:
            if deleted:
                path.unlink()
                deleted()
            count += 1
        if deleted:
            remove_container(slot, item)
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
        self.importing = None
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
        # 同一工作区的窗口可能由不同的进程服务。只认记录中身份相符的目录或文件。
        paths = set()
        for record in self.folder.glob("*.json"):
            if not re.fullmatch("[a-f0-9]{32}", record.stem):
                continue
            try:
                data = json.loads(checked(record).read_text("utf8"))
                if data["workspace"] != str(self.workspace.file):
                    continue
                reconnect(record, data)
                for _, slot, item in remaining_paths(record, data):
                    if present(slot, item):
                        verify_target(payload(slot, item), item, partial=True)
                        paths.add(slot)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, IndexError):
                continue
        return paths

    @contextmanager
    def import_lease(self, paths):
        # 用稳定的工作区锁协调不同进程的登记和回退，不依赖另一个窗口的内存状态。
        with ExitStack() as resources:
            for path in paths:
                lock = self.workspace.runtime / "imports" / (root_key(path) + ".lock")
                resources.enter_context(exclusive_lock(lock, tr("Рабочая область открыта в другом окне")))
            yield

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
                               or type(item["parent"]) is not int
                               or not isinstance(item["identity"], list) or len(item["identity"]) != 3
                               for _, _, item in targets)):
                    raise ValueError(tr("Путь к исходникам изменился"))
                if data.get("held"):
                    # A disconnected volume does not prove that the user cleared the leftovers.
                    with suppress(RemovalDeferred):
                        reconnect(record, data)
                        if not any(present(slot, item) for _, slot, item in targets):
                            record.unlink()
                    return
                protected = list(protected_paths(self.workspace.state, {"id": None, "path": ""}, self.workspace.index))
                if any(p.is_relative_to(path) for _, path, _ in targets for p in protected):
                    raise ValueError(tr("Путь изменился после подтверждения"))
                self.enqueue(record, data, lease, resumed=True)
            except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
                self.workspace.events.add("error", tr("Проекты"), str(error), str(record))

    def start(self, targets, project):
        record = self.folder / (uuid4().hex + ".json")
        data = dict(workspace=str(self.workspace.file), label=project["label"], project=project["path"], targets=[
            dict(path=str(path), identity=identity(info), mtime=info.st_mtime_ns, root=root)
            for path, info, root in targets])
        moved = set()
        try:
            with self.import_lease([Path(project["path"])]), self.reserve(record) as lease:
                try:
                    # 注册表写入可能耗时。移动第一项之前重新核对整批目标。
                    for path, _, item in remaining_paths(record, data):
                        verify_target(path, item)
                        item["parent"] = path.parent.stat().st_ino
                    write_json(record, data, durable=True)
                    for path, temporary, item in remaining_paths(record, data):
                        stage_target(record, data, path, temporary, item)
                        moved.add(path)
                        source = payload(temporary, item)
                        try:
                            verify_target(source, item)
                        except ValueError:
                            # 刚刚移动的是已被替换的目录。原样退回，不让它进入删除队列。
                            if present(temporary, item):
                                return_target(source, path)
                                remove_container(temporary, item)
                                moved.remove(path)
                            raise
                    self.enqueue(record, data, lease)
                except (OSError, ValueError, RuntimeError) as error:
                    return restore(record, data, error, moved=moved)
        except (OSError, ValueError, RuntimeError) as error:
            return str(error)
        return None

    def begin_import(self, paths, control):
        self.importing = (set(paths), control, threading.Event())

    def end_import(self):
        if self.importing:
            self.importing[2].set()
            self.importing = None

    def recover(self, record, data, error):
        try:
            check_volumes(record, data)
            project = Path(data["project"])
            originals = {path for path, _, _ in remaining_paths(record, data)}
            originals.add(project)

            def overlaps(folder):
                return any(path.is_relative_to(folder) or folder.is_relative_to(path) for path in originals)

            while True:
                # 只在锁内决定能否归还。停止导出后在锁外等待它退出，避免阻塞登记和关闭。
                with self.workspace.guard:
                    active = self.importing
                    if not active or not any(overlaps(path) for path in active[0]) or active[1].committed:
                        with ExitStack() as leases:
                            try:
                                leases.enter_context(self.import_lease([project]))
                            except ValueError:
                                return restore(record, data, error, busy=True)
                            saved = json.loads(checked(self.workspace.file).read_text("utf8"))
                            busy = any(overlaps(Path(row["path"])) for state in (self.workspace.state, saved)
                                       for row in state["projects"])
                            return restore(record, data, error, busy=busy)
                    _, control, finished = active
                    control.stop()
                finished.wait()
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as failure:
            return str(failure)

    def enqueue(self, record, data, lease, *, resumed=False):
        label = tr("Удаление исходников · {label}", {"label": data["label"]})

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
                    if resumed:
                        reconnect(record, data)
                    check_volumes(record, data)
                    self.finish(record, data, activity)
                    for _, slot, item in remaining_paths(record, data):
                        if present(slot, item):
                            raise ValueError(tr("Путь изменился после подтверждения"))
                    record.unlink()
            except OperationStopped:
                return  # The record remains for the next reader.
            except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
                message = self.recover(record, data, error)
                self.workspace.events.add("error", tr("Проекты"), message)
                publish(activity.finish("error"), "error", message)
            else:
                publish(activity.finish("done"), "done", tr("Исходники удалены безвозвратно"))
            finally:
                resources.close()

        with self.lock:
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
