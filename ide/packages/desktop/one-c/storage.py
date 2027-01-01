"""Local IDE files and the per-profile index used by the starter and removal checks."""

from language import tr
from contextlib import contextmanager
from contextvars import ContextVar
import errno
from functools import wraps
from hashlib import file_digest, sha256
import shutil
import stat
import sys
import json
import os
from pathlib import Path
import re
import tempfile
import time
from unicodedata import normalize
from uuid import uuid4


def profile():
    return Path(os.environ.get("ZCODE_DATA_BASE_DIR") or Path.home() / ".zcode").resolve() / "one-c"


def same_name(left, right):
    """Only accept canonical variants that the volume treats as one path."""
    return normalize("NFD", str(left)) == normalize("NFD", str(right)) and left.samefile(right)


def _disk_child(parent, name):
    child = parent / name
    if not name.isascii():
        wanted = normalize("NFD", name)
        try:
            with os.scandir(parent) as entries:
                for entry in entries:
                    if entry.name == name:
                        break
                    if normalize("NFD", entry.name) == wanted and child.samefile(entry.path):
                        return Path(entry.path)
        except OSError:
            pass  # A parent can allow traversal without listing its contents.
    return child


def disk_path(path):
    """Finder can decompose a name that APFS stored composed, or vice versa."""
    if sys.platform != "darwin" or str(path).isascii():
        return path
    current = Path(path.anchor)
    for name in path.parts[1:]:
        current = _disk_child(current, name)
    return current


def workspace_path(root):
    if sys.platform != "darwin" or str(root).isascii():
        return root
    # Existing workspaces use the exact path in the marker for the registry and locks.
    try:
        marker = checked(root / ".BetterTools/workspace-id.json")
        if not marker.is_file():
            return disk_path(root)
        saved = Path(json.loads(marker.read_bytes())["workspacePath"])
        if saved == root or same_name(saved, root):
            return saved
    except (OSError, ValueError, TypeError, KeyError):
        pass  # open_registry validates damaged or unrelated markers.
    return disk_path(root)


def root_key(root):
    # The same hash also serves non-path identifiers and individual files.
    if sys.platform == "darwin" and not str(root).isascii() and os.path.isabs(root) and Path(root).is_dir():
        root = workspace_path(Path(root))
    return sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()


def checked(path):
    if path.resolve() != path or path.is_symlink():
        raise ValueError(tr("Служебный путь не должен содержать ссылок: {path}", {'path': format(path)}))
    return path


class ProjectBusy(ValueError):
    """Another writer or the platform is using the project."""


