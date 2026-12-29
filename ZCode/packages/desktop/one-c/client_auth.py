"""Protected 1C login by default, with a workspace opt-in for batch Designer."""

from language import tr
import ctypes
import os
import subprocess
import sys
from storage import designer_password_in_args, temporary_directory, process_env
import threading
from pathlib import Path

from ibcmd_auth import password_bytes
from platform_paths import program


def redact(base, output):
    if output and base and base.get("protectedPassword"):
        secret = password_bytes(base).decode()
        return output.replace(secret.replace('"', '""'), "[скрыто]").replace(secret, "[скрыто]")
    return output


def encryption_error(path):
    """Encrypt the file. Return what went wrong or None."""
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    if not advapi32.EncryptFileW(str(path)):
        return str(ctypes.WinError(ctypes.get_last_error()))
    # Some filesystems silently ignore FILE_ATTRIBUTE_ENCRYPTED.
    if not path.stat().st_file_attributes & 0x4000:
        return tr("файл остался незашифрованным")


def write_command(path, args, password):
    # Encrypt the empty file first.
    path.touch(exist_ok=False)
    if reason := encryption_error(path):
        raise ValueError(tr("Windows не зашифровала (EFS) временный файл с паролем для запуска 1С: {reason}\nПапка: {parent}\nФайл не нужен, если выбрать \"Вход Windows\" или, для файловой базы, \"Автономный сервер (ibcmd)\".", {
            'reason': format(reason),
            'parent': format(path.parent.parent)}))
    path.write_bytes(command_bytes(args, password))


def command_bytes(args, password):
    # The /@ parser uses doubled quotes, unlike Windows process arguments.
    secret = password.decode().replace('"', '""')
    command = subprocess.list2cmdline(args) + ' /WA- /P "' + secret + '"'
    if any(c in command for c in "\0\r\n"):
        raise ValueError(tr("Недопустимый перенос строки в параметрах запуска 1С"))
    return command.encode("utf-8-sig")


def _cleanup(process, cleanup):
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        # An interactive client can remain open after reading the command.
        pass
    finally:
        cleanup()


def _linux_client(args, password, options):
    # /@ reads an anonymous file via the child's inherited descriptor. Never
    # fall back to writing an unencrypted response file to the workspace.
    if not hasattr(os, "memfd_create") or not Path("/proc/self/fd").is_dir():
        raise ValueError(tr("Для входа в 1С с паролем необходимы memfd и /proc/self/fd."))
    handle = os.fdopen(os.memfd_create("bt-login"), "w+b")

    def erase():
        with handle:
            handle.truncate(0)

    try:
        fd = handle.fileno()
        os.fchmod(fd, 0o600)
        handle.write(command_bytes(args[1:], password))
        handle.seek(0)
        process = subprocess.Popen([args[0], "/@", f"/proc/self/fd/{fd}"], pass_fds=(fd,), **options)
        threading.Thread(target=_cleanup, args=(process, erase), daemon=True).start()
        return process
    except BaseException:
        erase()
        raise


def mac_client(args, password, options):
    data = command_bytes(args[1:], password)
    read_fd, write_fd = os.pipe()
    try:
        child = subprocess.Popen([args[0], "/@", f"/dev/fd/{read_fd}"], pass_fds=(read_fd,), **options)
    except BaseException:
        os.close(write_fd)
        raise
    finally:
        os.close(read_fd)

    def send():
        try:
            with os.fdopen(write_fd, "wb") as stream:
                stream.write(data)
        except BrokenPipeError:
            pass

    threading.Thread(target=send, daemon=True).start()
    return child


def spawn(args, base, *, batch=False, **options):
    env = process_env(options.pop("env", None))
    if env is not None:
        options["env"] = env
    if not base or not base.get("protectedPassword") or base.get("windowsAuth"):
        return subprocess.Popen(args, **options)
    if (os.path.normcase(Path(args[0]).name) not in (program("1cv8"), program("1cv8c"))
            or args[1] not in ("DESIGNER", "ENTERPRISE") or "/N" not in args):
        raise ValueError(tr("Недопустимая команда для входа в 1С"))
    if sys.platform == "darwin":
        return mac_client(args, password_bytes(base), options)
    if batch and args[1] == "DESIGNER" and designer_password_in_args():
        # EFS 恢复证书失效时也不能自动降级。仅工作区显式允许的批处理可使用 /P。
        process = subprocess.Popen([*args, "/WA-", "/P", password_bytes(base).decode()], **options)
        # communicate() uses process.args for TimeoutExpired and other diagnostics.
        process.args = args
        return process
    if sys.platform.startswith("linux"):
        return _linux_client(args, password_bytes(base), options)
    directory = temporary_directory(prefix="bt-login-")
    try:
        path = Path(directory.name) / "start.txt"
        write_command(path, args[1:], password_bytes(base))
        process = subprocess.Popen([args[0], "/@", path], **options)
        threading.Thread(target=_cleanup, args=(process, directory.cleanup), daemon=True).start()
        return process
    except BaseException:
        directory.cleanup()
        raise
