"""Cross-workspace startup of the platform help extractor in BSL Analyzer."""

from contextlib import contextmanager, ExitStack, suppress
import errno
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys

from language import tr
from storage import atomic_write, checked, exclusive_lock, file_version, profile, temp_parent


def help_cache():
    temp = temp_parent()
    return temp and checked(temp.with_name("platform-help"))


# The extractor names its scratch directory after its PID, counter and timestamp.
EXTRACTION = re.compile(r"\.hbk-extract-([1-9][0-9]*)-[0-9]+-[0-9]+")


def directory(path):
    # Path.is_dir() 在 Python 3.14 也会把权限错误当成目录不存在。
    try:
        return stat.S_ISDIR(path.stat(follow_symlinks=False).st_mode)
    except FileNotFoundError:
        return False


def extractions(cache):
    work = checked(cache / "work")
    if directory(work):
        for path in work.iterdir():
            match = EXTRACTION.fullmatch(path.name)
            if match and directory(path) and path.resolve() == path:
                yield path, match[1]


def remove_abandoned(cache):
    # 分析器取得独占锁后才写入标记。未标记的目录可能仍在启动，不能按时间删除。
    for path, _ in extractions(cache):
        with suppress(OSError, ValueError):
            lock = checked(path / ".lock")
            info = lock.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                continue
            if info.st_size != len(b"locked") or lock.read_bytes() != b"locked":
                continue
            with exclusive_lock(lock, ""):
                if not os.path.samestat(info, checked(lock).stat()):
                    continue
                if any(entry.name not in (".lock", "shcntx", "shlang") for entry in path.iterdir()):
                    continue
            # Windows cannot remove an open lock. The extractor never reuses a scratch name.
            shutil.rmtree(checked(path))


def size(folder):
    total = 1  # Count the directory itself, even before the first file appears.
    with os.scandir(folder) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                total += info.st_size + 1
            elif stat.S_ISDIR(info.st_mode):
                total += size(checked(Path(entry.path)))
    return total


def extracted(cache, process, *, publication=True):
    """Measure scratch and publication separately. A partial scan is not a change."""
    pid = getattr(process, "pid", None)
    if cache and pid:
        with suppress(OSError, ValueError):
            scratch = sum(size(path) for path, owner in extractions(cache) if owner == str(pid))
            auto = checked(cache / "auto")
            return scratch, size(auto) if publication and directory(auto) else 0
    return None


def lock_unsupported(error):
    # msvcrt.locking reports only errno. A volume without locks (Windows errors 1 and 50) gives EINVAL there.
    return isinstance(error, OSError) and error.errno in (
        errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOLCK, errno.ENOSYS, errno.EINVAL)


@contextmanager
def initializing(cache, stopped, waiting):
    if cache is None:
        yield
        return
    # Hold the lock only through initialize. Indexing can run concurrently.
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(exclusive_lock(cache / "initialize.lock", tr("Не удалось занять кеш справки платформы.")))
                break
            except ValueError as exc:
                if lock_unsupported(exc.__cause__):
                    # 无法持锁时仍可启动，但不能清理其他进程的目录。
                    yield False
                    return
                if not isinstance(exc.__cause__, (BlockingIOError, PermissionError)):
                    raise
                waiting()
                if stopped.wait(0.5):
                    raise RuntimeError(tr.shared("Запуск BSL Analyzer отменён."))
        with suppress(OSError, ValueError):
            remove_abandoned(cache)
        try:
            yield True
        finally:
            with suppress(OSError, ValueError):
                remove_abandoned(cache)