@contextmanager
def exclusive_lock(file, busy, *, project=False):
    """Hold a non-blocking process lock until the file handle closes."""
    checked(file).parent.mkdir(parents=True, exist_ok=True)
    with file.open("rb" if project and file.name == ".gitignore" else "a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                if project:
                    lock.seek(0, os.SEEK_END)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if not project:
                raise ValueError(busy) from exc
            # Some shared volumes have no locks. Ordinary saves must still work there.
            # Windows can map ERROR_SHARING_BUFFER_EXCEEDED (36) to EACCES.
            if exc.errno in (errno.EACCES, errno.EAGAIN) and getattr(exc, "winerror", None) not in (36, 50):
                raise ProjectBusy(busy) from exc
        yield


def _shared(path, flags):
    # Обычное чтение в Windows не даёт переименовать или удалить открытый файл.
    import ctypes as ct
    import msvcrt
    from ctypes import wintypes as wt
    create = ct.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ct.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
    create.restype = wt.HANDLE
    # GENERIC_READ, FILE_SHARE_READ | WRITE | DELETE, OPEN_EXISTING
    handle = create(str(path), 0x80000000, 7, None, 3, 0, None)
    if handle == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    return msvcrt.open_osfhandle(handle, flags)


def open_shared(path):
    """Read a source file in the background without getting in the way of the user, 1C or Git."""
    return open(path, "rb", opener=_shared if os.name == "nt" else None)


_workspace = ContextVar("bettertools_workspace", default=None)


@contextmanager
def workspace_scope(workspace):
    token = _workspace.set(workspace)
    try:
        yield
    finally:
        _workspace.reset(token)


def workspace_method(fn):
    @wraps(fn)
    def invoke(self, *args, **kwargs):
        with workspace_scope(self):
            return fn(self, *args, **kwargs)
    return invoke


def in_workspace(fn):
    """Capture only the reader's workspace, never a request's cancellation scope."""
    workspace = _workspace.get()

    def run(*args, **kwargs):
        with workspace_scope(workspace):
            return fn(*args, **kwargs)
    return run


def local_dir(root):
    return checked(root / ".BetterTools")


def runtime(root):
    return checked(root / ".metadata" / "BetterTools")


def known_workspaces():
    """Read the starter catalog or its registry fallback without scanning project trees."""
    home = profile()
    try:
        entries = json.loads(checked(home / "launcher.json").read_bytes())
    except (OSError, ValueError):
        entries = []
    if not isinstance(entries, list) or not entries:
        entries = []
        for index in (home / "workspaces").glob("*.json"):
            try:
                entry = json.loads(checked(index).read_bytes())
            except (OSError, ValueError):
                continue
            if isinstance(entry, dict):
                entries.append({"path": entry.get("workspacePath")})
    for entry in entries:
        path = entry.get("path") if isinstance(entry, dict) else None
        if isinstance(path, str) and Path(path).is_absolute():
            try:
                root = Path(path)
                runtime(root)
                yield root, entry.get("name")
            except (OSError, ValueError):
                continue


def known_runtimes():
    for root, _ in known_workspaces():
        yield runtime(root)


def workspace_runtime():
    """Capture the active workspace directory before handing work to a listener."""
    return getattr(_workspace.get(), "runtime", None)


def designer_password_in_args():
    """Only the active reader can opt in, never a project or connection request."""
    return getattr(_workspace.get(), "designer_password_in_args", False) is True


def external_build_records(source):
    """The caller writes to the active area and may verify results from other known areas."""
    active = workspace_runtime()
    if active is None:
        raise ValueError(tr("Откройте рабочую область для сборки внешних объектов"))
    key = "external-builds/" + root_key(source) + ".json"
    yield checked(active / key)
    for root in known_runtimes():
        if root != active:
            try:
                yield checked(root / key)
            except (OSError, ValueError):
                continue


def workspace_service_dirs():
    workspace = _workspace.get()
    if workspace is None:
        return ()
    root = Path(workspace.state["workspacePath"])
    return (workspace.runtime, local_dir(root))


TEXT_SOURCES = (".bsl", ".xml", ".txt", ".html")
MAX_DIFF_BYTES = 32 * 1024 * 1024


def remember_source(root, path, raw):
    """Save a pre-edit source only for applications of the active workspace."""
    status = getattr(_workspace.get(), "base_status", None)
    if status and raw is not None and path.suffix.lower() in TEXT_SOURCES and len(raw) <= MAX_DIFF_BYTES:
        status.remember(root, path.relative_to(root).as_posix(), raw)


def source_version(workspace, digest):
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError(tr("Некорректная версия исходника"))
    return checked(workspace.runtime / "sync" / "originals" / digest[:2] / digest)


def project_data(source, workspace=None, projects=None):
    ws = workspace or _workspace.get()
    source = Path(source)
    if ws is None:
        # Standalone operations without a reader use the directly opened dump.
        return checked(runtime(source.parent if source.is_file() else source) / "projects" / root_key(source))
    for project in (projects if projects is not None else ws.state["projects"]):
        if Path(project["path"]) == source and re.fullmatch(r"main|[a-f0-9]{32}", project["id"]):
            return checked(ws.runtime / "projects" / ws.file.parent.name / project["id"])
    return checked(ws.runtime / "projects" / root_key(source))


def project_identity(root):
    """A project may move, or another dump may take its place under the same name."""
    ws = _workspace.get()
    key = next((p["id"] for p in ws.state["projects"] if Path(p["path"]) == root), None) if ws else None
    info = checked(root).stat()
    return [key, str(root), info.st_dev, info.st_ino]


def project_lock(root):
    # All workspaces use the same settings folder. A queued merge can reach the
    # project before its settings exist. Lock the ignore file at EOF, without changing it.
    marker = local_dir(root) / ".gitignore"
    if not marker.is_file():
        if workspace_runtime():
            prepare_private_dir(marker.parent)
        else:
            marker = runtime(root) / "write.lock"
    return exclusive_lock(marker, tr("Другая операция записывает файлы проекта. Повторите позже."), project=True)


_process_temp = ContextVar("process_temp", default=None)


@contextmanager
def process_temp(folder):
    """Use the lifetime of the batch or service that owns this directory."""
    token = _process_temp.set(folder)
    try:
        yield
    finally:
        _process_temp.reset(token)


def isolated_export_temp(run):
    """A cancelled export may leave v8*.tmp. Reap the batch before removing its private temp."""
    @wraps(run)
    def invoke(args, *values, **options):
        export = "/DumpConfigToFiles" in args or list(args[1:3]) == ["config", "export"]
        if not export or _workspace.get() is None:
            return run(args, *values, **options)
        with temporary_directory(prefix="bt-platform-", ignore_cleanup_errors=True) as folder:
            with process_temp(folder):
                return run(args, *values, **options)

    return invoke


def temp_parent():
    workspace = _workspace.get()
    if workspace is None:  # Standalone CLI tools have no active workspace.
        return None
    path = checked(workspace.runtime / "tmp")
    path.mkdir(parents=True, exist_ok=True)
    return path


def temporary_directory(**options):
    return tempfile.TemporaryDirectory(dir=temp_parent(), **options)


@contextmanager
def import_staging():
    """A returned tree can contain other writers' files. Keep it on a restore conflict."""
    parent = temp_parent()
    if os.name == "nt" and parent:
        # mkdtemp 的 0700 在 Windows 上会阻断继承，重命名后项目仍带着临时目录的权限。
        root = checked(parent / ("bt-import-" + uuid4().hex))
        root.mkdir()
    else:
        root = Path(tempfile.mkdtemp(prefix="bt-import-", dir=parent)).resolve()
    retained = set()
    try:
        yield root, retained
    finally:
        if not retained:
            try:
                shutil.rmtree(root)
            except OSError as error:
                # 登记已经完成时不能再把清理失败当成导入失败，也不能覆盖原来的错误。
                workspace = _workspace.get()
                if workspace is None:
                    raise
                workspace.events.add("warning", tr("Проекты"), tr("Не удалось удалить временную папку импорта"),
                                     f"{root} · {error}")


def same_inheritance(source, target):
    """If Windows inheritance differs or cannot be read, create files at the destination."""
    if os.name != "nt":
        return True
    import ctypes as ct
    from ctypes import wintypes as wt
    read = ct.WinDLL("advapi32", use_last_error=True).GetFileSecurityW
    read.argtypes = [wt.LPCWSTR, wt.DWORD, ct.c_void_p, wt.DWORD, ct.POINTER(wt.DWORD)]
    read.restype = wt.BOOL

    def dacl(path):
        size = wt.DWORD()
        read(str(path), 4, None, 0, ct.byref(size))  # DACL_SECURITY_INFORMATION
        if size.value:
            buffer = ct.create_string_buffer(size.value)
            if read(str(path), 4, buffer, len(buffer), ct.byref(size)):
                # SE_DACL_PROTECTED 仅控制父目录自身是否继承，不改变传给子项的 ACE。
                control = wt.WORD.from_buffer(buffer, 2)
                control.value &= ~0x1000
                return buffer.raw
        return None

    inherited = dacl(source)
    return inherited is not None and inherited == dacl(target)


def process_env(env=None):
    temp = _process_temp.get() or temp_parent()
    if not temp:
        return env
    return dict(os.environ if env is None else env, TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))


