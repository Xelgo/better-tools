"""Downloads through real local proxies: HTTP, Basic, Digest, NTLM and SOCKS5. No request leaves this computer."""
import base64
from contextlib import contextmanager, nullcontext
import ctypes
from hashlib import md5, sha256
from http.client import BadStatusLine
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import socket
from socketserver import StreamRequestHandler, ThreadingTCPServer
import ssl
import struct
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE / "ide/packages/desktop/one-c"), str(BASE / "tests/ide")]
import test_starter_contract as contract
from test_starter_contract import packages
from test_starter_downloads import archive
import bsl_install
import proxy
from storage import exclusive_lock, prepare_private_dir, runtime, workspace_scope

LOGIN, PASSWORD = "TEST\\user", 'p"a\\s s#пр:1'
USER = "Юзер"  # A real account on the Windows machine of CI.
API = "https://api.github.com/"
RELEASES = "repos/Xelgo/better-tools/releases"


def relay(first, second):
    def copy(source, target):
        try:
            while data := source.recv(65536):
                target.sendall(data)
        except OSError:
            pass
        for end in (source, target):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    thread = threading.Thread(target=copy, args=(first, second), daemon=True)
    thread.start()
    copy(second, first)
    thread.join()


class GitHub(BaseHTTPRequestHandler):
    answers = {}
    requests = []

    def do_GET(self):
        self.requests.append((self.path, self.headers))
        status, headers, body = self.answers.get(self.path, (404, {}, b""))
        chunked = "X-No-Length" in headers
        self.protocol_version = "HTTP/1.1" if chunked else "HTTP/1.0"
        self.send_response(status)
        length = {"Transfer-Encoding": "chunked"} if chunked else {"Content-Length": len(body)}
        for name, value in {**headers, **length}.items():
            self.send_header(name, value)
        self.end_headers()
        if "X-Silent" in headers:
            time.sleep(45)
        if "X-Slow" in headers:
            for start in range(0, len(body), 50):
                part = body[start:start + 50]
                self.wfile.write(b"%x\r\n%b\r\n" % (len(part), part) if chunked else part)
                time.sleep(.1)
            self.wfile.write(b"0\r\n\r\n" if chunked else b"")
            self.close_connection = True
            return
        if "X-Stuck" in headers:
            self.wfile.write(body[:1000])
            time.sleep(45)
        self.wfile.write(body[:-1] if "X-Broken" in headers else body)
        self.close_connection = True

    def log_message(self, *args):
        pass


def ntlm_challenge():
    name = "TEST".encode("utf-16le")
    info = b"".join(struct.pack("<HH", kind, len(name)) + name for kind in (2, 1)) + bytes(4)
    flags = 0xA0898205  # Unicode, NTLM, extended security, target information, 128 and 56 bits.
    return base64.b64encode(
        b"NTLMSSP\0" + struct.pack("<IHHII", 2, len(name), len(name), 56, flags) + os.urandom(8) + bytes(8)
        + struct.pack("<HHI", len(info), len(info), 56 + len(name)) + bytes([10, 0, 0, 0, 0, 0, 0, 15]) + name + info).decode()


def ntlm_user(message):
    size, _, start = struct.unpack_from("<HHI", message, 36)
    return message[start:start + size].decode("utf-16le")


def digest_accepted(value):
    def code(text):
        return md5(text.encode(), usedforsecurity=False).hexdigest()
    fields = dict(re.findall(r'(\w+)="([^"]*)"', value))
    return fields["response"] == code(f"{code('user:test:secret')}:1:{code('CONNECT:' + fields['uri'])}")


class Windows:
    """The side of the proxy in NTLM and Negotiate. Windows itself checks the password."""
    def __init__(self, kind):
        self.library = ctypes.WinDLL("secur32")
        self.account, self.context, self.started = (ctypes.c_void_p * 2)(), (ctypes.c_void_p * 2)(), False
        self.library.AcquireCredentialsHandleW(None, kind, 1, None, None, None, None, self.account, ctypes.c_int64())

    def answer(self, token):
        """0 is success, 0x90312 asks for the next message."""
        class Buffer(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("kind", ctypes.c_ulong), ("data", ctypes.c_void_p)]

        class List(ctypes.Structure):
            _fields_ = [("version", ctypes.c_ulong), ("count", ctypes.c_ulong), ("buffers", ctypes.POINTER(Buffer))]
        memory, reply = ctypes.create_string_buffer(token, len(token)), ctypes.create_string_buffer(16384)
        given, result = (Buffer(len(data), 2, ctypes.addressof(data)) for data in (memory, reply))
        status = self.library.AcceptSecurityContext(
            self.account, self.context if self.started else None, ctypes.byref(List(0, 1, ctypes.pointer(given))),
            0, 0, self.context, ctypes.byref(List(0, 1, ctypes.pointer(result))), ctypes.byref(ctypes.c_ulong()), ctypes.c_int64())
        self.started = True
        return status & 0xFFFFFFFF, base64.b64encode(reply.raw[:result.size]).decode()

    def user(self):
        name = ctypes.c_wchar_p()
        self.library.QueryContextAttributesW(self.context, 1, ctypes.byref(name))
        return name.value


OFFERS = {"negotiate": "Negotiate", "ntlm": "NTLM", "digest": 'Digest realm="test", nonce="1"', "basic": 'Basic realm="test"'}


class HttpProxy(StreamRequestHandler):
    """CONNECT only: the starter asks nothing without HTTPS."""
    def handle(self):
        server, windows = self.server, None
        while line := self.rfile.readline().decode():
            headers = {}
            while (header := self.rfile.readline().decode().strip()):
                name, value = header.split(": ", 1)
                headers[name.lower()] = value
            kind, _, value = headers.get("proxy-authorization", "").partition(" ")
            address = line.split()[1]
            server.seen.append((address, kind))
            if server.auth == "refuse":
                self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                continue
            ways = (server.auth or "").split()
            offers = [OFFERS[way] for way in ways]
            way = kind.lower() if kind.lower() in ways else ""
            if server.windows and way in ("ntlm", "negotiate"):
                windows = windows or Windows(kind)
                status, token = windows.answer(base64.b64decode(value))
                if status == 0x90312:
                    offers = [f"{kind} {token}"]
                else:
                    server.users.append((address, windows.user() if status == 0 else hex(status)))
                    windows, offers = None, offers if status else []
            elif way == "ntlm":
                message = base64.b64decode(value)
                if message[8] == 1:
                    offers = ["NTLM " + ntlm_challenge()]
                else:
                    user = ntlm_user(message)
                    server.users.append((address, user))
                    # The answer to the password is not checked, only the name shows a wrong encoding.
                    offers = [] if user.isascii() else offers
            elif (way == "basic" and base64.b64decode(value).decode() == f"{LOGIN}:{PASSWORD}"
                    or way == "digest" and digest_accepted(value)):
                offers = []
            if offers:
                lines = "".join(f"Proxy-Authenticate: {offer}\r\n" for offer in offers)
                self.wfile.write(f"HTTP/1.1 407 Sign in\r\n{lines}Content-Length: 0\r\n\r\n".encode())
                continue
            with socket.create_connection(server.github) as target:
                self.wfile.write(b"HTTP/1.1 200 Connected\r\n\r\n")
                relay(self.connection, target)
            return


def users_for(server, address):
    # Other programs also use the system proxy. Keep every attempt for this CONNECT target.
    return [user for target, user in server.users if target == address]


class SocksProxy(StreamRequestHandler):
    def handle(self):
        server, read = self.server, self.rfile.read
        methods = read(read(2)[1])
        method = 2 if server.auth else 0
        if method not in methods:
            self.wfile.write(b"\5\xff")
            return
        self.wfile.write(bytes([5, method]))
        if server.auth:
            login = read(read(2)[1]).decode()
            password = read(read(1)[0]).decode()
            accepted = (login, password) == (LOGIN, PASSWORD)
            self.wfile.write(bytes([1, not accepted]))
            if not accepted:
                return
        _, _, _, kind = read(4)
        # 3 is a name: the proxy itself must look it up.
        server.seen.append((read(read(1)[0]).decode() if kind == 3 else kind, "socks"))
        read(2)
        with socket.create_connection(server.github) as target:
            self.wfile.write(b"\5\0\0\1" + bytes(6))
            relay(self.connection, target)


class CurlErrors(unittest.TestCase):
    def test_negotiate_without_credentials(self):
        for reason in ("SEC_E_NO_CREDENTIALS", "0x8009030E"):
            with self.subTest(reason):
                error = proxy.failure(7, f"curl: (7) InitializeSecurityContext failed: {reason}")
                self.assertIsInstance(error, proxy.SignInError)
        error = proxy.failure(7, "curl: (7) Failed to connect to proxy port 3128")
        self.assertNotIsInstance(error, proxy.SignInError)
        self.assertIn("Прокси недоступен", str(error))


