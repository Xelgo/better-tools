"""Workspace-local startup of the platform help extractor in BSL Analyzer."""

from contextlib import contextmanager, ExitStack, suppress
import errno
import os
from pathlib import Path
import re
import shutil
import stat

from language import tr
from storage import checked, exclusive_lock, temp_parent


def help_cache():
    # bslHost.ts gives the analyzer the same folder.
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


def extracted(cache, process):
    """Measure scratch and publication separately. A partial scan is not a change."""
    pid = getattr(process, "pid", None)
    if cache and pid:
        with suppress(OSError, ValueError):
            scratch = sum(size(path) for path, owner in extractions(cache) if owner == str(pid))
            auto = checked(cache / "auto")
            return scratch, size(auto) if directory(auto) else 0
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
    # 同一工作区的多个项目共享 auto/current，只串行化初始化，不阻塞后续索引和诊断。
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(exclusive_lock(cache / "initialize.lock", tr("Не удалось занять кеш справки платформы.")))
                break
            except ValueError as exc:
                if lock_unsupported(exc.__cause__):
                    # 无法持锁时仍可启动，但不能清理其他进程的目录。
                    yield
                    return
                if not isinstance(exc.__cause__, (BlockingIOError, PermissionError)):
                    raise
                waiting()
                if stopped.wait(0.5):
                    raise RuntimeError(tr.shared("Запуск BSL Analyzer отменён."))
        with suppress(OSError, ValueError):
            remove_abandoned(cache)
        try:
            yield
        finally:
            with suppress(OSError, ValueError):
                remove_abandoned(cache)