REMOVAL_ID_LENGTH = 8
REMOVAL_PATTERN = "[.]bt-" + "[0-9a-f]" * REMOVAL_ID_LENGTH + "-[0-9]"
_REMOVAL = re.compile(REMOVAL_PATTERN + "+", re.ASCII | re.IGNORECASE)


def is_removal_name(name):
    return name.startswith(".") and _REMOVAL.fullmatch(name) is not None


def is_service_path(path):
    parts = [p.lower() for p in path.parts]
    if any(is_removal_name(part) for part in parts):
        return True
    return ".bettertools" in parts or any(
        pair in {(".build", "bettertools"), (".metadata", "bettertools"), (".better-tools", "logs")}
        for pair in zip(parts, parts[1:])
    )


def publication_dir(target):
    """Use workspace scratch whenever atomic file publication permits it."""
    temp = temp_parent()
    if temp and temp.stat().st_dev == target.parent.stat().st_dev:
        return temp
    return target.parent


def publish_new(source, target):
    """Create a file without replacing anything, including across volumes."""
    if source.stat().st_dev == target.parent.stat().st_dev:
        os.link(source, target)
        return
    publish_copy(source, target)


def publish_copy(source, target, validate=None):
    """Publish an independent copy, even when source and target share a volume."""
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        stage = Path(out.name)
    try:
        shutil.copyfile(source, stage)
        if validate:
            validate(stage)
        else:
            shutil.copymode(source, stage)
        os.link(stage, target)
    finally:
        stage.unlink(missing_ok=True)