class Proxies(unittest.TestCase):
    # NativeProxies replaces these with the commands of the starter.
    side = "python"
    show, save = staticmethod(proxy.show), staticmethod(proxy.save)

    @staticmethod
    def check(form, timeout=None):
        return proxy.test(form) if timeout is None else proxy.urlopen(API, timeout, proxy.prepare(form))

    @staticmethod
    def load_settings():
        proxy.load()

    @classmethod
    def setUpClass(cls):
        folder = Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        cls.certificate = folder / "certificate.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                        "-subj", "/CN=api.github.com", "-addext", "subjectAltName=DNS:api.github.com,DNS:github.com",
                        "-keyout", folder / "key.pem", "-out", cls.certificate], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.certificate, folder / "key.pem")
        cls.context = context
        cls.github = cls.enterClassContext(cls.serve(ThreadingHTTPServer, GitHub, context))

    @staticmethod
    @contextmanager
    def serve(kind, handler, context=None, port=0, **options):
        with kind(("127.0.0.1", port), handler) as server:
            server.daemon_threads = True
            server.handle_error = lambda *args: None  # A client that does not trust the certificate hangs up.
            vars(server).update(options)
            if context:
                server.socket = context.wrap_socket(server.socket, server_side=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                yield server
            finally:
                server.shutdown()

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        clean = {name: value for name, value in os.environ.items() if not name.lower().endswith("_proxy")}
        # Without a session bus the tests never touch the keyring of a developer.
        clean.update(ZCODE_DATA_BASE_DIR=str(self.root), DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent")
        self.enterContext(patch.dict(os.environ, clean, clear=True))
        self.enterContext(patch.object(proxy, "session", ""))
        original = proxy.config
        self.enterContext(patch.object(proxy, "config", lambda options: original(
            [*options, ("cacert", self.certificate.as_posix())])))
        # Record what other programs could see: the arguments and the environment of every process.
        self.processes = []
        popen = subprocess.Popen

        def record(args, **options):
            self.processes.append((args, options.get("env") or dict(os.environ)))
            return popen(args, **options)
        self.enterContext(patch.object(subprocess, "Popen", side_effect=record))
        GitHub.answers = {"/rate_limit": (200, {}, b"{}")}
        GitHub.requests = []
        # The macOS keychain outlives the folder of the test.
        self.addCleanup(proxy.save, {"mode": "none"})

    def tearDown(self):
        self.assert_hidden(repr(self.processes))
        for file in self.root.rglob("*"):
            if file.is_file():
                self.assert_hidden(file.read_bytes().decode("utf8", "replace"))

    def assert_hidden(self, text):
        for secret in (PASSWORD, json.dumps(PASSWORD)[1:-1], repr(PASSWORD)[1:-1],
                       base64.b64encode(PASSWORD.encode()).decode(),
                       base64.b64encode(f"{LOGIN}:{PASSWORD}".encode()).decode()):
            self.assertNotIn(secret, text)

    def proxy(self, handler=HttpProxy, auth=None, windows=False):
        return self.enterContext(self.serve(ThreadingTCPServer, handler, github=self.github.server_address,
                                            auth=auth, seen=[], users=[], windows=windows))

    @staticmethod
    def form(server, kind="http", login="", password=""):
        port = server if isinstance(server, int) else server.server_address[1]
        return dict(mode="manual", type=kind, host="127.0.0.1", port=str(port), login=login, password=password)

    def test_proxy_types(self):
        for handler, kind, auth in ((HttpProxy, "http", None), (HttpProxy, "http", "basic"),
                                    (SocksProxy, "socks5", None), (SocksProxy, "socks5", "password")):
            with self.subTest(kind=kind, auth=auth):
                server = self.proxy(handler, auth)
                login = (LOGIN, PASSWORD) if auth else ()
                self.assertEqual(self.check(self.form(server, kind, *login)), {"ok": True})
                self.assertIn(server.seen[-1][0], ("api.github.com", "api.github.com:443"))

    def test_sign_in_is_refused(self):
        for handler, kind, auth in ((HttpProxy, "http", "basic"), (SocksProxy, "socks5", "password")):
            for login in ((), (LOGIN, "wrong")):
                with self.subTest(kind=kind, login=login), self.assertRaisesRegex(proxy.SignInError, "требует вход"):
                    self.check(self.form(self.proxy(handler, auth), kind, *login))

    def test_ntlm(self):
        server = self.proxy(auth="ntlm")
        if not proxy.has_ntlm(proxy.find_curl()):
            with self.assertRaisesRegex(proxy.SignInError, "не поддерживает"):
                self.check(self.form(server, login=LOGIN, password=PASSWORD))
            return
        self.check(self.form(server, login=LOGIN, password=PASSWORD))
        self.assertEqual(server.users, [("api.github.com:443", "user")])
        if os.name == "nt":
            self.check(self.form(server))
            self.assertEqual(server.users[-1][1].lower(), os.environ["USERNAME"].lower())
        with self.assertRaisesRegex(proxy.SignInError, "латинские"):
            self.check(self.form(server, login="юзер", password=PASSWORD))
        # The same letters in the address of the system.
        address = "http://%D1%8E:secret@127.0.0.1:" + str(server.server_address[1])
        with patch.dict(os.environ, https_proxy=address), self.assertRaisesRegex(proxy.SignInError, "латинские"):
            self.check({"mode": "system"})

    def test_curl_without_ntlm(self):
        form = self.form(self.proxy(auth="ntlm"), login="юзер", password=PASSWORD)
        with patch.object(proxy, "has_ntlm", return_value=False), self.assertRaisesRegex(proxy.SignInError, "не поддерживает"):
            proxy.test(form)

    def test_negotiate_is_not_the_only_way(self):
        for way, login in (("ntlm", (LOGIN, PASSWORD)), ("digest", ("user", "secret")), ("basic", (LOGIN, PASSWORD))):
            native = self.side == "rust" and os.name == "nt"  # WinHTTP
            if way == "ntlm" and not native and not proxy.has_ntlm(proxy.find_curl()):
                continue
            with self.subTest(way):
                server = self.proxy(auth="negotiate " + way)
                self.check(self.form(server, login=login[0], password=login[1]))
                self.assertEqual(server.seen[-1][1].lower(), way)
        # The proxy knows this login only for Basic, so Digest is refused before it.
        for auth in ("negotiate digest basic", "digest basic"):
            if auth.startswith("digest") and not (self.side == "rust" and os.name == "nt"):
                continue  # curl takes only the strongest way.
            with self.subTest(auth):
                server = self.proxy(auth=auth)
                self.check(self.form(server, login=LOGIN, password=PASSWORD))
                self.assertEqual([kind for _, kind in server.seen].count("Basic"), 1)
        # Basic shows the password to the network, so only a proxy that asks for it gets it.
        server = self.proxy(auth="negotiate digest")
        with self.assertRaises(proxy.SignInError):
            self.check(self.form(server, login="user", password="wrong"))
        self.assertNotIn("Basic", [kind for _, kind in server.seen])

    def test_unreachable(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        for kind in ("http", "socks5"):
            with self.subTest(kind), self.assertRaisesRegex(proxy.ProxyError, "Прокси недоступен"):
                self.check(self.form(port, kind, LOGIN, PASSWORD))
        with self.assertRaisesRegex(proxy.ProxyError, "GitHub недоступен через прокси"):
            self.check(self.form(self.proxy(auth="refuse")))
        silent = self.enterContext(socket.create_server(("127.0.0.1", 0)))
        with self.assertRaisesRegex(proxy.ProxyError, "вовремя"):
            self.check(self.form(silent.getsockname()[1]), 2)

    def test_answers_of_github(self):
        GitHub.answers.update({
            "/http": (302, {"Location": "http://api.github.com/file"}, b""),
            "/https": (302, {"Location": API + "file"}, b""),
            "/file": (200, {}, b"\r\nHTTP/1.1 data" * 9000),
            "/broken": (200, {"X-Broken": 1}, b"data"),
            "/limit": (403, {"X-RateLimit-Remaining": "0"}, b"{}"),
        })
        proxy.save(self.form(self.proxy()))
        with proxy.urlopen(API + "https", 20) as response:
            self.assertEqual(response.read(), b"\r\nHTTP/1.1 data" * 9000)
        with self.assertRaisesRegex(proxy.ProxyError, "небезопасную"):
            proxy.urlopen(API + "http", 20)
        with self.assertRaises(proxy.ProxyError), proxy.urlopen(API + "broken", 20) as response:
            response.read()
        with patch.object(proxy, "HTTPError", wraps=HTTPError) as created, self.assertRaises(HTTPError) as error:
            proxy.urlopen(API + "limit", 20)
        # Python 3.11.0rc1 from Ubuntu 22.04 cannot close an error without a body.
        self.assertIsNotNone(created.call_args.args[4])
        self.assertEqual((error.exception.code, error.exception.headers["X-RateLimit-Remaining"]), (403, "0"))
        error.exception.close()

    def test_redirect_must_keep_https(self):
        req = Request("https://api.github.com/example")
        with self.assertRaisesRegex(ValueError, "небезопасную"):
            proxy.HttpsRedirect().redirect_request(req, None, 302, "", {}, "http://example.org/archive")

    def test_analyzer_through_proxy(self):
        data = b"analyzer" * 400_000
        asset = bsl_install.Asset("test-x64", len(data), sha256(data).hexdigest())
        path = "/" + (bsl_install.RELEASE + asset.name).split("/", 3)[3]
        proxy.save(self.form(self.proxy(SocksProxy, "password"), "socks5", LOGIN, PASSWORD))
        proxy.session = PASSWORD
        with patch.object(bsl_install, "current_asset", return_value=asset), \
                patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER="", LOCALAPPDATA=str(self.root / "empty")):
            folder = runtime(self.root)
            prepare_private_dir(folder)
            self.enterContext(workspace_scope(SimpleNamespace(runtime=folder)))
            installer = bsl_install.AnalyzerInstall(folder)
            for body, message in ((data[:-1] + b"?", "SHA-256"), (data + b"?", "превышает"), (data[:-1], "не полностью")):
                GitHub.answers[path] = (200, {}, body)
                with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                    installer.install()
                self.assertFalse(installer.path.exists())
            GitHub.answers[path] = (200, {}, data)
            installer.install()
        self.assertEqual(installer.path.read_bytes(), data)

    def test_system_settings(self):
        server = self.proxy()
        address = "http://127.0.0.1:%d" % server.server_address[1]
        with patch.object(proxy, "getproxies", return_value={"https": address}):
            proxy.test({"mode": "system"})
            self.assertEqual(server.seen, [("api.github.com:443", "")])
            # Without curl the present way with urllib stays.
            for mode, curl, proxies in (("system", None, None), ("none", "curl", {}), ("excluded", "curl", None)):
                excluded = {"no_proxy": "api.github.com"} if mode == "excluded" else {}
                mode = "system" if excluded else mode
                with patch.object(proxy.shutil, "which", return_value=curl), patch.dict(os.environ, excluded), \
                        patch.object(proxy, "ProxyHandler") as handler, patch.object(proxy, "build_opener"):
                    proxy.urlopen(API, 5, ({"mode": mode}, ""))
                handler.assert_called_once_with(proxies)
        with patch.object(proxy, "getproxies", return_value={}), patch.object(proxy, "build_opener") as opener:
            proxy.urlopen(API, 5)
        opener.assert_called_once()
        self.assertEqual(len(self.processes), 1)
        with patch.object(proxy.shutil, "which", return_value=None), self.assertRaisesRegex(proxy.ProxyError, "curl"):
            proxy.test(self.form(server))

    def test_system_address(self):
        windows = os.name == "nt"
        if windows:
            self.assertRegex(proxy.find_curl(), r"(?i)\\system32\\curl\.exe$")
        socks = "socks4a://proxy:1" if windows else "socks5h://proxy:1"
        for name, value, expected in (
                ("https_proxy", "http://a:b@proxy:1", "http://a:b@proxy:1"), ("https_proxy", "proxy:1", "http://proxy:1"),
                # urllib never uses TLS with the proxy itself.
                ("https_proxy", "https://proxy:1", "http://proxy:1"), ("http_proxy", "http://proxy:1", None),
                ("all_proxy", "http://proxy:1", "http://proxy:1"), ("all_proxy", "socks5h://proxy:1", "socks5h://proxy:1"),
                ("all_proxy", "socks://proxy:1", socks), ("socks_proxy", "http://proxy:1", socks),
                # urllib gives this for the SOCKS setting of Windows.
                ("https_proxy", "socks4://proxy:1", socks if windows else "socks4://proxy:1")):
            with self.subTest(name=name, value=value), patch.dict(os.environ, {name: value}):
                self.assertEqual(proxy.system_proxy("api.github.com"), expected)
        for value, direct in (("github.com", True), ("x.test, .github.com", True), ("*", True), ("hub.com", False), ("", False)):
            with self.subTest(no_proxy=value), patch.dict(os.environ, https_proxy="http://proxy:1", no_proxy=value):
                self.assertEqual(proxy.system_proxy("api.github.com"), None if direct else "http://proxy:1")

    def test_exceptions_for_redirects(self):
        GitHub.answers.update({"/go": (302, {"Location": API + "file"}, b""), "/file": (200, {}, b"data")})
        server, original = self.proxy(), proxy.config
        address = "http://127.0.0.1:%d" % server.server_address[1]
        target = "api.github.com:443:127.0.0.1:%d" % self.github.server_address[1]
        with patch.object(proxy, "config", lambda options: original([*options, ("connect-to", target)])), \
                patch.dict(os.environ, https_proxy=address, no_proxy="api.github.com"), \
                proxy.urlopen("https://github.com/go", 20) as response:
            self.assertEqual(response.read(), b"data")
        self.assertEqual(server.seen, [("github.com:443", "")])

    def test_own_proxy_has_no_exceptions(self):
        # The user has entered this proxy for GitHub, so the exceptions of the system do not matter.
        server = self.proxy()
        with patch.dict(os.environ, no_proxy="*"):
            self.check(self.form(server))
        self.assertEqual(server.seen, [("api.github.com:443", "")])

    def test_damaged_settings(self):
        file = proxy.profile() / "proxy.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        for text in ("", "[]", "{}", '{"mode": "manual", "type": "http"}'):
            with self.subTest(text):
                file.write_text(text, "utf8")
                with self.assertRaisesRegex(proxy.ProxyError, "повреждены"):
                    self.load_settings()
                self.assertEqual(self.show()["mode"], "system")
        self.save(self.form(3128))
        self.assertEqual(proxy.load()["port"], "3128")

    def test_older_secret_in_the_ide(self):
        server = self.proxy(auth="basic")
        saved = {**self.form(server, login=LOGIN), "secret": "QlQx", "session": True}
        proxy.save(saved)  # Creates the folder.
        (proxy.profile() / "proxy.json").write_text(json.dumps(saved), "utf8")
        with patch.object(proxy, "unprotect", return_value=PASSWORD):
            proxy.urlopen(API + "rate_limit", 20).close()
        with patch.object(proxy, "unprotect", return_value="old"):
            with self.assertRaisesRegex(proxy.SignInError, "Analyzer из стартера"):
                proxy.urlopen(API, 20)
            with patch.object(proxy, "session", PASSWORD):  # The starter knows the new password.
                proxy.urlopen(API + "rate_limit", 20).close()
        with patch.object(proxy, "unprotect", side_effect=ValueError), \
                self.assertRaisesRegex(proxy.ProxyError, "скачайте BSL Analyzer"):
            proxy.urlopen(API, 20)

    @unittest.skipUnless(sys.platform == "darwin", "Only the keychain is apart from the file")
    def test_failed_save_keeps_the_password(self):
        self.save(self.form(3128, login=LOGIN, password=PASSWORD))
        proxy.profile().chmod(0o500)
        self.addCleanup(proxy.profile().chmod, 0o700)
        with self.assertRaises((OSError, ValueError)):
            self.save({"mode": "none"})
        self.assertEqual(proxy.saved_password(proxy.load()), PASSWORD)

    def test_errors_have_a_text(self):
        with patch.object(proxy, "build_opener") as opener:
            opener.return_value.open.side_effect = BadStatusLine("")
            with self.assertRaisesRegex(proxy.ProxyError, "GitHub недоступен"):
                proxy.test({"mode": "none"})
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("security", 60)), \
                self.assertRaisesRegex(proxy.ProxyError, "Связка ключей"):
            proxy.security("-i")

    def test_form(self):
        good = self.form(3128, "http", LOGIN, PASSWORD)
        for name, value in (("mode", "other"), ("type", "ftp"), ("host", "http://proxy"), ("host", "http://proxy:3128"), ("host", "a b"), ("host", ""),
                            ("port", "0"), ("port", "65536"), ("port", ""), ("login", "a:b"), ("login", ""),
                            ("password", "a\nurl = x")):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                self.save({**good, name: value})
        for host in ("::1", "[::1]"):
            self.assertEqual(self.save({**good, "host": host})["host"], "[::1]")


class StarterError(proxy.SignInError, ValueError):
    """The starter gives only a text."""


class NativeProxies(Proxies):
    """The same settings and proxies for the native starter."""
    side = "rust"
    # These tests are about the code in Python.
    test_system_address = test_errors_have_a_text = test_curl_without_ntlm = None
    test_older_secret_in_the_ide = test_redirect_must_keep_https = None

    @classmethod
    def setUpClass(cls):
        contract.Native.setUpClass()
        super().setUpClass()
        if os.name == "nt":  # There only the certificates of the system are trusted.
            if not os.environ.get("CI"):
                raise unittest.SkipTest("The test does not change the certificates of a developer")
            subprocess.run(["certutil", "-addstore", "Root", cls.certificate], check=True, capture_output=True)
            cls.addClassCleanup(subprocess.run, ["certutil", "-delstore", "Root", "api.github.com"], capture_output=True)
            subprocess.run(["net", "user", USER, PASSWORD, "/add"], check=True, capture_output=True)
            cls.addClassCleanup(subprocess.run, ["net", "user", USER, "/delete"], capture_output=True)

    def setUp(self):
        super().setUp()
        proxy.profile().mkdir()
        (proxy.profile() / "starter-language.json").write_text('{"language":"ru"}', "utf8")
        if os.name != "nt":
            # Record what other programs could see. CONNECT leads a direct connection to the server of the test.
            self.log, file = self.root / "curl.txt", self.root / "bin/curl"
            file.parent.mkdir()
            file.write_text(f'#!/bin/sh\n{{ printf "%s\\n" "$@"; env; }} >>"{self.log}"\n'
                            f'exec "{shutil.which("curl")}" "$@" $CONNECT\n')
            file.chmod(0o755)
            self.enterContext(patch.dict(os.environ, CURL_CA_BUNDLE=str(self.certificate),
                                         PATH=f"{file.parent}{os.pathsep}{os.environ['PATH']}"))

    def command(self, *args, **data):
        result = subprocess.run([contract.EXE, "--cli", *args, "--stdin"],
                                input=json.dumps(data), capture_output=True, encoding="utf8")
        self.assert_hidden(result.stdout + result.stderr)
        return result

    def test_password_between_starts(self):
        form = self.form(self.proxy(SocksProxy, "password"), "socks5", LOGIN, PASSWORD)
        result = self.command("proxySave", **form)
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = json.loads(result.stdout)
        # Linux has no session bus here, other systems always have their storage.
        self.assertEqual((saved["secret"], saved["session"]), (os.name == "nt" or sys.platform == "darwin", sys.platform == "linux"))
        if saved["session"]:
            with self.assertRaisesRegex(proxy.ProxyError, "Введите пароль"):
                proxy.urlopen(API + "rate_limit", 20)
            proxy.session = PASSWORD
        with proxy.urlopen(API + "rate_limit", 20) as response:
            self.assertEqual(response.read(), b"{}")
        # The saved password stays for the same address and never goes to another one.
        self.assertEqual(proxy.prepare({**form, "password": ""})[1], PASSWORD)
        self.assertEqual(proxy.prepare({**form, "password": "", "host": "other.test"})[1], "")
        self.assertEqual(json.loads(self.command("proxy", session=proxy.session).stdout), saved)
        proxy.save({"mode": "none"})
        self.assertEqual(proxy.load(), {"mode": "none"})
        if sys.platform == "darwin":
            with self.assertRaises(ValueError):
                proxy.unprotect("keychain")

    def test_command_fails(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            dead = self.form(free.getsockname()[1], "http", LOGIN, PASSWORD)
        result = self.command("proxyTest", **dead)
        self.assertRegex(result.stderr, "^Прокси недоступен")

    def load_settings(self):
        self.starter("catalog", "")

    @staticmethod
    def publish(kind="ide"):
        """Only the second page has a finished release."""
        data = archive(kind)
        digest = sha256(data).hexdigest()
        asset = dict(id=42, name=f"better-tools-{kind}-1.2.3-{packages.TARGET}.zip", digest="sha256:" + digest)
        release = dict(draft=False, prerelease=False, assets=[asset], published_at="2026-12-19T16:00:00Z")
        for page, releases in ((1, [dict(release, draft=True), dict(release, prerelease=True)] * 50), (2, [release])):
            GitHub.answers[f"/{RELEASES}?per_page=100&page={page}"] = (200, {}, json.dumps(releases).encode())
        GitHub.answers[f"/{RELEASES}/assets/42"] = (302, {"Location": "https://github.com/file"}, b"")
        GitHub.answers["/file"] = (200, {}, data)
        return data, digest

    def test_release_for_this_system(self):
        self.save(self.form(self.proxy()))
        assets, expected = [], []
        systems = ("win-x64", "linux-x64", "mac-arm64")
        for kind, version, targets in (("ide", "1.0.18", systems), ("starter", "1.1.9", systems),
                                       ("ide", "1.0.17", ["win-x64"]), ("starter", "1.2.0", ["mac-arm64"])):
            for index, target in enumerate(targets):
                name = f"better-tools-{kind}-{version}-{target}.zip"
                digest = sha256(name.encode()).hexdigest()
                assets.append(dict(id=index, name=name, digest="sha256:" + digest))
                assets.append(dict(id=index + 10, name=name + ".sha256", digest="sha256:" + "0" * 64))
                if target == packages.TARGET:
                    expected.append(dict(kind=kind, version=version, digest=digest))
        release = dict(draft=False, prerelease=False, assets=assets)
        GitHub.answers[f"/{RELEASES}?per_page=100&page=1"] = (200, {}, json.dumps([release]).encode())
        self.assertEqual(self.starter("catalog", ""), expected)

    def test_anonymous_install(self):
        self.save(self.form(self.proxy()))
        for kind in ("ide", "starter"):
            with self.subTest(kind):
                _, digest = self.publish(kind)
                self.assertEqual(self.starter("catalog", ""), [
                    dict(kind=kind, version="1.2.3", digest=digest, date="2026-12-19")])
                GitHub.requests.clear()
                state = self.starter("install", "", kind, "1.2.3", digest)
                path = state["starterPath"] if kind == "starter" else state["ide"]["1.2.3"]
                self.assertTrue(Path(path).is_file())
                self.assertEqual([path for path, _ in GitHub.requests], [
                    f"/{RELEASES}?per_page=100&page=1", f"/{RELEASES}?per_page=100&page=2",
                    f"/{RELEASES}/assets/42", "/file"])
                self.assertEqual(GitHub.requests[-2][1]["Accept"], "application/octet-stream")
                for _, headers in GitHub.requests:
                    self.assertNotIn("authorization", {name.lower() for name in headers})

    def test_install_through_proxy(self):
        data, digest = self.publish()
        server = self.proxy(auth="basic")
        proxy.save(self.form(server, login=LOGIN, password=PASSWORD))
        proxy.session = PASSWORD
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.install("0" * 64)
        for headers, body, error in (({"X-Broken": 1}, data, "через прокси"), ({}, data[:-1] + b"?", "Контрольная сумма")):
            GitHub.answers["/file"] = (200, headers, body)
            with self.assertRaisesRegex((proxy.ProxyError, ValueError), error):
                self.install(digest)
            files = [p.name for p in (self.root / "one-c").rglob("*") if p.is_file() and p.suffix != ".lock"]
            self.assertCountEqual(files, ["proxy.json", "starter-language.json"])
        GitHub.answers["/file"] = (200, {}, data)
        self.assertIn("1.2.3", self.install(digest)["ide"])
        self.assertIn(("github.com:443", "Basic"), server.seen)
        paths = [path for path, _ in GitHub.requests]
        self.assertEqual(paths[-4:], [*(path for path in GitHub.answers if path != "/rate_limit")])
        self.assertEqual(GitHub.requests[-2][1]["Accept"], "application/octet-stream")
        for _, headers in GitHub.requests:
            self.assertFalse({"authorization", "proxy-authorization", "cookie"} & {name.lower() for name in headers})

    def starter(self, *args, **data):
        result = self.command(*args, **data)
        if result.returncode:
            raise StarterError(result.stderr.strip())
        return json.loads(result.stdout)

    def show(self):
        return self.starter("proxy")

    def save(self, form):
        return self.starter("proxySave", **form)

    def check(self, form, timeout=None):
        return self.starter("proxyTest", **form)

    def install(self, digest):
        return self.starter("install", "", "ide", "1.2.3", digest, session=PASSWORD)

    def test_answers_of_github(self):
        self.save(self.form(self.proxy()))
        # curl has its own answers to a bad address.
        bad = [{}, {"Location": API + "a" * 9000}] if os.name == "nt" else []
        for status, headers, body, message in (
                *((302, headers, b"", "неверную ссылку") for headers in bad),
                (302, {"Location": "http://api.github.com/file"}, b"", "небезопасную"),
                (403, {"X-RateLimit-Remaining": "0"}, b"{}", "лимит"), (429, {}, b"", "лимит"),
                (403, {}, b"", "HTTP 403"), (404, {}, b"", "HTTP 404"), (200, {}, b"{}", "неверный список"),
                (200, {"X-Broken": 1}, b"[]", "через прокси")):
            GitHub.answers[f"/{RELEASES}?per_page=100&page=1"] = (status, headers, body)
            with self.subTest(message), self.assertRaisesRegex(StarterError, message):
                self.starter("catalog", "")
        GitHub.answers["/rate_limit"] = (500, {}, b"")
        with self.assertRaisesRegex(StarterError, "HTTP 500"):
            self.check(self.form(self.proxy()))

    def watch(self, *args, cancel=lambda event: False):
        """Runs an installation like the window: its events, the exit code, the errors and the seconds after the cancel.
        In Windows the output ends only when its curl has stopped too."""
        process = self.enterContext(subprocess.Popen(
            [contract.EXE, "--cli", *args, "--stdin", "--progress"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf8"))
        process.stdin.write(json.dumps(dict(session=PASSWORD)) + "\n")
        process.stdin.flush()
        events, pressed = [], None
        for line in process.stdout:
            event = json.loads(line).get("progress")
            if event:
                events.append(event)
                if not pressed and cancel(event):
                    process.stdin.write("cancel\n")
                    process.stdin.flush()
                    pressed = time.monotonic()
        error = process.stderr.read()
        return events, process.wait(), error, pressed and time.monotonic() - pressed

    def files(self):
        """Everything but the locks and the folder for versions itself."""
        return {p: p.is_file() and p.read_bytes() for p in (self.root / "one-c").rglob("*")
                if p.suffix != ".lock" and p.name != "IDE"}

    def progress_ways(self):
        """WinHTTP and curl on Windows, curl elsewhere."""
        for handler, kind in ((HttpProxy, "http"), (SocksProxy, "socks5")):
            self.save(self.form(self.proxy(handler), kind))
            yield kind

    def test_progress(self):
        data, digest = self.publish()
        for kind in self.progress_ways():
            for headers, total in (({"X-Slow": 1}, len(data)), ({"X-Slow": 1, "X-No-Length": 1}, 0)):
                GitHub.answers["/file"] = (200, headers, data)
                begin = time.monotonic()
                events, code, error, _ = self.watch("install", "", "ide", "1.2.3", digest)
                self.assertEqual((code, error), (0, ""), (kind, headers))
                self.assertLess(len(events), (time.monotonic() - begin) * 4 + 9)
                steps = list(dict.fromkeys(event["step"] for event in events))
                self.assertEqual(steps, ["Соединяемся с GitHub…", "Скачиваем IDE 1.2.3…",
                                         "Проверяем и распаковываем пакет…", "Завершаем установку…"])
                loaded = [event for event in events if event["step"] == steps[1]]
                self.assertEqual({event["total"] for event in loaded}, {total})
                sizes = [event["done"] for event in loaded]
                self.assertEqual(sizes, sorted(sizes))
                self.assertEqual((sizes[0], sizes[-1]), (0, len(data)))
                self.assertFalse(events[-1]["cancel"])
                self.starter("remove", "1.2.3")

    def test_cancel_update_check(self):
        self.save(self.form(self.proxy()))
        url = f"/{RELEASES}?per_page=100&page=1"
        GitHub.answers[url] = (200, {"X-Slow": 1}, b"[" + b" " * 4000 + b"]")
        events, code, error, seconds = self.watch("catalog", "", cancel=lambda event: True)
        self.assertEqual(events, [dict(step="Соединяемся с GitHub…", done=0, total=0)])
        self.assertEqual((code, error.strip()), (1, "Проверка обновлений отменена."))
        self.assertLess(seconds, 5)

    def test_cancel(self):
        data, digest = self.publish()
        list_url = f"/{RELEASES}?per_page=100&page=1"
        releases = GitHub.answers[list_url]
        for kind in self.progress_ways():
            # The server is silent: before the list, before the file and in the middle of it.
            for path, answer, ready in (
                    (list_url, (200, {"X-Silent": 1}, releases[2]), lambda event: "Соединяемся" in event["step"]),
                    ("/file", (200, {"X-Stuck": 1}, data * 9), lambda event: "Скачиваем" in event["step"])):
                GitHub.answers.update({list_url: releases, "/file": (200, {}, data), path: answer})
                before = self.files()
                events, code, error, seconds = self.watch("install", "", "ide", "1.2.3", digest, cancel=ready)
                self.assertEqual((code, error.strip()), (1, "Установка отменена."), (kind, path, events))
                self.assertLess(seconds, 5)
                self.assertEqual(self.files(), before)
            GitHub.answers["/file"] = (200, {}, data)
            self.assertIn("1.2.3", self.install(digest)["ide"])
            self.starter("remove", "1.2.3")

    def analyzer(self, data):
        """The release has this file. Python and the starter get it from the same address."""
        asset = bsl_install.Asset(bsl_install.current_target(), len(data), sha256(data).hexdigest())
        table = dict(version=bsl_install.VERSION, assets={asset.target: dict(size=asset.size, sha256=asset.sha256)})
        self.enterContext(patch.object(bsl_install, "current_asset", return_value=asset))
        self.enterContext(patch.dict(os.environ, ONEC_NO_LSP="", ONEC_BSL_ANALYZER="", BT_TEST_ANALYZER=json.dumps(table)))
        path = "/" + (bsl_install.RELEASE + asset.name).split("/", 3)[3]
        GitHub.answers[path] = (200, {}, data)
        return path, bsl_install.AnalyzerInstall(runtime(self.root))

    def test_analyzer_through_proxy(self):
        data = b"analyzer" * 9000
        path, installer = self.analyzer(data)
        for kind in self.progress_ways():
            # With curl the profile is on another disk than the workspace.
            place = contract.other_disk(self.root) if kind == "socks5" else self.root
            area = Path(self.enterContext(TemporaryDirectory(dir=place))).resolve()
            if os.name == "nt":
                contract.share(area)
            # A killed starter has left them: with this workspace and before the first one.
            shared = installer.path.parent.parent / "tmp"
            for temp in (runtime(area) / "tmp", shared):
                dead = temp / "bsl-install-dead"
                dead.mkdir(parents=True)
                (dead / "starter.lock").touch()
            install = "analyzer", str(area), "--install"
            for answer, message in (((200, {}, data[:-1] + b"?"), "SHA-256 файла"), ((200, {}, data + b"?"), "Размер файла"),
                                    ((200, {}, data[:-1]), "Размер файла"), ((200, {"X-Broken": 1}, data), "GitHub недоступен"),
                                    ((404, {}, b""), "HTTP 404"), ((200, {"X-Stuck": 1}, data), "^Установка отменена"),
                                    ((200, {"X-Silent": 1}, data), "^Установка отменена")):
                GitHub.answers[path] = answer
                stage = "Скачивание" if "X-Stuck" in answer[1] else "Соединение" if "X-Silent" in answer[1] else None
                events, code, error, seconds = self.watch(*install, cancel=lambda event: stage and stage in event["step"])
                with self.subTest(kind=kind, message=message):
                    self.assertEqual(code, 1, events)
                    self.assertRegex(error, message)
                    self.assertLess(seconds or 0, 5)
                    self.assertFalse(installer.path.exists())
                    self.assertEqual(sorted(p.name for p in area.rglob("*")), [".gitignore", ".metadata", "BetterTools", "tmp"])
            GitHub.answers[path] = (200, {}, data)
            events, code, error, _ = self.watch(*install)
            self.assertEqual((code, error), (0, ""))
            self.assertEqual(list(dict.fromkeys(event["step"] for event in events)), [
                "Соединение с GitHub", "Скачивание с GitHub", "Проверка SHA-256", "Установка для всех рабочих областей"])
            self.assertIn(dict(step="Скачивание с GitHub", done=len(data), total=len(data)), events)
            self.assertFalse(events[-1]["cancel"])
            self.assertEqual(list((area / ".metadata/BetterTools/tmp").iterdir()), [])
            self.assertEqual(list(shared.iterdir()), [])
            self.assertEqual([p.name for p in installer.path.parent.iterdir()], [installer.path.name])
            self.assertTrue(os.access(installer.path, os.X_OK))
            self.assertFalse(os.name == "nt" and contract.shared(installer.path))
            # The IDE takes this file, and nobody downloads it again.
            GitHub.requests.clear()
            self.assertTrue(installer.installed())
            installer.install()
            self.assertEqual(self.starter(*install)["state"], "installed")
            self.assertEqual(GitHub.requests, [])
            installer.path.unlink()

    def test_before_first_workspace(self):
        data = b"analyzer" * 9000
        path, installer = self.analyzer(data)
        self.save(self.form(self.proxy()))
        self.assertEqual(self.starter("analyzer")["state"], "missing")
        folder = installer.path.parent.parent
        with exclusive_lock(folder / (installer.asset.target + ".lock"), "busy"):
            self.assertEqual(self.starter("analyzer")["state"], "running")
            with self.assertRaisesRegex(StarterError, "уже выполняется"):
                self.starter("analyzer", "--install")
        GitHub.answers[path] = (200, {}, data[:-1] + b"?")
        with self.assertRaisesRegex(StarterError, "SHA-256"):
            self.starter("analyzer", "--install")
        self.assertFalse(installer.path.exists())
        self.assertEqual(list((folder / "tmp").iterdir()), [])
        GitHub.answers[path] = (200, {}, data)
        self.assertEqual(self.starter("analyzer", "--install")["state"], "installed")
        self.assertEqual(list((folder / "tmp").iterdir()), [])
        self.assertFalse((self.root / "one-c/launcher.json").exists())
        self.assertFalse(runtime(self.root).exists())
        GitHub.requests.clear()
        area = self.root / "First"
        self.starter("create", str(area), "--hash-threads", "4")
        self.assertEqual(self.starter("analyzer", str(area))["state"], "installed")
        self.assertEqual(bsl_install.AnalyzerInstall(runtime(area)).select(), ("upstream", installer.path))
        self.assertEqual(GitHub.requests, [])

    def test_analyzer_in_the_ide_at_the_same_time(self):
        data = b"analyzer" * 200
        path, installer = self.analyzer(data)
        GitHub.answers[path] = (200, {"X-Slow": 1}, data)
        self.save(self.form(self.proxy()))
        refused = []

        def other(event):
            if "Скачивание" in event["step"] and not refused:
                with self.assertRaisesRegex(ValueError, "уже выполняется"):
                    installer.install()
                refused.append(event)
        _, code, error, _ = self.watch("analyzer", str(self.root), "--install", cancel=other)
        self.assertEqual((code, error, len(refused)), (0, "", 1))
        self.assertTrue(installer.installed())

    def test_failure_keeps_the_installed_version(self):
        _, digest = self.publish()
        self.save(self.form(self.proxy()))
        before = self.install(digest)
        data = b"other" * 1000
        digest = sha256(data).hexdigest()
        asset = dict(id=42, name=f"better-tools-ide-1.2.4-{packages.TARGET}.zip", digest="sha256:" + digest)
        releases = [dict(draft=False, prerelease=False, assets=[asset])]
        GitHub.answers[f"/{RELEASES}?per_page=100&page=1"] = (200, {}, json.dumps(releases).encode())
        GitHub.answers["/file"] = (200, {"X-Broken": 1}, data)
        with self.assertRaisesRegex(StarterError, "через прокси"):
            self.starter("install", "", "ide", "1.2.4", digest)
        self.assertEqual(self.starter("list"), before)
        self.assertEqual([p.name for p in (self.root / "one-c/IDE").iterdir()], ["better-tools-ide-1.2.3"])

    def test_github_stops_answering(self):
        GitHub.answers["/rate_limit"] = (200, {"X-Silent": 1}, b"{}")
        with self.assertRaisesRegex(StarterError, "вовремя"):
            self.check(self.form(self.proxy()))

    def test_system_settings(self):
        server = self.proxy()
        address = "127.0.0.1:%d" % server.server_address[1]
        for name, value in (("https_proxy", "http://" + address), ("HTTPS_PROXY", address), ("all_proxy", "https://" + address)):
            with self.subTest(name), patch.dict(os.environ, {name: value}):
                server.seen.clear()
                self.check({"mode": "system"})
                self.assertEqual(server.seen, [("api.github.com:443", "")])

    @contextmanager
    def settings(self, proxy=None, script=None, detect=False):
        """The settings of Windows for this user, through the same function as in its own window."""
        class Value(ctypes.Union):
            _fields_ = [("number", ctypes.c_ulong), ("text", ctypes.c_wchar_p)]

        class Option(ctypes.Structure):
            _fields_ = [("name", ctypes.c_ulong), ("value", Value)]

        class List(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("connection", ctypes.c_wchar_p), ("count", ctypes.c_ulong),
                        ("error", ctypes.c_ulong), ("options", ctypes.POINTER(Option))]

        def save(flags, *texts):
            options = (Option * 4)(Option(1, Value(number=flags)), *(Option(n, Value(text=t)) for n, t in enumerate(texts, 2)))
            data = List(ctypes.sizeof(List), None, 4, 0, options)
            self.assertTrue(ctypes.WinDLL("wininet").InternetSetOptionW(None, 75, ctypes.byref(data), data.size))
        # 1 is a direct connection, 2 a proxy, 4 a script and 8 a search in the network, as in a new Windows.
        save(1 | 2 * bool(proxy) | 4 * bool(script) | 8 * detect, proxy, "*.test;<local>;github.com" if proxy else None, script)
        try:
            yield
        finally:
            save(1 | 8, None, None, None)

    @unittest.skipUnless(os.name == "nt", "The settings of Windows")
    def test_windows_settings(self):
        self.save({"mode": "system"})
        # The search in the network finds nothing here, but then Windows itself chooses the proxy.
        for detect in (False, True):
            server, digest = self.proxy(auth="ntlm", windows=True), self.publish()[1]
            address = "127.0.0.1:%d" % server.server_address[1]
            with self.subTest(detect=detect), self.direct("github.com"), \
                    self.settings(proxy=f"http=x.test:1;https={address}", detect=detect):
                self.assertIn("1.2.3", self.install(digest)["ide"])
                # Not for curl: the sign-in with NTLM and an exception for one name without the names below it.
                # These settings belong to the whole system: programs of Windows, such as Edge, come here too.
                self.assertEqual({host for host, _ in server.seen if "github" in host}, {"api.github.com:443"})
                self.assertEqual(set(users_for(server, "api.github.com:443")),
                                 {f"{os.environ['COMPUTERNAME']}\\{os.environ['USERNAME']}"})
                self.starter("remove", "1.2.3")
        # This setting means SOCKS4, and the proxy of the test does not know it. Only curl tries.
        address = "127.0.0.1:%d" % self.proxy(SocksProxy).server_address[1]
        with self.settings(proxy=f"socks={address}"), self.assertRaisesRegex(StarterError, r"\(curl 97\)"):
            self.check({"mode": "system"})

    @contextmanager
    def script(self, result):
        """Windows takes the proxy from a script. `result` is an expression in JavaScript."""
        text = f"function FindProxyForURL(url, host) {{ return {result}; }}".encode()

        class Script(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ns-proxy-autoconfig")
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)
            log_message = GitHub.log_message
        with self.serve(ThreadingHTTPServer, Script) as server, \
                self.settings(script="http://127.0.0.1:%d/proxy.pac" % server.server_address[1]):
            yield

    @unittest.skipUnless(os.name == "nt", "The library of Windows runs the script")
    def test_script(self):
        first, second = self.proxy(), self.proxy(auth="ntlm", windows=True)
        with self.script("host == 'github.com' ? 'PROXY 127.0.0.1:%d' : 'PROXY 127.0.0.1:%d'"
                         % (second.server_address[1], first.server_address[1])):
            self.assertIn("1.2.3", self.install(self.publish()[1])["ide"])
        # Other programs of Windows, such as Edge, use the script of the system too.
        for server, expected in ((first, "api.github.com:443"), (second, "github.com:443")):
            self.assertEqual({host for host, _ in server.seen if "github" in host}, {expected})
        self.assertEqual(users_for(second, "github.com:443"),
                         [f"{os.environ['COMPUTERNAME']}\\{os.environ['USERNAME']}"])

    @unittest.skipUnless(os.name == "nt", "The library of Windows runs the script")
    def test_script_without_http_proxy(self):
        port = self.proxy().server_address[1]
        # Windows would connect without a proxy, so a living server shows that the starter does not.
        with self.direct("api.github.com"):
            for result in ("SOCKS 127.0.0.1:1", "SOCKS5 127.0.0.1:1", f"SOCKS 127.0.0.1:1; PROXY 127.0.0.1:{port}"):
                with self.subTest(result), self.script(f"'{result}'"), self.assertRaisesRegex(StarterError, "Скрипт .* SOCKS"):
                    self.check({"mode": "system"})
            self.assertEqual(GitHub.requests, [])
            with self.script("'SOCKS5 127.0.0.1:1; DIRECT'"):
                self.check({"mode": "system"})
        with self.direct("api.github.com", alive=False):
            for result, message in (("DIRECT", "Проверьте сеть"), ("PROXY 127.0.0.1:1", "Прокси недоступен")):
                with self.subTest(result), self.script(f"'{result}'"), self.assertRaisesRegex(StarterError, message):
                    self.check({"mode": "system"})

    @unittest.skipUnless(os.name == "nt", "The accounts of Windows")
    def test_accounts_of_windows(self):
        computer = os.environ["COMPUTERNAME"]
        for auth in ("ntlm", "negotiate"):
            for login, password, name in ((USER, PASSWORD, USER), (f"{computer}\\{USER}", PASSWORD, USER),
                                          ("", "", os.environ["USERNAME"])):
                with self.subTest(auth=auth, login=login):
                    server = self.proxy(auth=auth, windows=True)
                    self.check(self.form(server, login=login, password=password))
                    self.assertEqual(server.users, [("api.github.com:443", f"{computer}\\{name}")])
        # One attempt for every way, the account must not be locked.
        for auth, login, refused, kinds in (
                ("negotiate ntlm digest basic", USER, 2, ["Negotiate", "NTLM"]),
                ("negotiate ntlm digest basic", "user", 2, ["Negotiate", "NTLM", "Digest"]),
                ("negotiate ntlm basic", USER, 2, ["Negotiate", "NTLM"]),
                ("negotiate basic", USER, 1, ["Negotiate", "Basic"]),
                ("digest basic", "user", 0, ["Digest", "Basic"]),
                ("negotiate digest basic", "user", 1, ["Negotiate", "Digest", "Basic"])):
            server = self.proxy(auth=auth, windows=True)
            with self.subTest(auth, login=login):
                with self.assertRaisesRegex(StarterError, "требует вход"):
                    self.check(self.form(server, login=login, password="wrong"))
                self.assertEqual(server.users, [("api.github.com:443", "0x8009030c")] * refused)
                # Negotiate and NTLM need two messages for one attempt.
                messages = [kind for kind in kinds for _ in range(2 if kind in ("Negotiate", "NTLM") else 1)]
                self.assertEqual([kind for _, kind in server.seen if kind], messages)
        # Without a login there is nothing for Basic, also when the proxy refuses the account of Windows.
        for auth in ("basic", "negotiate basic", "digest basic", "negotiate digest basic"):
            server = self.proxy(auth=auth)
            with self.subTest(auth):
                with self.assertRaisesRegex(StarterError, "требует вход"):
                    self.check(self.form(server))
                self.assertNotIn("Basic", [kind for _, kind in server.seen])

    @unittest.skipUnless(os.name == "nt", "The accounts of Windows")
    def test_account_is_not_for_servers(self):
        for way in ("NTLM", "Negotiate"):
            GitHub.answers["/rate_limit"] = (401, {"WWW-Authenticate": way}, b"")
            with self.subTest(way):
                with self.assertRaisesRegex(StarterError, "HTTP 401"):
                    self.check(self.form(self.proxy(auth="ntlm", windows=True)))
                with self.direct("api.github.com"), self.assertRaisesRegex(StarterError, "HTTP 401"):
                    self.check({"mode": "none"})
                server = self.proxy(auth="ntlm", windows=True)
                address = "127.0.0.1:%d" % server.server_address[1]
                for name, settings in (("proxy", self.settings(proxy=address)), ("search", self.settings(proxy=address, detect=True)),
                                       ("script", self.script(f"'PROXY {address}; DIRECT'")), ("no proxy", self.settings(detect=True)),
                                       ("direct script", self.script("'DIRECT'"))):
                    server.users.clear()
                    through = name in ("proxy", "search", "script")
                    with self.subTest(name), nullcontext() if through else self.direct("api.github.com"), settings:
                        with self.assertRaisesRegex(StarterError, "HTTP 401"):
                            self.check({"mode": "system"})
                        # The proxy has got the account, so the starter was ready to give it.
                        self.assertEqual(len(users_for(server, "api.github.com:443")), through)
        self.assertEqual(len(GitHub.requests), 14)
        self.assertFalse([headers for _, headers in GitHub.requests if "Authorization" in headers])

    def test_ntlm(self):
        if os.name != "nt":
            return super().test_ntlm()
        server = self.proxy(auth="ntlm")
        self.check(self.form(server, login=LOGIN, password=PASSWORD))
        self.assertEqual(server.users, [("api.github.com:443", "user")])
        # The same letters in the address of the system.
        server = self.proxy(auth="ntlm", windows=True)
        address = f"http://{quote(USER)}:{quote(PASSWORD)}@127.0.0.1:{server.server_address[1]}"
        with patch.dict(os.environ, https_proxy=address):
            self.check({"mode": "system"})
        self.assertEqual(server.users, [("api.github.com:443", f"{os.environ['COMPUTERNAME']}\\{USER}")])

    @contextmanager
    def direct(self, *hosts, alive=True):
        """Leads direct connections to the server of the test or nowhere."""
        port = self.github.server_address[1] if alive else 1
        if os.name != "nt":
            with patch.dict(os.environ, CONNECT=" ".join(f"--connect-to {host}:443:127.0.0.1:{port}" for host in hosts)):
                yield
            return
        file = Path(os.environ["SystemRoot"], "System32/drivers/etc/hosts")
        before = file.read_bytes()
        with self.serve(ThreadingHTTPServer, GitHub, self.context, 443) if alive else nullcontext():
            try:
                file.write_bytes(before + "".join(f"\r\n127.0.0.1 {host}" for host in hosts).encode())
                yield
            finally:
                file.write_bytes(before)

    def test_direct(self):
        hosts = "api.github.com", "github.com"
        with self.direct(*hosts), patch.dict(os.environ, ALL_PROXY="http://127.0.0.1:1"):
            self.check({"mode": "none"})
            self.save({"mode": "none"})
            self.assertIn("1.2.3", self.install(self.publish()[1])["ide"])
        with self.direct(*hosts, alive=False):
            with self.assertRaisesRegex(StarterError, "Проверьте сеть"):
                self.starter("catalog", "")
            # An exception for everything means that there is no proxy to blame.
            for variables in (dict(ALL_PROXY="http://127.0.0.1:1", NO_PROXY="*"), {}):
                with self.subTest(variables), patch.dict(os.environ, variables), self.assertRaisesRegex(StarterError, "Проверьте сеть"):
                    self.check({"mode": "system"})
        if os.name != "nt":
            self.assertEqual(self.log.read_text().splitlines()[:3], ["--disable", "--config", "-"])

    def test_exceptions_for_redirects(self):
        digest = self.publish()[1]
        # The second proxy refuses only after the redirect, and there curl stops at Negotiate.
        for auth, login, way in ((None, "", ""), ("negotiate digest", "user:secret@", "Digest")):
            server = self.proxy(auth=auth)
            address = f"http://{login}127.0.0.1:{server.server_address[1]}"
            with self.subTest(auth), self.direct("api.github.com"), patch.dict(
                    os.environ, no_proxy="api.github.com", https_proxy=address):
                self.assertIn("1.2.3", self.install(digest)["ide"])
                self.assertEqual(server.seen[-1], ("github.com:443", way))
                self.assertNotIn(("api.github.com:443", way), server.seen)
                self.starter("remove", "1.2.3")

    @unittest.skipIf(os.name == "nt", "Windows needs curl only for SOCKS")
    def test_without_curl(self):
        data, digest = self.publish()
        form = self.form(self.proxy())
        folder = self.root / "Пакеты"
        folder.mkdir()
        file = folder / f"better-tools-ide-1.2.3-{packages.TARGET}.zip"
        file.write_bytes(data)
        file.with_suffix(".zip.sha256").write_text(digest, "ascii")
        # A package and Python are here, but the starter must not look for their help.
        exe = self.root / "App/MacOS/starter"
        exe.parent.mkdir(parents=True)
        shutil.copy2(contract.EXE, exe)
        for app in ("MacOS/resources/app", "Resources/app"):
            (self.root / "App" / app).mkdir(parents=True, exist_ok=True)
        with patch.object(contract, "EXE", str(exe)), patch.dict(
                os.environ, PATH=str(self.root), ONEC_PYTHON=sys.executable, ONEC_NO_LSP="", ONEC_BSL_ANALYZER=""):
            for args in (["catalog", ""], ["install", "", "ide", "1.2.3", digest], ["proxyTest"],
                         ["analyzer", str(self.root), "--install"]):
                with self.subTest(args[0]), self.assertRaisesRegex(StarterError, "Не найдена программа curl"):
                    self.starter(*args, **form)
            self.assertIn("1.2.3", self.starter("install", str(folder), "ide", "1.2.3", digest)["ide"])

    def test_password_of_python(self):
        form = self.form(3128, "http", LOGIN, PASSWORD)
        temporary = proxy.save(form)["session"]
        shown = self.starter("proxy", session=PASSWORD)
        self.assertEqual((shown["secret"], shown["session"]), (not temporary, temporary))
        # An empty password keeps the saved one, so the starter has to read it.
        self.starter("proxySave", **{**form, "password": "", "session": PASSWORD if temporary else ""})
        proxy.session = PASSWORD if temporary else ""
        self.assertEqual(proxy.saved_password(proxy.load()), PASSWORD)

    def test_password_is_lost(self):
        form = self.form(3128, "http", LOGIN)
        # In Linux only Python reads the Secret Service. Elsewhere this secret is damaged.
        saved = {name: form[name] for name in ("mode", *proxy.FIELDS)}
        states = [dict(session=True)] + ([dict(secret="QlQx")] if sys.platform == "linux" else [])
        for state in states:
            with self.subTest(state):
                (proxy.profile() / "proxy.json").write_text(json.dumps({**saved, **state}), "utf8")
                self.assertEqual(self.show(), {**saved, "secret": False, "session": False, "reenter": True})
                with self.assertRaisesRegex(StarterError, "Введите"):
                    self.save(form)
                self.assertNotIn("reenter", self.save({**form, "password": PASSWORD}))

    @unittest.skipUnless(sys.platform == "linux", "Only there the starter cannot read the secret of the IDE")
    def test_secret_of_the_ide_stays(self):
        form = self.form(3128, "http", LOGIN)
        file = proxy.profile() / "proxy.json"
        for known, change, kept in (("", {}, True), (PASSWORD, {}, True), (PASSWORD, {"password": ""}, True),
                                    (PASSWORD, {"password": "new"}, False), ("", {"login": "other"}, False),
                                    ("", {"host": "other.test"}, False)):
            with self.subTest(known=bool(known), change=[*change]):
                file.write_text(json.dumps({**form, "secret": "QlQx", "session": bool(known)}), "utf8")
                shown = self.starter("proxySave", **{**form, "password": PASSWORD, **change, "session": known})
                self.assertEqual((shown["secret"], shown["session"], "reenter" in shown), (False, True, False))
                self.assertEqual((proxy.load().get("secret"), proxy.load()["session"]), ("QlQx" if kept else None, True))
        # After a restart the starter asks for the password although the IDE may read its own one.
        self.assertTrue(self.show()["reenter"])

    def python_archive(self, version, name=None):
        """A small copy of the release behind the saved proxy, with the same program layout."""
        target = {"win": "pc-windows-msvc", "linux": "unknown-linux-gnu", "mac": "apple-darwin"}[packages.SYSTEM]
        cpu = {"x64": "x86_64", "arm64": "aarch64"}[packages.ARCH]
        build = "20261215"
        url = (f"/astral-sh/python-build-standalone/releases/download/{build}/"
               f"cpython-{version}%2B{build}-{cpu}-{target}-install_only_stripped.tar.gz")
        self.program = "python/python.exe" if os.name == "nt" else "python/bin/python3"
        file = contract.program(self.root / "stub.exe", f"""import sys
sys.version_info = {tuple(map(int, version.split(".")))}
sys.executable = sys.argv[0]
exec(sys.argv[sys.argv.index("-c") + 1])
""")
        buffer = BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            archive.add(file, name or self.program)
            archive.add(file, "python/lib/sample.py")
        data = buffer.getvalue()
        os.environ["BT_TEST_PYTHON"] = f"{version} {len(data)} {sha256(data).hexdigest()}"
        GitHub.answers[url] = (200, {}, data)
        return url, data

    def python_profile(self):
        self.save(self.form(self.proxy()))
        self.enterContext(patch.dict(os.environ, PATH=str(self.root / "bin"), ONEC_PYTHON="", BT_TEST_PYTHON_DIRS=""))
        return self.root / "one-c/tools/python" / packages.TARGET

    def test_python_setup(self):
        parent = self.python_profile()
        url, data = self.python_archive("3.14.1")
        state = self.starter("python", str(self.root))
        self.assertEqual(state["install"], dict(version="3.14.1", size=len(data)))
        self.assertEqual(GitHub.requests, [])
        install = ("pythonInstall", str(self.root))
        for answer, message in (((200, {}, data[:-1] + b"?"), "SHA-256"), ((200, {}, data + b"?"), "SHA-256"),
                                ((200, {"X-Broken": 1}, data), "GitHub недоступен"), ((404, {}, b""), "HTTP 404"),
                                ((429, {}, b""), "установите Python вручную"),
                                ((200, {"X-Silent": 1}, data), "^Установка отменена")):
            GitHub.answers[url] = answer
            events, code, error, seconds = self.watch(*install, cancel=lambda e: "X-Silent" in answer[1])
            with self.subTest(message):
                self.assertEqual(code, 1, events)
                self.assertRegex(error, message)
                self.assertNotIn("Из папки", error)
                self.assertLess(seconds or 0, 5)
                self.assertFalse(parent.exists())
        GitHub.answers[url] = (200, {}, data)
        events, code, error, _ = self.watch(*install)
        self.assertEqual((code, error), (0, ""))
        self.assertIn(dict(step="Скачиваем Python…", done=len(data), total=len(data)), events)
        self.assertFalse(events[-1]["cancel"])
        current = parent / "current"
        program = parent / current.read_text() / self.program
        self.assertTrue(program.is_file())
        GitHub.requests.clear()
        self.assertEqual(self.starter(*install)["status"], "3.14.1")
        other = contract.fake_python(self.root / "bin" / contract.PythonForIde.NAME, (3, 11, 5))
        self.assertEqual(self.starter(*install)["note"], str(other))
        self.assertEqual(GitHub.requests, [])

    def test_python_setup_beside_another(self):
        parent = self.python_profile()
        self.python_archive("3.14.1")
        old = self.root / "bin" / ("python.exe" if os.name == "nt" else "python3")
        for code in ("import sys\nsys.exit(2)", None):
            with self.subTest(code):
                if code:
                    contract.program(old, code)
                else:
                    contract.fake_python(old, (3, 9, 13))
                before = old.read_bytes()
                state = self.starter("pythonInstall", str(self.root))
                self.assertEqual(state["status"], "3.14.1")
                self.assertTrue(Path(state["note"]).is_relative_to(parent))
                self.assertEqual(old.read_bytes(), before)
                self.assertEqual(self.starter("python", str(self.root)), state)
                parent.rename(parent.with_name("installed-" + str(bool(code))))

    def test_python_cleanup(self):
        parent = self.python_profile()
        self.python_archive("3.13.1")
        install = ("pythonInstall", str(self.root))
        self.starter(*install)
        current = parent / "current"
        old = parent / current.read_text()
        busy = parent / "3.12.1-20251201-xyz123"
        shutil.copytree(old, busy)
        exe = busy / self.program
        if os.name == "nt":
            contract.program(exe, "import sys\nprint('ready', flush=True)\nsys.stdin.read()")
        else:
            # An executable script would keep only the system interpreter busy.
            shutil.copy("/bin/sleep", exe)
        interrupted = parent / "3.14.1-20261215-abc123"
        (interrupted / "python").mkdir(parents=True)
        (interrupted / "python/partial").touch()
        foreign = parent / "3.14.1-20261215-abc124"
        foreign.mkdir()
        (foreign / "mine").touch()
        outside = self.root / "outside"
        (outside / "python").mkdir(parents=True)
        contract.link(parent / "3.14.1-20261215-abc125", outside)
        self.python_archive("3.14.1")
        with subprocess.Popen([exe, "60"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            try:
                if os.name == "nt":
                    self.assertEqual(process.stdout.readline().strip(), b"ready")
                self.starter(*install)
                self.assertIsNone(process.poll())
                self.assertTrue(exe.is_file())
                self.assertFalse(interrupted.exists())
                self.assertEqual(old.exists(), sys.platform == "darwin")
            finally:
                if os.name == "nt":
                    process.stdin.close()
                else:
                    process.terminate()
                process.wait(timeout=10)
        self.python_archive("3.14.2")
        self.starter(*install)
        self.assertFalse(busy.exists())
        self.assertFalse(old.exists())
        self.assertTrue((outside / "python").is_dir())
        self.assertTrue((foreign / "mine").is_file())

    def test_python_publication_error(self):
        parent = self.python_profile()
        self.python_archive("3.14.1")
        (parent / "current").mkdir(parents=True)
        with self.assertRaisesRegex(StarterError, "Не удалось сохранить .*current"):
            self.starter("pythonInstall", str(self.root))
        self.assertEqual(list(parent.iterdir()), [parent / "current"])

    def test_python_update(self):
        parent = self.python_profile()
        current = parent / "current"
        install = ("pythonInstall", str(self.root))
        self.python_archive("3.13.1")
        self.starter(*install)
        old = parent / current.read_text()
        cache = old / "python/lib/__pycache__"
        cache.mkdir()
        (cache / "sample.cpython-313.pyc").touch()
        for name, error in (("python/../../outside", "распаковать"), ("python/other", "не запускается")):
            self.python_archive("3.14.1", name)
            with self.assertRaisesRegex(StarterError, error) as failure:
                self.starter(*install)
            message = str(failure.exception)
            self.assertNotIn("Python.:", message)
            if name == "python/other":
                self.assertIn("Скачанный Python не запускается", message)
                self.assertNotIn(str(parent), message)
            self.assertEqual(set(parent.iterdir()), {old, current})
            self.assertEqual(self.starter("python", str(self.root))["status"], "3.13.1")
        self.python_archive("3.14.1")
        self.assertEqual(self.starter("python", str(self.root))["install"]["version"], "3.14.1")
        self.assertEqual(self.starter(*install)["status"], "3.14.1")
        self.assertEqual(old.exists(), sys.platform == "darwin")
        file = parent / current.read_text() / "user.txt"
        file.write_bytes(b"mine")
        self.python_archive("3.14.2")
        self.assertEqual(self.starter(*install)["status"], "3.14.2")
        self.assertFalse(old.exists())
        self.assertEqual(file.read_bytes(), b"mine")
        self.python_archive("3.14.1")
        self.assertNotIn("install", self.starter(*install))


if __name__ == "__main__":
    unittest.main()
