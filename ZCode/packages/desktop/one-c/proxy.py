"""Proxy settings and GitHub downloads, common for the starter and the IDE.

urllib signs in to a proxy only with Basic and has no SOCKS, so requests through a proxy go to curl.
"""
import base64
from http.client import parse_headers
import json
import os
import re
import shutil
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import (HTTPRedirectHandler, ProxyHandler, Request, build_opener, getproxies,
                            proxy_bypass)

from storage import checked, profile, root_key

TYPES = {"http": "http", "socks5": "socks5h"}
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
    data = json.loads(sys.stdin.buffer.read())
    session = data.pop("session", "")
    return data


def security(*args, **options):
    return subprocess.run(["/usr/bin/security", *args], capture_output=True, encoding="utf8", timeout=60, **options)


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
            raise ValueError("Нет пароля в связке ключей.")
        return base64.b64decode(text).decode()
    from ibcmd_auth import crypt
    return crypt(KEYCHAIN.encode(), base64.b64decode(secret), False).decode()


def load():
    try:
        return json.loads(checked(profile() / "proxy.json").read_bytes())
    except FileNotFoundError:
        return {"mode": "system"}


def saved_password(settings):
    if settings.get("secret"):
        try:
            return unprotect(settings["secret"])
        except (OSError, ValueError, subprocess.SubprocessError):
            raise ProxyError("Не удалось прочитать пароль прокси. Введите его заново в стартере.") from None
    if settings.get("session") and not session:
        raise ProxyError('Введите пароль прокси в стартере: "Версии" → "Прокси".')
    return session if settings.get("session") else ""


def prepare(data):
    """Check the form. An empty password means the saved one while the address and the login are the same."""
    mode = data.get("mode")
    if mode in ("system", "none"):
        return {"mode": mode}, ""
    settings = {"mode": "manual", **{name: str(data.get(name) or "").strip() for name in ("type", "host", "port", "login")}}
    login, password = settings["login"], data.get("password") or ""
    if mode != "manual" or settings["type"] not in TYPES:
        raise ValueError("Выберите тип прокси.")
    if not HOST.fullmatch(settings["host"]):
        raise ValueError("Введите адрес прокси без http:// и порта.")
    if not re.fullmatch("[0-9]{1,5}", settings["port"]) or not 0 < int(settings["port"]) < 65536:
        raise ValueError("Введите порт от 1 до 65535.")
    if ":" in login or not TEXT.fullmatch(login) or not TEXT.fullmatch(password):
        raise ValueError("Недопустимый логин или пароль прокси.")
    if password and not login:
        raise ValueError("Введите логин прокси.")
    old = load()
    if login and not password and all(old.get(name) == settings[name] for name in ("type", "host", "port", "login")):
        password = saved_password(old)
    return settings, password


def show():
    settings = load()
    return {**settings, "secret": bool(settings.get("secret")), "session": bool(settings.get("session") and session)}


def save(data):
    settings, password = prepare(data)
    if password:
        try:
            settings["secret"] = protect(password)
            if unprotect(settings["secret"]) != password:
                raise ValueError
        except (OSError, ValueError, subprocess.SubprocessError):
            settings.pop("secret", None)
            settings["session"] = True
    elif sys.platform == "darwin" and load().get("secret"):
        security("delete-generic-password", "-a", root_key(profile()), "-s", KEYCHAIN)
    file = checked(profile() / "proxy.json")
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(".tmp")
    temp.write_text(json.dumps(settings, indent=2), "utf8")
    os.replace(temp, file)
    return {**show(), "session": settings.get("session", False)}


def test(data):
    try:
        # This request does not count towards the GitHub limit.
        with urlopen("https://api.github.com/rate_limit", 20, prepare(data)) as response:
            response.read()
    except ProxyError:
        raise
    except HTTPError as error:
        raise ProxyError(f"GitHub ответил ошибкой HTTP {error.code}.") from None
    except OSError:
        raise ProxyError("GitHub недоступен. Проверьте сеть или укажите прокси.") from None
    return {"ok": True}


