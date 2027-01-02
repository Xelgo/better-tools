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


def acquire(stack, cache, stopped, waiting):
    while True:
        try:
            stack.enter_context(exclusive_lock(cache / "initialize.lock", tr("Не удалось занять кеш справки платформы.")))
            return True
        except ValueError as exc:
            if lock_unsupported(exc.__cause__):
                return False
            if not isinstance(exc.__cause__, (BlockingIOError, PermissionError)):
                raise
            waiting()
            if stopped.wait(0.5):
                raise RuntimeError(tr.shared("Запуск BSL Analyzer отменён."))


def cleanup(cache):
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


def archive_hashes(record, paths):
    key = sha256(json.dumps([(str(p), file_version(p)) for p in paths]).encode()).hexdigest()
    with suppress(OSError, ValueError):
        if saved := re.fullmatch(key + r":([0-9a-f]{64}):([0-9a-f]{64})", record.read_text("ascii")):
            return saved.groups()
    hashes = tuple(map(digest, paths))
    with suppress(OSError, ValueError):
        atomic_write(record, ":".join((key, *hashes)).encode("ascii"), in_target=True)
    return hashes


def shared_cache(version, pair=None):
    home = profile()
    pair = pair or archives()
    if not home.is_dir() or not pair or not shutil.disk_usage(home).free:
        return None, None
    folder = pair[0].parent
    platform = folder.parent.name if folder.name.lower() == "bin" else folder.name
    base = checked(home / "tools/bsl-analyzer/platform-help")
    paths = [file.resolve() for file in pair]
    hashes = archive_hashes(checked(base / "archives"), paths)
    identity = [platform, version, *zip(map(str, paths), hashes)]
    key = sha256(json.dumps(identity).encode()).hexdigest()[:32]
    return checked(base / key), hashes


PACKAGE_FILES = ("manifest.json", "source.json", "platform_data.json")


def package(cache):
    slot = checked(cache / "auto")
    name = checked(slot / "current").read_text("ascii").strip()
    if not re.fullmatch("[0-9a-f]{64}", name):
        raise ValueError
    return checked(slot / name)


def matches(source, hashes):
    data = json.loads(source)
    return isinstance(data, dict) and (data.get("shcntx_sha256"), data.get("shlang_sha256")) == hashes


def fingerprint(folder):
    # 分析器会在 auto/lock 下校验正文。这里只校验元数据和正文大小。
    manifest, source, corpus = (checked(folder / name) for name in PACKAGE_FILES)
    return f"{folder.name}:{digest(manifest)}:{digest(source)}:{corpus.stat().st_size}"


def ready(cache):
    try:
        stamp = checked(cache / "ready").read_text("ascii")
        with checked(cache / "auto/lock").open("a+b"):
            return stamp == fingerprint(package(cache))
    except (OSError, ValueError):
        return False


def publish(local, cache, hashes):
    folder = package(local)
    files = {name: checked(folder / name).read_bytes() for name in PACKAGE_FILES}
    manifest = json.loads(files["manifest.json"])
    if (not matches(files["source.json"], hashes) or not isinstance(manifest, dict)
            or manifest.get("sha256") != sha256(files["platform_data.json"]).hexdigest()):
        return
    target = checked(cache / "auto" / folder.name)
    with exclusive_lock(target.parent / "lock", ""):
        checked(cache / "ready").unlink(missing_ok=True)
        for name, data in files.items():
            atomic_write(target / name, data, in_target=True)
        atomic_write(target.parent / "current", folder.name.encode("ascii"), in_target=True)
        atomic_write(cache / "ready", fingerprint(target).encode("ascii"), in_target=True)


@contextmanager
def startup_cache(local, version, stopped, waiting):
    """0.4.10 puts work and auto under one root. Only completed auto packages leave the workspace."""
    shared = None
    if local and version:
        with suppress(OSError, ValueError, RuntimeError):
            shared, hashes = shared_cache(version)
    if shared and ready(shared):
        with suppress(OSError, ValueError), exclusive_lock(local / "initialize.lock", ""):
            remove_abandoned(local)
        # The analyzer unpacks here again if the shared corpus is damaged. Live folders keep their own lock.
        cleanup(shared)
        yield shared, True
        return
    with ExitStack() as stack:
        if not local or not acquire(stack, local, stopped, waiting):
            yield local, False
            return
        cleanup(local)
        stack.callback(cleanup, local)
        # 本地已有匹配的包时无需等待其他工作区。初始化后再尝试发布。
        warm = False
        with suppress(OSError, ValueError, RecursionError):
            warm = shared and matches(checked(package(local) / "source.json").read_bytes(), hashes)
        if shared and not warm:
            locked = False
            with suppress(OSError, ValueError):
                locked = acquire(stack, shared, stopped, waiting)
            if not locked:
                shared = None
            elif ready(shared):
                stack.close()
                yield shared, True
                return
        yield local, True
        if shared and not stopped.is_set() and not (warm and ready(shared)):
            with suppress(OSError, ValueError, RecursionError):
                if warm:
                    stack.enter_context(exclusive_lock(shared / "initialize.lock", ""))
                if not ready(shared):
                    publish(local, shared, hashes)