def publish_base(source, target):
    try:
        publish_new(source, target)
        return
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.ENOSYS, errno.EXDEV, errno.EINVAL):
            raise
    # Some volumes do not support hard links. Never open an existing base for writing.
    copy_exclusive(source, target)


def copy_exclusive(source, target):
    with source.open("rb") as data:
        created = None
        try:
            with target.open("xb") as out:
                created = os.fstat(out.fileno())
                if hasattr(os, "fchmod"):
                    os.fchmod(out.fileno(), stat.S_IMODE(source.stat().st_mode))
                shutil.copyfileobj(data, out)
        except OSError:
            if created and target.exists() and os.path.samestat(created, target.lstat()):
                target.unlink()
            raise


def replace_file(source, target):
    if source.stat().st_dev == target.parent.stat().st_dev:
        os.replace(source, target)
        return
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        stage = Path(out.name)
    try:
        shutil.copy2(source, stage)
        os.replace(stage, target)
    finally:
        stage.unlink(missing_ok=True)


def restore_files(removed, backup, error, *, recursive=False):
    # 逐项恢复，保留备份。直接排他创建，避免临时文件被占用时留下硬链接。
    failed = False
    for path, saved in removed:
        try:
            checked(path)
            if checked(saved).is_dir():
                path.mkdir(exist_ok=True)
                if recursive:
                    removed.extend((path / child.name, child) for child in saved.iterdir())
            else:
                copy_exclusive(saved, path)
                shutil.copystat(saved, path)
        except (OSError, ValueError):
            failed = True
    if failed:
        message = tr("Не все файлы удалось вернуть. Копия сохранена в {backup}", {'backup': format(backup)})
        if isinstance(error, OSError) and error.strerror:
            error.strerror += "\n" + message
        else:
            error.args = (f"{error}\n{message}",)


def rename_new(source, target):
    """Rename atomically, including the case of an empty competing directory."""
    checked(source)
    checked(target)
    if os.name == "nt":
        source.rename(target)
        return
    # POSIX rename 会覆盖刚出现的空目录。检查后再 rename 仍有竞争窗口。
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    old, new = os.fsencode(source), os.fsencode(target)
    if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(old, new, 4)  # RENAME_EXCL
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, old, -100, new, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))
    if result:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))


