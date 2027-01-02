"""Process lifetime of a single IDE workspace reader."""

from language import current, tr
import os
import signal
import subprocess
import sys
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar, copy_context
from pathlib import Path
from uuid import uuid4

import client_auth
from platform_paths import program
from storage import isolated_export_temp
import ibcmd_auth

_job_error = None
_guard = threading.Lock()
_active = set()
_closing = False
_current = ContextVar("platform_batch", default=None)


class OperationStopped(Exception):
    """The operator stopped this queue item, not the workspace reader."""


def current_activity():
    control = _current.get()
    return control.activity() if control and control.activity else None


class BatchControl:
    def __init__(self, activity=None):
        self.activity = weakref.ref(activity) if activity else None
        self.language = current.get()
        self.token = uuid4().hex
        self.stopped = threading.Event()
        self.process = None
        self.child = None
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

    def stop(self):
        with _guard:
            if self.committed:
                raise ValueError(tr("Операция уже завершена"))
            self._interrupt()

    def _interrupt(self):
        self.stopped.set()
        if self.process is not None:
            self.process.kill()
        if self.child is not None:
            self.child._interrupt()

    @contextmanager
    def companion(self):
        """A concurrent read may be interrupted without cancelling the whole import."""
        child = BatchControl()
        with _guard:
            self.check()
            self.child = child
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="import-read") as pool:
                def submit(action, *args):
                    return pool.submit(copy_context().run, child.run, action, *args)
                try:
                    yield child, submit
                except BaseException:
                    child.stop()
                    raise
        finally:
            with _guard:
                self.child = None


def bind_reader_lifetime():
    """Bind the reader before starting any worker threads or accepting commands."""
    global _job_error
    if os.name == "nt":
        try:
            _bind_windows_job()
        except OSError as exc:
            # Keep the editor available, but never start an unsupervised batch command.
            _job_error = exc


def _bind_windows_job(process=None):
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
    # Only the outer reader job permits interactive launches to break away.
    limits.basic.flags = 0x2000 | (0x0800 if process is None else 0)
    target = win.GetCurrentProcess() if process is None else int(process._handle)
    if not (
        win.SetInformationJobObject(job, 9, ct.byref(limits), ct.sizeof(limits))
        and win.AssignProcessToJobObject(job, target)
    ):
        error = ct.get_last_error()
        win.CloseHandle(job)
        raise ct.WinError(error)
    if process is None:
        return  # The OS owns the handle until reader exit. Never inherit it.
    try:
        resume = ct.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = [wt.HANDLE]
        if resume(target) != 0:
            raise OSError(tr("Не удалось привязать процессы 1С к сеансу IDE. {str}", {"str": "NtResumeProcess"}))
    except BaseException:
        win.CloseHandle(job)
        raise
    return lambda: win.CloseHandle(job)