def system_proxy(host):
    proxies = getproxies()
    address = proxies.get("https") or proxies.get("all")
    if not address and proxies.get("socks"):
        address = re.sub("^[a-z]+://", "socks://", proxies["socks"])
    if not address or proxy_bypass(host):
        return None
    # The Windows setting means SOCKS4, other systems mean SOCKS5.
    return re.sub("^socks://", "socks4a://" if os.name == "nt" else "socks5h://", address)


class HttpsRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise ValueError("GitHub вернул небезопасную ссылку для скачивания.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def urlopen(request, timeout, form=None):
    """Like urllib.request.urlopen, but with the proxy from the settings and only with HTTPS redirects."""
    if isinstance(request, str):
        request = Request(request, headers={"User-Agent": "Better-Tools"})
    settings, password = form or (load(), None)
    address, credentials = None, ""
    if settings["mode"] == "system":
        address = system_proxy(urlsplit(request.full_url).hostname)
    elif settings["mode"] == "manual":
        address = f"{TYPES[settings['type']]}://{settings['host']}:{settings['port']}"
        if settings["login"]:
            credentials = f"{settings['login']}:{saved_password(settings) if password is None else password}"
    program = shutil.which("curl")
    if not address or not program and settings["mode"] == "system":
        return build_opener(ProxyHandler(None if address else {}), HttpsRedirect()).open(request, timeout=timeout)
    if not program:
        raise ProxyError("Для своего прокси нужна программа curl. Установите её и повторите попытку.")
    try:
        return Curl(program, request, timeout, address, credentials, "proxy-anyauth")
    except SignInError as error:
        if address.startswith("socks"):
            raise
        # Without a Kerberos ticket curl stops at Negotiate, although the proxy may also accept NTLM.
        try:
            return Curl(program, request, timeout, address, credentials, "proxy-ntlm")
        except ProxyError:
            raise error from None


def config(options):
    """Lines for curl --config. A None value means a switch."""
    lines = []
    for name, value in options:
        text = str(value).replace("\\", "\\\\").replace('"', '\\"')
        lines.append(name if value is None else f'{name} = "{text}"')
    return "\n".join(lines) + "\n"


class Curl:
    """The response of curl. Its settings go through stdin, so the password is not visible in the list of processes."""

    def __init__(self, program, request, timeout, address, credentials, auth):
        self.url = request.full_url
        options = [("url", self.url), ("proxy", address), ("location", None), ("silent", None), ("show-error", None),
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
            stderr=subprocess.PIPE, creationflags=HIDDEN,
            env={name: value for name, value in os.environ.items() if name.lower() != "no_proxy"})
        try:
            with self.process.stdin as stdin:
                stdin.write(config(options).encode())
            self.status = 300
            while self.status // 100 in (1, 3):
                line = self.process.stdout.readline()
                if not line.startswith(b"HTTP/"):
                    self.finish()
                    raise ProxyError("GitHub недоступен через прокси.")
                self.status = int(line.split()[1])
                self.headers = parse_headers(self.process.stdout)
            if self.status >= 400:
                raise HTTPError(self.url, self.status, "", self.headers, None)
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
    if refused and refused[1] == "407" or code in (7, 97) and re.search("rejected|authentication", errors, re.I):
        return SignInError("Прокси требует вход. Проверьте логин и пароль в настройках прокси.")
    if code == 5 or code == 7 and not answered:
        return ProxyError("Прокси недоступен. Проверьте адрес и порт.")
    if code == 28:
        return ProxyError("Прокси не ответил вовремя. Проверьте адрес и порт или повторите попытку.")
    if code == 1:
        return ProxyError("GitHub вернул небезопасную ссылку для скачивания.")
    if code == 60:
        return ProxyError("Не удалось проверить сертификат GitHub. Возможно, прокси подменяет его своим.")
    return ProxyError(f"GitHub недоступен через прокси (curl {code}).")
