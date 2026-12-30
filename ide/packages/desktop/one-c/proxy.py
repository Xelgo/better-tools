"""Proxy settings and GitHub downloads, common for the starter and the IDE.

urllib signs in to a proxy only with Basic and has no SOCKS, so requests through a proxy go to curl.
"""
from language import tr
import base64
from http.client import HTTPConnection, HTTPException, parse_headers
from io import BytesIO
import json
import os
import re
import shutil
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import (HTTPRedirectHandler, ProxyHandler, Request, build_opener, getproxies,
                            proxy_bypass)

from storage import checked, profile, root_key

TYPES = {"http": "http", "socks5": "socks5h"}
FIELDS = ("type", "host", "port", "login")
# Like urllib: a proxy itself is reached without TLS, even if the variable says https://.
SCHEMES = {"": "http", "https": "http", "socks": "socks5h"}
if os.name == "nt":
    # The Windows setting means SOCKS4. The proxy itself must look up the names.
    SCHEMES.update(socks="socks4a", socks4="socks4a")
HOST = re.compile(r'[^\s/:@"\\\x00-\x1f]{1,253}|\[[0-9a-fA-F:.]+\]')
TEXT = re.compile(r"[^\x00-\x1f\x7f]{0,256}")
KEYCHAIN = "Better Tools proxy"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
session = ""  # The password that the starter keeps when the system has no protected storage.


class ProxyError(OSError):
    pass


class SignInError(ProxyError):
    pass


def receive(args):
    """Passwords come from the starter only through stdin."""
    global session
    if args[-1:] != ["--stdin"]:
        return {}
    args.pop()
    data = json.loads(sys.stdin.buffer.readline())
    session = data.pop("session", "")
    return data


def security(*args, **options):
    try:
        return subprocess.run(["/usr/bin/security", *args], capture_output=True, encoding="utf8", timeout=60, **options)
    except subprocess.TimeoutExpired:
        raise ProxyError(tr("Связка ключей не ответила. Повторите попытку.")) from None


def protect(password):
    if sys.platform == "darwin":
        # Commands from stdin are not visible in the list of processes.
        text = base64.b64encode(password.encode()).decode()
        security("-i", input=f'add-generic-password -U -a {root_key(profile())} -s "{KEYCHAIN}" -w {text}\n')
        return "keychain"
    from ibcmd_auth import crypt
    return base64.b64encode(crypt(KEYCHAIN.encode(), password.encode(), True)).decode()


def unprotect(secret):
    if sys.platform == "darwin":
        text = security("find-generic-password", "-a", root_key(profile()), "-s", KEYCHAIN, "-w").stdout
        if not text:
            raise ValueError(tr("Нет пароля в связке ключей."))
        return base64.b64decode(text).decode()
    from ibcmd_auth import crypt
    return crypt(KEYCHAIN.encode(), base64.b64decode(secret), False).decode()


def load():
    file = checked(profile() / "proxy.json")
    try:
        settings = json.loads(file.read_bytes())
        if settings["mode"] not in ("system", "none") and not (
                settings["type"] in TYPES and settings.keys() >= {*FIELDS}):
            raise ValueError
        return settings
    except FileNotFoundError:
        return {"mode": "system"}
    except (ValueError, KeyError, TypeError):
        raise ProxyError(tr('Настройки прокси повреждены. Сохраните их заново в стартере: "Настройки" → "Прокси".')) from None


def current():
    """For the form: a damaged file must not stop the user from saving a new one."""
    try:
        return load()
    except ProxyError:
        return {"mode": "system"}


def saved_password(settings):
    temporary = settings.get("session")
    if temporary and session:
        return session  # In Linux the starter cannot replace an older secret, it only keeps it for the IDE.
    if settings.get("secret"):
        try:
            return unprotect(settings["secret"])
        except (OSError, ValueError):
            if not temporary:
                raise ProxyError(tr("Не удалось прочитать пароль прокси. Введите его заново в стартере.")) from None
    if temporary:
        raise ProxyError(tr('Введите пароль прокси в стартере ("Настройки" → "Прокси") и скачайте BSL Analyzer там же: '
                         "IDE этот пароль не знает."))
    return ""