class BatchTree:
    """One private Designer launch. Inherited output handles must never delay cancellation."""

    def __init__(self, args, base, folder, **options):
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.files = folder / "stdout", folder / "stderr"
        if os.name == "nt":
            options["creationflags"] |= 0x00000004  # CREATE_SUSPENDED until the nested job owns the process.
        else:
            options["start_new_session"] = True
        with self.files[0].open("wb") as out, self.files[1].open("wb") as err:
            self.child = client_auth.spawn(args, base, batch=True, stdout=out, stderr=err, **options)
        if os.name == "nt":
            try:
                self.close_job = _bind_windows_job(self.child)
            except BaseException:
                self.child.kill()
                self.wait()
                raise

    def kill(self):
        with self.lock:
            if self.closed.is_set():
                return
            self.closed.set()
            if os.name == "nt":
                self.close_job()  # KILL_ON_JOB_CLOSE, never the reader job.
            else:
                try:
                    os.killpg(self.child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    # macOS returns EPERM for a group containing only an exited leader.
                    if self.child.poll() is None:
                        raise

    def wait(self):
        try:
            self.child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass

    def exited(self):
        with self.lock:
            if self.closed.is_set():
                raise OperationStopped
            # Python has no os.waitid on macOS before 3.13. The group is killed right after this poll.
            if os.name == "nt" or not hasattr(os, "waitid"):
                return self.child.poll() is not None
            # Keep the group leader unreaped until killpg. Its PID cannot be reused by another launch.
            flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
            return os.waitid(os.P_PID, self.child.pid, flags) is not None

    def collect(self, timeout):
        deadline = time.monotonic() + timeout
        try:
            while not self.exited():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(self.child.args, timeout)
                if self.closed.wait(min(0.1, remaining)):
                    raise OperationStopped
        finally:
            self.kill()
            self.wait()
        if self.child.returncode is None:
            raise subprocess.TimeoutExpired(self.child.args, timeout)

        # Never read to EOF on a pipe. Even a detached descendant may still have the file open.
        def snapshot(path):
            with path.open("rb") as stream:
                return stream.read(os.fstat(stream.fileno()).st_size)
        return subprocess.CompletedProcess(self.child.args, self.child.returncode, *(snapshot(path) for path in self.files))


@isolated_export_temp
def run_batch(args, *, cwd=None, capture_output=False, timeout=None, password=None, ibcmd_user=None,
              client_base=None, env=None, db_password=None, on_started=None, tree_output=None):
    # 批处理必须继承工作区的 Job。只有用户打开的交互窗口可以脱离它。
    if _job_error is not None:
        raise OSError(tr("Не удалось привязать процессы 1С к сеансу IDE. {str}", {'str': (str(_job_error))}))
    output = subprocess.PIPE if capture_output else subprocess.DEVNULL
    ibcmd = capture_output and os.path.normcase(Path(args[0]).name) == program("ibcmd")
    if db_password is not None and (
        not capture_output or not (
            ibcmd and "--request-db-pwd" in args
            or os.path.normcase(Path(args[0]).name) == program("ibcmd-rs") and "-W" in args
        )
    ):
        raise ValueError(tr("Пароль СУБД можно передать только ibcmd или ibcmd-rs."))
    if (ibcmd_user or password is not None) and not ibcmd:
        raise ValueError(tr("Пароль разрешён только для ibcmd"))
    control = _current.get()
    stdin = subprocess.PIPE if ibcmd_user or password is not None or db_password is not None else subprocess.DEVNULL
    if tree_output is not None and (timeout is None or capture_output or stdin != subprocess.DEVNULL
                                    or on_started or client_base and client_base.get("protectedPassword")):
        raise ValueError(tr("Неверный запрос редактора"))
    input_stream = (ibcmd_auth.seekable_stdin(password, user=ibcmd_user, db_password=db_password)
                    if ibcmd and sys.platform.startswith("linux") and stdin == subprocess.PIPE else nullcontext(stdin))
    with input_stream as stdin, _guard:
        if control:
            control.check()
        if _closing:
            raise OSError(tr("Сеанс IDE закрывается"))
        options = dict(cwd=cwd, env=env, stdin=stdin, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if tree_output is not None:
            process = BatchTree(args, client_base, tree_output, **options)
        else:
            process = client_auth.spawn(args, client_base, batch=True, stdout=output, stderr=output, **options)
        _active.add(process)
        if control:
            control.process = process
    try:
        if tree_output is not None:
            return process.collect(timeout)
        with process:
            try:
                if on_started:
                    try:
                        on_started()
                    except BaseException:
                        process.kill()
                        raise
                if ibcmd:
                    stdout, stderr = ibcmd_auth.communicate(process, password, timeout, user=ibcmd_user,
                                                            db_password=db_password)
                elif db_password is not None:
                    stdout, stderr = process.communicate(input=db_password + b"\n", timeout=timeout)
                else:
                    stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
    finally:
        with _guard:
            _active.remove(process)
            if control:
                control.process = None
                control.check()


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
            raise OSError(tr("Сеанс IDE закрывается или не может контролировать процессы 1С"))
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


def signed_exit_code(code):
    # Windows exposes the 32-bit status as an unsigned DWORD.
    return code - (1 << 32) if 0x80000000 <= code <= 0xffffffff else code


def check_batch():
    control = _current.get()
    if control:
        control.check()
