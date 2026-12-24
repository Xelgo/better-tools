"""Private Windows directory watcher. The reader owns the process through stdin."""

import ctypes as ct
import json
import math
import os
from queue import Empty, Queue
import stat
import struct
import sys
import threading
import time
from ctypes import wintypes as wt
from pathlib import Path


class Overlapped(ct.Structure):
    _fields_ = [("internal", ct.c_size_t), ("count", ct.c_size_t),
                ("offset", wt.DWORD), ("offset_high", wt.DWORD), ("event", wt.HANDLE)]


kernel = ct.WinDLL("kernel32", use_last_error=True)
kernel.CreateFileW.argtypes = (wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE)
kernel.CreateFileW.restype = wt.HANDLE
kernel.ReadDirectoryChangesW.argtypes = (wt.HANDLE, wt.LPVOID, wt.DWORD, wt.BOOL, wt.DWORD,
                                        wt.LPDWORD, ct.POINTER(Overlapped), wt.LPVOID)
kernel.GetOverlappedResultEx.argtypes = (wt.HANDLE, ct.POINTER(Overlapped), wt.LPDWORD, wt.DWORD, wt.BOOL)
kernel.CloseHandle.argtypes = (wt.HANDLE,)

# fs.watch 在 NTFS 上也报告读取引起的访问时间变化。订阅时排除 LAST_ACCESS，
# 否则仅打开大量模块就可能挤满通知缓冲区，导致反复全量扫描。
# FILE_NAME | DIR_NAME | ATTRIBUTES | SIZE | LAST_WRITE | CREATION | SECURITY
NOTIFY = 0x01 | 0x02 | 0x04 | 0x08 | 0x10 | 0x40 | 0x100
WAIT_TIMEOUT = 258
output = threading.Lock()
requests = {}


def send(key, **message):
    with output:
        print(json.dumps(dict(id=key, **message)), flush=True)


def changes(data):
    pos = 0
    while pos < len(data):
        offset, action, size = struct.unpack_from("<III", data, pos)
        start = pos + 12
        if not size or start + size > len(data):
            raise ValueError("Incomplete directory notification")
        yield action, data[start:start + size].decode("utf-16-le").replace("\\", "/")
        if not offset:
            return
        pos += offset


def plain_directory(path):
    try:
        attributes = os.stat(path, follow_symlinks=False).st_file_attributes
    except OSError:
        return False
    return bool(attributes & stat.FILE_ATTRIBUTE_DIRECTORY and not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def identity(path):
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino


def observe(key, root, external):
    directory = root.parent if external else root
    queue = requests[key]
    watched = identity(directory)
    # FILE_LIST_DIRECTORY, share read/write/delete, OPEN_EXISTING, BACKUP_SEMANTICS | OVERLAPPED
    handle = kernel.CreateFileW(str(directory), 1, 7, None, 3, 0x42000000, None)
    if handle == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    pending = set()
    deadline = None
    overflow = False

    def flush():
        nonlocal deadline, overflow
        # The handle follows a renamed folder. The Rust program opens the new one, here the reader starts polling.
        if identity(directory) not in (None, watched):
            raise OSError("The project folder was replaced")
        if overflow:
            send(key, paths=None)
        elif pending:
            send(key, paths=sorted(pending))
        pending.clear()
        deadline = None
        overflow = False

    buffer = ct.create_string_buffer(65536)
    count = wt.DWORD()
    ready = False
    check = time.monotonic() + 1  # A replaced folder sends no notification.
    try:
        while True:
            request = Overlapped()
            if not kernel.ReadDirectoryChangesW(handle, buffer, len(buffer), True, NOTIFY, None, ct.byref(request), None):
                raise ct.WinError(ct.get_last_error())
            if not ready:
                send(key, ready=True)
                ready = True
            while True:
                now = time.monotonic()
                if check <= now or deadline is not None and deadline <= now:
                    flush()
                    check = now + 1
                # Acknowledge a snapshot only after draining pending directory notifications.
                wait = 50 if deadline is None else min(50, max(1, math.ceil((deadline - time.monotonic()) * 1000)))
                if kernel.GetOverlappedResultEx(handle, ct.byref(request), ct.byref(count), wait, False):
                    break
                error = ct.get_last_error()
                if error != WAIT_TIMEOUT:
                    raise ct.WinError(error)
                completed = False
                while True:
                    try:
                        token = queue.get_nowait()
                    except Empty:
                        break
                    if kernel.GetOverlappedResultEx(handle, ct.byref(request), ct.byref(count), 1, False):
                        queue.put(token)
                        completed = True
                        break
                    if ct.get_last_error() != WAIT_TIMEOUT:
                        raise ct.WinError(ct.get_last_error())
                    flush()
                    send(key, barrier=token)
                if completed:
                    break
            if not count.value:
                overflow = True
            for action, rel in changes(buffer[:count.value]):
                if any(part.startswith(".") for part in rel.split("/")):
                    continue
                if external and rel != root.name and not rel.startswith(root.stem + "/"):
                    continue
                if overflow or rel in pending:
                    continue
                # 枚举新目录也可能触发目录本身的 LAST_WRITE。子项变动有独立通知，
                # 只忽略普通目录的 MODIFIED，保留创建、删除、移动和重解析点。
                if action == 3 and plain_directory(directory / rel):
                    continue
                pending.add(rel)
                overflow = len(pending) > 1024
            if deadline is None and (pending or overflow):
                deadline = time.monotonic() + 0.120
    finally:
        kernel.CloseHandle(handle)


def watch(project):
    try:
        observe(project["id"], Path(project["path"]), project["kind"] == "external")
    except (OSError, ValueError, struct.error):
        send(project["id"], failed=True)


if __name__ == "__main__":
    for project in json.loads(sys.stdin.readline()):
        requests[project["id"]] = Queue()
        threading.Thread(target=watch, args=(project,), daemon=True).start()
    for line in sys.stdin:
        request = json.loads(line)
        requests[request["id"]].put(request["barrier"])
    os._exit(0)