def move_verified(source, target, *, on_verified=None):
    """No clobber. A cross-volume move retires only entries in the verified inventory."""
    checked(source)
    checked(target)
    if target.exists():
        raise FileExistsError(tr("Целевая папка или файл уже существует · {target}", {'target': format(target)}))
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.stat().st_dev == target.parent.stat().st_dev:
        source.rename(target)
        return
    entries = [source]
    files = {}
    for path in entries:
        info = checked(path).lstat()
        if stat.S_ISDIR(info.st_mode):
            entries.extend(path.iterdir())
        elif stat.S_ISREG(info.st_mode):
            files[path] = info
        else:
            raise ValueError(tr("Недопустимый тип файла · {path}", {'path': format(path)}))
    for path in entries:
        dest = checked(target / path.relative_to(source))
        if path not in files:
            dest.mkdir()
            continue
        digest = sha256()
        with path.open("rb") as src, dest.open("xb") as dst:
            while chunk := src.read(1024 * 1024):
                digest.update(chunk)
                dst.write(chunk)
        with dest.open("rb") as dst:
            if digest.digest() != file_digest(dst, "sha256").digest():
                raise ValueError(tr("Копия не прошла проверку · {dest}", {'dest': format(dest)}))
        shutil.copystat(path, dest)
        if on_verified:
            on_verified(dest)
    removed = []
    try:
        for path in reversed(entries):
            if path in files:
                now, old = checked(path).lstat(), files[path]
                if not os.path.samestat(now, old) or (now.st_size, now.st_mtime_ns) != (old.st_size, old.st_mtime_ns):
                    raise ValueError(tr("Файл изменился при переносе · {path}", {'path': format(path)}))
                path.unlink()
            else:
                checked(path).rmdir()
            removed.append(path)
    except BaseException as error:
        # 文件占用可能中断删除。先恢复父目录，不覆盖期间新建的文件。
        restore_files([(p, target / p.relative_to(source)) for p in reversed(removed)], target, error)
        raise


def file_version(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _publish_write(tmp, path):
    if os.name != "nt":
        return os.replace(tmp, path)
    # A reader can briefly block replacement. Never retry over a newer publication.
    before = file_version(path)
    for delay in (0.01, 0.02, 0.04, 0.08):
        try:
            return os.replace(tmp, path)
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)
            if file_version(path) != before:
                raise
    os.replace(tmp, path)


def atomic_write(path, content, *, durable=False, in_target=False):
    checked(path).parent.mkdir(parents=True, exist_ok=True)
    # 在 Windows 上同卷重命名会保留源目录的权限。跨权限边界发布时必须在目标目录创建文件。
    folder = path.parent if in_target else publication_dir(path)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as file:
        tmp = Path(file.name)
    try:
        with tmp.open("wb") as out:
            out.write(content)
            if durable:
                out.flush()
                os.fsync(out.fileno())
        _publish_write(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path, data, *, durable=False):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf8"), durable=durable)


def prepare_private_dir(folder):
    checked(folder)
    folder.mkdir(parents=True, exist_ok=True)
    # Only ignore our directory, even in repositories without a top-level .gitignore.
    try:
        with (folder / ".gitignore").open("x", encoding="ascii") as ignore:
            ignore.write("*\n")
    except FileExistsError:
        pass
    return folder


EXTERNAL_FOLDER_MARKER = Path(".BetterTools/external-folder.json")


def add_ignore_rules(path, rules):
    with checked(path).open("a+b") as ignore:
        ignore.seek(0)
        raw = ignore.read()
        lines = raw.splitlines()
        if any(lines[i:i + len(rules)] == rules for i in range(len(lines))):
            return
        eol = b"\r\n" if b"\r\n" in raw else b"\n"
        block = eol.join(rules) + eol
        ignore.write((eol if raw and not raw.endswith(b"\n") else b"") + block)


def remove_empty_service(directory):
    if not directory.is_dir():
        return
    ignore = directory / ".gitignore"
    if set(directory.iterdir()) == {ignore} and checked(ignore).read_bytes() in (b"*\n", b"*\r\n"):
        ignore.unlink()
    if not any(directory.iterdir()):
        directory.rmdir()
        if directory.parent.name == ".build" and not any(directory.parent.iterdir()):
            directory.parent.rmdir()


def migrate_folder(old, dest):
    if not checked(old).is_dir():
        return
    if not checked(dest).exists():
        move_verified(old, dest)
        return
    for item in old.iterdir():
        target = dest / item.name
        if not target.exists():
            move_verified(item, target)
        elif checked(item).is_dir() and checked(target).is_dir():
            migrate_folder(item, target)
        else:
            # Keep both versions rather than overwrite an existing backup.
            move_verified(item, dest / (item.name + "-" + uuid4().hex))
    old.rmdir()


