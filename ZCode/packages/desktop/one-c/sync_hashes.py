"""Disposable per-directory SHA-256 cache. Only Update owns the confirmed 1C snapshot."""

from language import localized, tr
import json
import os
import re
import stat
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
from pathlib import Path

from sources import inventory
from reader_core import core
from storage import atomic_write, checked, root_key
from workspace_mcp import DEFAULT_HASH_THREADS


class SystemStamp:
    """A platform reader with a matching native implementation of the same stamp."""

    def __init__(self, read):
        self.read = read

    def __call__(self, path):
        return self.read(path)


@SystemStamp
def posix_stamp(path):
    info = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(tr("Недопустимый файл проекта · {path}", {'path': path}))
    if info.st_nlink == 1 and info.st_ino and info.st_ctime_ns:
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def windows_stamp_reader(root):
    # Windows 的 st_ctime 是创建时间。必须单独读取 ChangeTime，避免漏掉恢复写入时间的修改。
    import ctypes
    import struct
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    query = getattr(kernel, "GetFileInformationByName", None)
    filesystem = ctypes.create_unicode_buffer(32)
    if (len(root.drive) != 2 or kernel.GetDriveTypeW(root.anchor) != 3
            or not kernel.GetVolumeInformationW(root.anchor, None, 0, None, None, None, filesystem, len(filesystem))
            or filesystem.value != "NTFS"):
        return None
    if not query:
        return windows_handle_stamp_reader(kernel)
    query.argtypes = (w.LPCWSTR, w.DWORD, w.LPVOID, w.DWORD)
    query.restype = w.BOOL
    # FILE_STAT_BASIC_INFORMATION: omit access time, allocation size and device flags.
    layout = struct.Struct("<QQ8xQQ8xQI4xI12xQ16x")
    probe = ctypes.create_string_buffer(layout.size)
    if not query(str(root), 3, probe, layout.size):
        return windows_handle_stamp_reader(kernel)

    def stamp(path):
        data = ctypes.create_string_buffer(layout.size)
        if not query(path, 3, data, layout.size):  # FileStatBasicByNameInfo
            return None
        uid, created, written, changed, size, attrs, links, volume = layout.unpack(data)
        if attrs & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY):
            raise ValueError(tr("Недопустимый файл проекта · {path}", {'path': path}))
        if links == 1 and uid and changed:
            return [volume, uid, size, written, changed, created]

    return SystemStamp(stamp)


def windows_handle_stamp_reader(kernel):
    import ctypes
    import struct
    from ctypes import wintypes as w

    # 不支持按名称查询时，仍从 NTFS 文件句柄读取 ChangeTime，不使用创建时间替代。
    open_file = kernel.CreateFileW
    open_file.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    open_file.restype = w.HANDLE
    file_info = kernel.GetFileInformationByHandle
    file_info.argtypes = (w.HANDLE, w.LPVOID)
    file_info.restype = w.BOOL
    basic_info = kernel.GetFileInformationByHandleEx
    basic_info.argtypes = (w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD)
    basic_info.restype = w.BOOL
    close = kernel.CloseHandle
    close.argtypes = (w.HANDLE,)
    close.restype = w.BOOL
    identity = struct.Struct("<28xIIIIII")  # BY_HANDLE_FILE_INFORMATION: volume, size, links, ID
    times = struct.Struct("<Q8xQQI4x")      # FILE_BASIC_INFO: creation, write, change, attributes
    invalid_handle = ctypes.c_void_p(-1).value

    def stamp(path):
        # FILE_READ_ATTRIBUTES, share read/write/delete, OPEN_EXISTING, no reparse traversal.
        handle = open_file("\\\\?\\" + os.path.normpath(path), 0x80, 7, None, 3, 0x02200000, None)
        if handle == invalid_handle:
            return None
        try:
            file_data = ctypes.create_string_buffer(identity.size)
            basic_data = ctypes.create_string_buffer(times.size)
            if not file_info(handle, file_data) or not basic_info(handle, 0, basic_data, times.size):
                return None
            volume, size_high, size_low, links, id_high, id_low = identity.unpack(file_data)
            created, written, changed, attrs = times.unpack(basic_data)
            if attrs & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY):
                raise ValueError(tr("Недопустимый файл проекта · {path}", {'path': path}))
            uid = id_high << 32 | id_low
            if links == 1 and uid and changed:
                # 不混用两个 API 返回的卷序列号格式。
                return [volume, uid, size_high << 32 | size_low, written, changed, created, 0]
        finally:
            close(handle)

    return stamp


