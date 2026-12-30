"""User-bound 1C credentials and non-interactive ibcmd authentication."""

from language import tr
import base64
import ctypes as ct
import errno
import os
import re
import sys
from contextlib import contextmanager, nullcontext
from concurrent.futures import ThreadPoolExecutor
from threading import Lock


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def _scope(base):
    if "dbms" in base:
        return "\0".join(("BetterTools/dbms", base["dbms"], base["server"], base["name"], base["user"])).encode()
    if base["kind"] == "server":
        scope = "\0".join(("BetterTools/server", base["server"], base["ref"], base["user"])).encode()
    else:
        # Preserve the entropy used by existing ibcmd bindings.
        scope = ("BetterTools/ibcmd\0" + os.path.normcase(base["folder"]) + "\0" + base["user"]).encode()
    return scope


def saving_passwords(state, previous=None):
    if sys.platform == "darwin":
        import mac_credentials
        return mac_credentials.saving(state, previous, _scope)
    return nullcontext()


def crypt(scope, data, protect):
    if sys.platform.startswith("linux"):
        import linux_credentials
        return linux_credentials.crypt(scope, data, protect)
    if os.name != "nt":
        raise ValueError(tr("Защита паролей 1С недоступна на этой платформе"))
    source = Blob(len(data), ct.cast(ct.c_char_p(data), ct.c_void_p))
    entropy = Blob(len(scope), ct.cast(ct.c_char_p(scope), ct.c_void_p))
    result = Blob()
    api = ct.windll.crypt32
    call = api.CryptProtectData if protect else api.CryptUnprotectData
    if not call(ct.byref(source), None, ct.byref(entropy), None, None, 1, ct.byref(result)):
        if protect:
            raise ValueError(tr("Windows не удалось защитить пароль 1С"))
        raise ValueError(tr("Не удалось прочитать сохранённый пароль 1С. Введите его заново."))
    try:
        return ct.string_at(result.data, result.size)
    finally:
        ct.memset(result.data, 0, result.size)
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.data))


def set_password(base, password):
    if not base.get("user"):
        raise ValueError(tr("Укажите имя пользователя 1С для входа с паролем"))
    if not isinstance(password, str) or any(c in password for c in "\0\r\n") or len(password) > 1024:
        raise ValueError(tr("Недопустимый пароль 1С"))
    if sys.platform == "darwin":
        import mac_credentials
        base["protectedPassword"] = mac_credentials.Pending(_scope(base), password.encode())
    else:
        base["protectedPassword"] = base64.b64encode(crypt(_scope(base), password.encode(), True)).decode("ascii")


def password_bytes(base):
    if not base.get("protectedPassword"):
        return None
    if sys.platform == "darwin":
        import mac_credentials
        pending = base["protectedPassword"]
        if isinstance(pending, mac_credentials.Pending) and pending.scope == _scope(base):
            return pending.password
    try:
        data = base64.b64decode(base["protectedPassword"], validate=True)
    except (ValueError, TypeError):
        raise ValueError(tr("Повреждён сохранённый пароль 1С. Введите его заново.")) from None
    if sys.platform == "darwin":
        return mac_credentials.read(_scope(base), data)
    return crypt(_scope(base), data, False)


PROMPT = re.compile(
    r"(?i)(?:^|(?<=[\r\n\]:]))\s*(?:введите\s+|enter\s+)?"
    r"(?:(?P<user>имя пользователя|пользователь|логин|user(?:\s*name)?|login)"
    r"|(?:пароль|password)(?: (?:для|for) [^\r\n]{1,512}?)?)\s*:"
)
DENIED = re.compile(
    r"идентификация пользователя не выполнена|пользователь ИБ не идентифицирован"
    r"|неправильное имя или пароль|неверно указан пользователь"
    r"|ошибка аутентификации|user authentication failed|user identification failed|authentication failed|invalid (?:user ?name|password)",
    re.I,
)


class WindowsLoginError(ValueError):
    pass


def check_windows_login(args, output):
    if "/WA+" in args and DENIED.search(output):
        raise WindowsLoginError(
            tr("Вход Windows не выполнен. Проверьте привязку текущей учётной записи Windows "
            "или домена к пользователю информационной базы.")
        )


class LoginError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(
            tr("ibcmd · Не удалось войти в базу. Проверьте логин и пароль 1С в свойствах приложения. "
            "Для доменной авторизации снимите флажок автономного сервера и выберите \"Вход Windows\".")
        )


def decode(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("oem" if os.name == "nt" else "cp866", errors="replace")


def write_credentials(stream, password, *, user=None, db_password=None):
    if db_password is not None:
        stream.write(db_password + b"\n")
    if user:
        stream.write(user.encode() + b"\n")
    if user or password is not None:
        stream.write((password or b"") + b"\n")


@contextmanager
def seekable_stdin(password, *, user=None, db_password=None):
    # Stock ibcmd on Linux seeks on stdin when reading a password.
    with os.fdopen(os.memfd_create("bt-ibcmd-login", os.MFD_CLOEXEC), "w+b") as stream:
        os.fchmod(stream.fileno(), 0o600)
        write_credentials(stream, password, user=user, db_password=db_password)
        stream.seek(0)
        yield stream


def communicate(process, password, timeout, *, user=None, db_password=None):
    # stdin 为 NUL 时 ibcmd 会不停输出无换行的登录提示。必须在进程退出前同时读取两条管道。
    lock = Lock()
    # session --pid 不支持 --user。它按顺序询问用户名和密码，空密码也要单独占一行。
    expected = ["user", "password"] if user else (["password"] if password is not None else [])
    if db_password is not None:
        expected.insert(0, "password")
    rejected = False

    def read(stream):
        nonlocal rejected
        output = bytearray()
        start = 0
        while chunk := stream.read1(8192):
            previous = len(output)
            output.extend(chunk)
            last = chunk.rfind(b":")
            if last < 0:
                continue
            # 提示可以跨块，末尾可能只有半个 UTF-8 字符。只检查到最后一个冒号。
            end = previous + last + 1
            tail = output[max(start, previous - 2048):end]
            for match in PROMPT.finditer(decode(tail)):
                with lock:
                    prompt = "user" if match["user"] else "password"
                    if expected and expected[0] == prompt:
                        expected.pop(0)
                        start = end
                    else:
                        rejected = True
                        process.kill()
                        return b""
        return bytes(output)

    with ThreadPoolExecutor(max_workers=2) as pool:
        out = pool.submit(read, process.stdout)
        err = pool.submit(read, process.stderr)
        try:
            if process.stdin is not None:
                try:
                    with process.stdin:
                        write_credentials(process.stdin, password, user=user, db_password=db_password)
                except OSError as exc:
                    # ibcmd has already exited: its own output explains why. Windows reports this as EINVAL.
                    if exc.errno not in (errno.EPIPE, errno.EINVAL):
                        raise
            process.wait(timeout=timeout)
        except BaseException:
            process.kill()
            process.wait()
            raise
    stdout, stderr = out.result(), err.result()
    if rejected:
        raise LoginError(process.returncode)
    return stdout, stderr