def prepare_external_ignores(root):
    # 既有仓库可能整体忽略 .BetterTools。只放行可移植标记，保留其余规则。
    add_ignore_rules(root / ".gitignore", [b"/bin/"])
    add_ignore_rules(root / ".gitignore",
                     [b"!/.BetterTools/", b"/.BetterTools/*", b"!/.BetterTools/external-folder.json"])
    add_ignore_rules(local_dir(root) / ".gitignore", [b"!/external-folder.json"])


def prepare_source(root, workspace, projects=None):
    if is_service_path(root):
        raise ValueError(tr("Выберите папку вне служебных каталогов IDE"))
    folder = prepare_private_dir(local_dir(root))
    if checked(root / EXTERNAL_FOLDER_MARKER).is_file():
        prepare_external_ignores(root)
    legacy = checked(root / ".build" / "BetterTools")
    artifacts = project_data(root, workspace, projects)
    if legacy.is_dir():
        if root == Path(workspace.state["workspacePath"]) and workspace.file != workspace.index:
            key = workspace.file.parent.name
            previous = checked(legacy / key)
            if previous.is_dir():
                for name in ("workspace.json", "tabs.json", "layout.json"):
                    old, dest = checked(previous / name), checked(folder / key / name)
                    if old.is_file() and not dest.exists():
                        move_verified(old, dest)
                migrate_folder(previous / "sync", workspace.runtime / "legacy-sync" / key)
                if not any(previous.iterdir()):
                    previous.rmdir()
        for kind in ("merge", "Removed", "support", "xml"):
            migrate_folder(legacy / kind, artifacts / kind)
        remove_empty_service(legacy)
    for old in (workspace.home / "support" / root_key(root)).glob("*.bin"):
        target = checked(artifacts / "support" / old.name)
        if not target.exists() and re.fullmatch(r"[a-f0-9]{64}\.bin", old.name):
            data = checked(old).read_bytes()
            if sha256(data).hexdigest() == old.stem:
                atomic_write(target, data)
    return folder


def registry_path(entry):
    key = entry["storageId"]
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
        raise ValueError(tr("Неверный идентификатор хранилища рабочей области"))
    return checked(local_dir(Path(entry["workspacePath"])) / key / "workspace.json")


def load_registry(index):
    entry = json.loads(index.read_text("utf8"))
    if "storageId" not in entry:
        return index, entry
    file = registry_path(entry)
    try:
        old = Path(entry["workspacePath"]) / ".build" / "BetterTools" / entry["storageId"] / "workspace.json"
        current = file if file.exists() else checked(old)
        state = json.loads(current.read_text("utf8"))
    except FileNotFoundError:
        # Recover the registry snapshot if settings were removed.
        del entry["storageId"]
        return file, entry
    if state["workspacePath"] != entry["workspacePath"]:
        raise ValueError(tr("Корень рабочей области изменён"))
    return file, state


def _initial_registry(root, state):
    """An older reader could create an empty area or auto-attach a directly opened dump."""
    projects = state["projects"]
    return (state.get("revision") == 0 and not state.get("apps") and not state.get("defaults")
            and (not projects or (len(projects) == 1 and projects[0]["id"] == "main"
                                  and Path(projects[0]["path"]) == root)))


def _local_registry(root, key):
    file = registry_path(dict(workspacePath=str(root), storageId=key))
    source = file if file.exists() else checked(root / ".build" / "BetterTools" / key / "workspace.json")
    if not source.is_file():
        return None
    state = json.loads(source.read_text("utf8"))
    if not isinstance(state, dict) or not isinstance(state.get("workspacePath"), str):
        raise ValueError(tr("Неверный реестр рабочей области: {source}", {'source': format(source)}))
    if Path(state["workspacePath"]) != root:
        return None
    if (not isinstance(state.get("projects"), list) or not isinstance(state.get("apps"), list)
            or not isinstance(state.get("defaults"), dict) or type(state.get("revision")) is not int
            or any(not isinstance(p, dict) or not isinstance(p.get("id"), str)
                   or not isinstance(p.get("path"), str) or not Path(p["path"]).is_absolute()
                   for p in state["projects"])):
        raise ValueError(tr("Повреждены настройки рабочей области: {source}", {'source': format(source)}))
    return file, state