def read_cache(path, native):
    try:
        raw = checked(path).read_bytes()
        if native:
            return core.Cache(raw)
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def cached_digest(entry, stamp):
    if (stamp is not None and isinstance(entry, list) and len(entry) == 2
            and entry[0] == stamp and isinstance(entry[1], str) and re.fullmatch("[0-9a-f]{64}", entry[1])):
        return entry[1]


def file_digest(path, stop=None):
    if core:
        return core.file_digest(checked(Path(path)), stop)
    with checked(Path(path)).open("rb") as stream:
        digest = sha256()
        while chunk := stream.read(256 * 1024):
            if stop and stop.is_set():
                raise InterruptedError
            digest.update(chunk)
        return digest.hexdigest()


def stamp_reader(root):
    return windows_stamp_reader(root) if os.name == "nt" else posix_stamp


def verified_digest(path, stamp, entry=None, stop=None):
    before = stamp(path) if stamp else None
    value = cached_digest(entry, before)
    if value is not None:
        return value, before, True
    return _read_verified(path, stamp, before, stop)


def _read_verified(path, stamp, before, stop):
    value = file_digest(path, stop)
    if before is not None and stamp(path) != before:
        raise ValueError(tr("Во время расчёта SHA-256 файл изменился. Повторите обновление · {path}", {'path': path}))
    return value, before, False


def save_cache(path, cache):
    try:
        atomic_write(path, json.dumps(cache, ensure_ascii=False, separators=(",", ":")).encode())
    except (OSError, ValueError):
        # The derived cache is optional even in a read-only workspace.
        pass


def imported_hashes(project, folder, activity, entries):
    """A directory rename preserves its files' identities and stamps."""
    root = checked(Path(project["path"]))
    hashes = {}
    cache = {}
    native = isinstance(stamp_reader(root), SystemStamp)
    for i, (rel, entry) in enumerate(entries.items()):
        if i % 1024 == 0:
            activity.control.check()
        hashes[rel] = entry[1]
        if native and entry[0] is not None:
            cache[rel] = entry
    if cache:
        save_cache(folder / "file-cache" / (root_key(root) + ".json"), cache)
    activity.control.check()
    return hashes


def project_hashes(project, folder, activity, *, threads=DEFAULT_HASH_THREADS, refresh=False, background=None):
    root = checked(Path(project["path"]))
    if activity:
        activity.step(tr("Контрольные суммы файлов · {value} · SHA-256 · Потоков: {threads}", {'value': format(project['label']), 'threads': format(threads)}))
    stamp = stamp_reader(root)
    cache_path = folder / "file-cache" / (root_key(root) + ".json")
    # 只有系统读取器与 Rust 的批量查询等价。自定义读取器可能禁用不可靠的文件戳。
    native = core is not None and isinstance(stamp, SystemStamp)
    previous = read_cache(cache_path, native) if stamp and not refresh else {}
    if native and not previous:
        previous = core.Cache(b"{}")
    hashes, cache = {}, {}
    directory = str(root)

    stop = activity.control.stopped if activity else background.stopped if background else None

    @localized
    def calculate(batch):
        result = []
        probes = previous.probe(directory, batch) if native else None
        for i, rel in enumerate(batch):
            path = os.path.join(directory, rel)
            if stop and stop.is_set():
                raise InterruptedError
            if probes is None:
                result.append((rel, *verified_digest(path, stamp, previous.get(rel), stop)))
            else:
                before, value = probes[i]
                if value is None:
                    result.append((rel, *_read_verified(path, stamp, before, stop)))
                else:
                    result.append((rel, value, before, True))
        return result

    reused = 0
    with ThreadPoolExecutor(max_workers=threads, thread_name_prefix="sync-sha256") as pool:
        # Include the supplier files even when comparison excludes them.
        modules = getattr(background, "modules", None)
        names = list(inventory(root, full_copy=True, pool=pool, stop=stop, modules=modules))
        total = len(names)
        width = min(32, max(1, total // threads))
        # A large supplier archive must not hold up progress from other batches.
        pending = [pool.submit(calculate, names[i:i + width]) for i in range(0, total, width)]
        for batch in as_completed(pending):
            for rel, value, info, hit in batch.result():
                hashes[rel] = value
                if info is not None:
                    cache[rel] = [info, value]
                reused += hit
            if activity:
                activity.files(len(hashes), total, reused=reused)
    if activity:
        activity.control.check()
    if background:
        if background.stopped.is_set():
            raise InterruptedError
        background.reusable = stamp is not None and len(cache) == total
    if stamp and (len(cache) != len(previous) or reused != len(cache)):
        save_cache(cache_path, cache)
    return hashes