def prepare(data):
    """Check the form. An empty password means the saved one while the address and the login are the same."""
    mode = data.get("mode")
    if mode in ("system", "none"):
        return {"mode": mode}, ""
    settings = {"mode": "manual", **{name: str(data.get(name) or "").strip() for name in FIELDS}}
    login, password = settings["login"], data.get("password") or ""
    if mode != "manual" or settings["type"] not in TYPES:
        raise ValueError(tr("Выберите тип прокси."))
    if settings["host"].count(":") > 1 and settings["host"][0] != "[":
        settings["host"] = f"[{settings['host']}]"  # IPv6
    if not HOST.fullmatch(settings["host"]):
        raise ValueError(tr("Введите адрес прокси без http:// и порта."))
    if not re.fullmatch("[0-9]{1,5}", settings["port"]) or not 0 < int(settings["port"]) < 65536:
        raise ValueError(tr("Введите порт от 1 до 65535."))
    if ":" in login or not TEXT.fullmatch(login) or not TEXT.fullmatch(password):
        raise ValueError(tr("Недопустимый логин или пароль прокси."))
    if password and not login:
        raise ValueError(tr("Введите логин прокси."))
    old = current()
    if login and not password and all(old.get(name) == settings[name] for name in FIELDS):
        password = saved_password(old)
    return settings, password


def show():
    settings = current()
    return {**settings, "secret": bool(settings.get("secret")), "session": bool(settings.get("session") and session)}


def save(data):
    settings, password = prepare(data)
    forget = sys.platform == "darwin" and not password and current().get("secret")
    if password:
        try:
            settings["secret"] = protect(password)
            if unprotect(settings["secret"]) != password:
                raise ValueError
        except (OSError, ValueError):
            settings.pop("secret", None)
            settings["session"] = True
    file = checked(profile() / "proxy.json")
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(".tmp")
    temp.write_text(json.dumps(settings, indent=2), "utf8")
    os.replace(temp, file)
    if forget:
        security("delete-generic-password", "-a", root_key(profile()), "-s", KEYCHAIN)
    return {**show(), "session": settings.get("session", False)}


def test(data):
    try:
        # This request does not count towards the GitHub limit.
        with urlopen("https://api.github.com/rate_limit", 20, prepare(data)) as response:
            response.read()
    except ProxyError:
        raise
    except HTTPError as error:
        raise ProxyError(tr("GitHub ответил ошибкой HTTP {code}.", {'code': format(error.code)})) from None
    except (OSError, HTTPException):
        raise ProxyError(tr("GitHub недоступен. Проверьте сеть или укажите прокси.")) from None
    return {"ok": True}


def system_proxy(host):
    proxies = getproxies()
    address = proxies.get("https") or proxies.get("all")
    if not address and proxies.get("socks"):
        address = "socks://" + proxies["socks"].rpartition("://")[2]
    if not address or proxy_bypass(host):
        return None
    scheme, _, rest = address.rpartition("://")
    return f"{SCHEMES.get(scheme.lower(), scheme)}://{rest}"


class HttpsRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise ValueError(tr("GitHub вернул небезопасную ссылку для скачивания."))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def find_curl():
    # Another curl earlier in PATH may not know the certificates that a company adds to Windows.
    return shutil.which(os.path.expandvars(r"%SystemRoot%\System32\curl.exe")) or shutil.which("curl")


def has_ntlm(program):
    """curl 8.20 and newer, also the one of Windows, comes without NTLM."""
    return b"NTLM" in subprocess.run([program, "--version"], capture_output=True, creationflags=HIDDEN).stdout


def offered(address, host, timeout):
    """The ways to sign in that an HTTP proxy names. The question goes without a login."""
    parts = urlsplit(address)
    if parts.scheme != "http":
        return set()
    connection = HTTPConnection(parts.hostname, parts.port or 1080, timeout=timeout)  # curl has the same default port.
    try:
        connection.request("CONNECT", host + ":443", headers={"Host": host + ":443"})
        answers = connection.getresponse().headers.get_all("Proxy-Authenticate", [])
        return {answer.partition(" ")[0].lower() for answer in answers}
    except (OSError, HTTPException):
        return set()
    finally:
        connection.close()


def urlopen(request, timeout, form=None):
    """Like urllib.request.urlopen, but with the proxy from the settings and only with HTTPS redirects."""
    if isinstance(request, str):
        request = Request(request, headers={"User-Agent": "Better-Tools"})
    settings, password = form or (load(), None)
    host = urlsplit(request.full_url).hostname
    # A comma is an empty list: without a list curl takes NO_PROXY.
    address, credentials, direct = None, "", ","
    if settings["mode"] == "system":
        address, direct = system_proxy(host), getproxies().get("no") or ","
    elif settings["mode"] == "manual":
        address = f"{TYPES[settings['type']]}://{settings['host']}:{settings['port']}"
        if settings["login"]:
            credentials = f"{settings['login']}:{saved_password(settings) if password is None else password}"
    program = find_curl()
    if not address or not program and settings["mode"] == "system":
        # Even when this address needs no proxy, a redirect may lead to one that does.
        handler = ProxyHandler({} if settings["mode"] == "none" else None)
        return build_opener(handler, HttpsRedirect()).open(request, timeout=timeout)
    if not program:
        raise ProxyError(tr("Для своего прокси нужна программа curl. Установите её и повторите попытку."))
    try:
        return Curl(program, request, timeout, address, direct, credentials, "proxy-anyauth")
    except SignInError:
        ways = offered(address, host, timeout)
        login = credentials or "@" in address and unquote(address)
        # curl stops at Negotiate, for example without a Kerberos ticket, although the proxy may accept another way.
        for way in ("ntlm", "digest", "basic") if login else ("ntlm",):
            if {"negotiate", way} <= ways:
                try:
                    return Curl(program, request, timeout, address, direct, credentials, "proxy-" + way)
                except ProxyError:
                    pass
        if "ntlm" in ways and not ways & {"digest", "basic"}:
            if not has_ntlm(program):
                raise SignInError(tr("Прокси не принял вход. Способ NTLM программа curl на этом компьютере "
                                  "не поддерживает.")) from None
            if login and not login.isascii():
                raise SignInError(tr("Прокси не принял логин и пароль. Для входа NTLM в них допустимы только латинские "
                                  "буквы, цифры и знаки.")) from None
        if settings.get("session") and not session:
            raise SignInError(tr("Прокси не принял сохранённый пароль. Если пароль изменился, скачайте BSL Analyzer "
                              "из стартера: IDE новый пароль не знает.")) from None
        raise