def open_registry(index, root):
    """Resolve one local identity even when the starter switched profiles."""
    folder = local_dir(root)
    marker = checked(folder / "workspace-id.json")
    if marker.exists():
        entry = json.loads(marker.read_text("utf8"))
        if not isinstance(entry, dict) or not isinstance(entry.get("workspacePath"), str) or "storageId" not in entry:
            raise ValueError(tr("Повреждён идентификатор рабочей области: {marker}", {'marker': format(marker)}))
        if Path(entry["workspacePath"]) != root:
            raise ValueError(tr("Путь в настройках рабочей области не совпадает с открытой папкой: {marker}", {'marker': format(marker)}))
        current = _local_registry(root, entry["storageId"])
        if current:
            return current
        if not index.is_file() or json.loads(index.read_text("utf8")).get("storageId") != entry["storageId"]:
            raise ValueError(tr("Не найден реестр рабочей области: {registry_path}", {'registry_path': format(registry_path(entry))}))
        return load_registry(index)

    indexed = load_registry(index) if index.is_file() else None
    if indexed and (indexed[0] == index or not _initial_registry(root, indexed[1])):
        return indexed

    # Only migrate the private layout created by Better Tools. Never scan attached sources.
    candidates = {}
    for base in (folder, checked(root / ".build" / "BetterTools")):
        ignore = checked(base / ".gitignore")
        if not ignore.is_file() or ignore.read_bytes() not in (b"*\n", b"*\r\n"):
            continue
        for child in base.iterdir():
            if child.name in candidates or not re.fullmatch(r"[a-f0-9]{32}", child.name):
                continue
            candidate = _local_registry(root, child.name)
            if candidate:
                candidates[child.name] = candidate
    configured = [c for c in candidates.values() if not _initial_registry(root, c[1])]
    if len(configured) > 1:
        raise ValueError(tr("Найдено несколько настроенных рабочих областей. Откройте нужный исходный профиль: {root}", {'root': format(root)}))
    if configured:
        return configured[0]
    if indexed or not candidates:
        return indexed
    return min(candidates.values(), key=lambda c: (not c[0].exists(), c[0].parent.name))


def publish_registry(index, root, file, state):
    """The profile is a recovery copy. Never move or rewrite an adopted registry."""
    marker = checked(local_dir(root) / "workspace-id.json")
    identity = dict(workspacePath=str(root), storageId=file.parent.name)
    previous = json.loads(index.read_text("utf8")) if index.exists() else None
    if previous and previous.get("storageId") != identity["storageId"]:
        # Preserve any previous profile mapping, including a second configured registry.
        history = index.parent.parent / "legacy" / "workspaces"
        backup = history / (index.stem + "." + uuid4().hex + ".json")
        atomic_write(backup, index.read_bytes())
    if not marker.exists():
        write_json(marker, identity)
    entry = dict(state, **identity)
    if previous != entry:
        write_json(index, entry)


def initialize_registry(index, root, state):
    """Publish the new location only after all local files have been written."""
    home = index.parent.parent
    entry = dict(state, workspacePath=str(root), storageId=uuid4().hex)
    file = registry_path(entry)
    file.parent.mkdir()
    write_json(file, state)
    for directory, name in (("tabs", "tabs.json"), ("layouts", "layout.json")):
        old = home / directory / index.name
        if old.is_file():
            atomic_write(file.with_name(name), old.read_bytes())
    if index.exists():
        backup = home / "legacy" / "workspaces" / index.name
        if not backup.exists():
            atomic_write(backup, index.read_bytes())
    write_json(index, entry)
    return file


def save_registry(index, file, state, previous):
    write_json(file, state)
    try:
        write_json(index, dict(state, storageId=file.parent.name))
    except (OSError, ValueError):
        write_json(file, previous)
        raise
