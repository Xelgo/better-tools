"""Process lifetime of a single IDE workspace reader."""

import os
import subprocess
import tempfile
import threading
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

import client_auth
from platform_paths import program
import ibcmd_auth

_job_error = None
_guard = threading.Lock()
_active = set()
_closing = False
_current = ContextVar("platform_batch", default=None)


class OperationStopped(Exception):
    """The operator stopped this queue item, not the workspace reader."""


class BatchControl:
    def __init__(self):
        self.token = uuid4().hex
        self.stopped = threading.Event()
        self.process = None
        self.reading = False
        self.committed = False

    def run(self, action, *args, **kwargs):
        # 只有队列工作线程绑定当前操作，后台扫描和交互式客户端不继承。
        token = _current.set(self)
        try:
            return action(*args, **kwargs)
        finally:
            _current.reset(token)

    def check(self):
        if self.stopped.is_set():
            raise OperationStopped

    def commit(self):
        # 发布结果与接受取消互斥，避免已经保存的快照被标成取消。
        with _guard:
            self.check()
            self.committed = True

    def stop(self, force=False):
        """Return True when 1C is left to finish reading. Killing it may damage the local cache of the base."""
        with _guard:
            if self.committed:
                raise ValueError("Операция уже завершена")
            self.stopped.set()
            if self.process is None:
                return False
            if self.reading and not force:
                return True
            self.process.kill()
            return False


def bind_reader_lifetime():
    """Bind the reader before starting any worker threads or accepting commands."""
    global _job_error
    if os.name == "nt":
        try:
            _bind_windows_job()
        except OSError as exc:
            # Keep the editor available, but never start an unsupervised batch command.
            _job_error = exc


def _bind_windows_job():
    import ctypes as ct
    from ctypes import wintypes as wt

    class Limits(ct.Structure):
        _fields_ = [
            ("process_time", ct.c_int64),
            ("job_time", ct.c_int64),
            ("flags", wt.DWORD),
            ("min_ws", ct.c_size_t),
            ("max_ws", ct.c_size_t),
            ("active", wt.DWORD),
            ("affinity", ct.c_size_t),
            ("priority", wt.DWORD),
            ("scheduling", wt.DWORD),
        ]

    class ExtendedLimits(ct.Structure):
        _fields_ = [("basic", Limits), ("io", ct.c_uint64 * 6), ("memory", ct.c_size_t * 4)]

    win = ct.WinDLL("kernel32", use_last_error=True)
    win.CreateJobObjectW.restype = wt.HANDLE
    win.GetCurrentProcess.restype = wt.HANDLE
    win.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    win.SetInformationJobObject.argtypes = [wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD]
    win.CloseHandle.argtypes = [wt.HANDLE]
    job = win.CreateJobObjectW(None, None)
    if not job:
        raise ct.WinError(ct.get_last_error())
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000 | 0x0800  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK
    if not (
        win.SetInformationJobObject(job, 9, ct.byref(limits), ct.sizeof(limits))
        and win.AssignProcessToJobObject(job, win.GetCurrentProcess())
    ):
        error = ct.get_last_error()
        win.CloseHandle(job)
        raise ct.WinError(error)
    # On success the OS owns the handle until reader exit. Never inherit it.


def run_batch(args, *, cwd=None, capture_output=False, timeout=None, password=None, ibcmd_user=None, client_base=None,
              reader_output=None):
    # 批处理必须继承工作区的 Job。用户打开的交互窗口和只读的配置器（run_reader）可以脱离它。
    if _job_error is not None:
        raise OSError("Не удалось привязать процессы 1С к сеансу IDE. " + str(_job_error))
    output = reader_output or (subprocess.PIPE if capture_output else subprocess.DEVNULL)
    ibcmd = capture_output and os.path.normcase(Path(args[0]).name) == program("ibcmd")
    if (ibcmd_user or password is not None) and not ibcmd:
        raise ValueError("Пароль разрешён только для ibcmd")
    control = _current.get()
    with _guard:
        if control:
            control.check()
        if _closing:
            raise OSError("Сеанс IDE закрывается")
        process = client_auth.spawn(
            args, client_base,
            cwd=cwd,
            stdin=subprocess.PIPE if ibcmd_user or password is not None else subprocess.DEVNULL,
            stdout=output,
            stderr=output,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | (getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0) if reader_output else 0),
        )
        if not reader_output:
            _active.add(process)
        if control:
            control.process = process
            control.reading = reader_output is not None
    try:
        with process:
            try:
                if ibcmd:
                    stdout, stderr = ibcmd_auth.communicate(process, password, timeout, user=ibcmd_user)
                else:
                    stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
    finally:
        with _guard:
            _active.discard(process)
            if control:
                control.process = None
                control.check()


def run_reader(args, *, cwd, timeout=None, client_base=None):
    """Designer that only reads the base. After a stop or the end of the IDE it finishes by itself."""
    # Вывод идёт в файл: канал оборвался бы вместе с IDE, и запись в него завершила бы 1С.
    with tempfile.TemporaryFile(dir=cwd) as output:
        result = run_batch(args, cwd=cwd, timeout=timeout, client_base=client_base, reader_output=output)
        output.seek(0)
        return subprocess.CompletedProcess(args, result.returncode, output.read(), b"")


def stop_batches():
    # 仅靠 Job 在退出时回收进程太晚，ibcmd 可能仍占用临时目录中的日志。
    global _closing
    with _guard:
        if _closing:
            return
        _closing = True
        active = list(_active)
    for process in active:
        process.kill()
    for process in active:
        process.wait()


def start_service(args, **options):
    """Start a workspace-owned process that outlives a single batch."""
    with _guard:
        if _job_error is not None or _closing:
            raise OSError("Сеанс IDE закрывается или не может контролировать процессы 1С")
        process = client_auth.spawn(args, None, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **options)
        _active.add(process)
        return process


def stop_service(process):
    with _guard:
        if process.poll() is None:
            process.kill()
    process.wait()
    with _guard:
        _active.discard(process)


def check_batch():
    control = _current.get()
    if control:
        control.check()