def config(options):
    """Lines for curl --config. A None value means a switch."""
    lines = []
    for name, value in options:
        text = str(value).replace("\\", "\\\\").replace('"', '\\"')
        lines.append(name if value is None else f'{name} = "{text}"')
    return "\n".join(lines) + "\n"


class Curl:
    """The response of curl. Its settings go through stdin, so the password is not visible in the list of processes."""

    def __init__(self, program, request, timeout, address, direct, credentials, auth):
        self.url = request.full_url
        options = [("url", self.url), ("proxy", address), ("noproxy", direct), ("location", None), ("silent", None), ("show-error", None),
                   ("proto", "=https"), ("proto-redir", "=https"), ("connect-timeout", timeout),
                   ("speed-time", timeout), ("speed-limit", 1), ("dump-header", "-"), ("suppress-connect-headers", None),
                   # Like urllib: offices often block the servers of revocation lists.
                   ("ssl-no-revoke", None), (auth, None)]
        options += [("header", f"{name}: {value}") for name, value in request.header_items()]
        if credentials or not address.startswith("socks") and "@" not in address:
            # A colon alone means the account of the current user: Windows or a Kerberos ticket.
            options.append(("proxy-user", credentials or ":"))
        self.process = subprocess.Popen(
            [program, "--disable", "--config", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, creationflags=HIDDEN)
        try:
            with self.process.stdin as stdin:
                stdin.write(config(options).encode())
            self.status = 300
            while self.status // 100 in (1, 3):
                line = self.process.stdout.readline()
                if not line.startswith(b"HTTP/"):
                    self.finish()
                    raise ProxyError(tr("GitHub недоступен через прокси."))
                self.status = int(line.split()[1])
                self.headers = parse_headers(self.process.stdout)
            if self.status >= 400:
                raise HTTPError(self.url, self.status, "", self.headers, BytesIO())
        except BaseException:
            self.close()
            raise

    def read(self, size=-1):
        data = self.process.stdout.read(size)
        if size < 0 or len(data) < size:
            self.finish()
        return data

    def finish(self):
        errors = self.process.stderr.read().decode(errors="replace")
        if code := self.process.wait():
            raise failure(code, errors)

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.process.stdout.close()
        self.process.stderr.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def failure(code, errors):
    """The text of curl may contain an address, so show only the code."""
    refused = re.search("(?:response|code) ([0-9]{3})", errors)
    # Some versions of curl also use code 7 when the proxy has answered.
    answered = refused or "SOCKS" in errors
    # With Negotiate, curl using SSPI can return 7 before reporting HTTP 407.
    no_credentials = code == 7 and re.search(r"\b(?:SEC_E_NO_CREDENTIALS|0x8009030e)\b", errors, re.I)
    rejected = code in (7, 97) and re.search("rejected|authentication", errors, re.I)
    if no_credentials or rejected or (refused and refused[1] == "407"):
        return SignInError(tr("Прокси требует вход. Проверьте логин и пароль в настройках прокси."))
    if code == 5 or code == 7 and not answered:
        return ProxyError(tr("Прокси недоступен. Проверьте адрес и порт."))
    if code == 28:
        return ProxyError(tr("Прокси не ответил вовремя. Проверьте адрес и порт или повторите попытку."))
    if code == 1:
        return ProxyError(tr("GitHub вернул небезопасную ссылку для скачивания."))
    if code == 60:
        return ProxyError(tr("Не удалось проверить сертификат GitHub. Возможно, прокси подменяет его своим."))
    return ProxyError(tr("GitHub недоступен через прокси (curl {code}).", {'code': format(code)}))
