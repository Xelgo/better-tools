"""Pass credentials to 1C clients without placing a password in process arguments."""

import ctypes
import subprocess
from storage import temporary_directory, process_env
import threading
from pathlib import Path

from ibcmd_auth import password_bytes


def redact(base, output):
    if output and base and base.get("protectedPassword"):
        secret = password_bytes(base).decode()
        return output.replace(secret.replace('"', '""'), "[скрыто]").replace(secret, "[скрыто]")
    return output


def write_command(path, args, password):
    # Encrypt the empty file first. Some filesystems silently ignore FILE_ATTRIBUTE_ENCRYPTED.
    path.touch(exist_ok=False)
    if not ctypes.windll.advapi32.EncryptFileW(str(path)) or not path.stat().st_file_attributes & 0x4000:
        raise ValueError("Не удалось защитить параметры запуска 1С. Проверьте поддержку EFS в папке TEMP.")
    # The /@ parser uses doubled quotes, unlike Windows process arguments.
    secret = password.decode().replace('"', '""')
    command = subprocess.list2cmdline(args) + ' /WA- /P "' + secret + '"'
    if any(c in command for c in "\0\r\n"):
        raise ValueError("Недопустимый перенос строки в параметрах запуска 1С")
    path.write_bytes(command.encode("utf-8-sig"))


def _cleanup(process, directory):
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        # An interactive client can remain open after reading the command.
        pass
    finally:
        directory.cleanup()


def spawn(args, base, **options):
    env = process_env(options.get("env"))
    if env is not None:
        options["env"] = env
    if not base or not base.get("protectedPassword") or base.get("windowsAuth"):
        return subprocess.Popen(args, **options)
    if (Path(args[0]).name.lower() not in ("1cv8.exe", "1cv8c.exe")
            or args[1] not in ("DESIGNER", "ENTERPRISE") or "/N" not in args):
        raise ValueError("Недопустимая команда для входа в 1С")
    directory = temporary_directory(prefix="bt-login-")
    try:
        path = Path(directory.name) / "start.txt"
        write_command(path, args[1:], password_bytes(base))
        process = subprocess.Popen([args[0], "/@", path], **options)
        threading.Thread(target=_cleanup, args=(process, directory), daemon=True).start()
        return process
    except BaseException:
        directory.cleanup()
        raise