def archives():
    """Match 0.4.10 installed::locate(None). The project minimum and UI locale play no part."""
    if explicit := os.getenv("BSL_PLATFORM_PATH"):
        # The two hosts have different working directories for a relative path.
        if not Path(explicit).is_absolute():
            return
        candidates = [Path(explicit)]
    else:
        roots = {"linux": Path("/opt/1cv8/x86_64"), "darwin": Path("/opt/1cv8"),
                 "win32": Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "1cv8"}
        root = roots.get(sys.platform)
        if not root or not root.is_dir():
            return

        def order(path):
            if re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", path.name):
                return (0, tuple(-int(part) for part in path.name.split(".")) + (1,), path.name)
            return (1, (), path.name)

        candidates = sorted((p for p in root.iterdir() if p.name not in ("common", "conf")), key=order)
    for directory in candidates:
        for folder in (directory, directory / "bin"):
            pair = (folder / "shcntx_ru.hbk", folder / "shlang_ru.hbk")
            if all(file.is_file() for file in pair):
                return pair


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def shared_cache(version):
    home = profile()
    if not home.is_dir() or not (pair := archives()) or not shutil.disk_usage(home).free:
        return None
    folder = pair[0].parent
    platform = folder.parent.name if folder.name.lower() == "bin" else folder.name
    identity = [platform, version]
    identity.extend((str(file.resolve()), digest(file)) for file in pair)
    key = sha256(json.dumps(identity).encode()).hexdigest()[:32]
    base = checked(home / "tools/bsl-analyzer/platform-help")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    slot = checked(base / key)
    slot.mkdir(mode=0o700, exist_ok=True)
    return slot


PACKAGE_FILES = ("manifest.json", "source.json", "platform_data.json")


def package(cache):
    slot = checked(cache / "auto")
    name = checked(slot / "current").read_text("ascii").strip()
    if not re.fullmatch("[0-9a-f]{64}", name):
        raise ValueError
    return checked(slot / name)


def fingerprint(folder):
    # The analyzer checks the corpus digest, but re-publishing over broken source.json
    # alone would leave the old file in place and trigger extraction at every start.
    hashes = [digest(checked(folder / name)) for name in PACKAGE_FILES]
    return sha256((folder.name + "".join(hashes)).encode()).hexdigest()


def ready(cache):
    try:
        slot = cache / "auto"
        with checked(slot / "lock").open("a+b"):
            return checked(cache / "ready").read_text("ascii") == fingerprint(package(cache))
    except (OSError, ValueError):
        return False


def package_state(cache):
    current = file_version(checked(cache / "auto/current"))
    if current is None:
        return None
    folder = package(cache)
    return current, folder.name, tuple(file_version(checked(folder / name)) for name in PACKAGE_FILES)


def publish(local, cache):
    source = package(local)
    stamp = fingerprint(source)
    target = checked(cache / "auto" / source.name)
    target.mkdir(parents=True, exist_ok=True)
    # The queue excludes readers. An interrupted copy has no valid completion stamp.
    checked(cache / "ready").unlink(missing_ok=True)
    for name in PACKAGE_FILES:
        atomic_write(target / name, checked(source / name).read_bytes(), in_target=True)
    atomic_write(target.parent / "current", source.name.encode("ascii"), in_target=True)
    atomic_write(cache / "ready", stamp.encode("ascii"), in_target=True)


@contextmanager
def startup_cache(local, version, stopped, waiting):
    """0.4.10 puts work and auto under one root. Only completed auto packages leave the workspace."""
    with ExitStack() as stack:
        shared = None
        if local and version:
            with suppress(OSError, ValueError, RuntimeError):
                shared = shared_cache(version)
        if shared:
            try:
                if not stack.enter_context(initializing(shared, stopped, waiting)):
                    shared = None
            except (OSError, ValueError):
                shared = None
        if shared and ready(shared):
            # 上次取消时子进程可能还持有锁。复用公共包时也尝试清理，但不等待本地启动。
            with suppress(OSError, ValueError):
                with exclusive_lock(local / "initialize.lock", ""):
                    remove_abandoned(local)
            yield shared, True
            return
        locked = stack.enter_context(initializing(local, stopped, waiting))
        if not locked:
            stack.close()
            yield local, False
            return
        # 沿用分析器自己的本地缓存。即使磁盘已满无法发布，下次也无需重新解压。
        if shared:
            try:
                before = package_state(local)
            except (OSError, ValueError):
                shared = None
        yield local, True
        if shared and not stopped.is_set():
            with suppress(OSError, ValueError):
                if package_state(local) != before:
                    publish(local, shared)
