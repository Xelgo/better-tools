"""Better Tools MCP relay. Python 3.11+, standard library only."""
from dataclasses import dataclass, field
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
import re
import secrets
import ssl
import threading
import time
from urllib.parse import urlsplit


LIMIT = 32 * 1024 * 1024


@dataclass
class Call:
    message: dict
    deadline: float
    ready: threading.Event = field(default_factory=threading.Event)
    issued: bool = False
    answer: dict | None = None


class Channel:
    def __init__(self, timeout=120):
        self.lock = threading.RLock()
        self.pending = {}
        self.timeout = timeout
        self.rotate()

    def rotate(self, issue=True):
        with self.lock:
            self.local = secrets.token_hex(32) if issue else None
            self.remote = secrets.token_hex(32) if issue else None
            self.peer = None
            self.last_poll = self.seen = None
            self.error = ""
            for call in self.pending.values():
                call.ready.set()
            self.pending.clear()

    def connected(self):
        return self.seen is not None and time.monotonic() - self.seen < 12

    def status(self):
        with self.lock:
            return dict(connected=self.connected(), lastPoll=self.last_poll, pending=len(self.pending),
                        error=self.error, paired=bool(self.peer))

    def allowed(self, token, local):
        expected = self.local if local else self.remote
        return bool(expected and secrets.compare_digest(token, ("Bearer " + expected).encode()))

    def request(self, token, message):
        key = secrets.token_hex(16)
        with self.lock:
            if not self.allowed(token, True):
                return 401, None
            if not self.connected():
                return 503, {"error": "Нет опросов от Better Tools"}
            if len(self.pending) >= 32:
                return 429, None
            call = Call(message, time.monotonic() + self.timeout)
            self.pending[key] = call
        call.ready.wait(self.timeout)
        with self.lock:
            self.pending.pop(key, None)
            if not self.allowed(token, True):
                return 401, None
            if call.answer is None:
                return 504, {"error": "Нет ответа от Better Tools. Проверьте состояние операции перед повтором."}
            return (200, call.answer) if "id" in message else (202, None)

    def exchange(self, token, peer, route, body):
        with self.lock:
            if not self.allowed(token, False):
                self.error = "Неверный ключ Better Tools"
                return 401, None
            if not re.fullmatch("[0-9a-f]{64}", peer):
                return 400, None
            if self.peer and self.peer != peer:
                return 403, None
            if route == "/bt/status":
                return 200, self.status()
            if route == "/bt/result":
                key = body.get("id")
                call = self.pending.get(key) if isinstance(key, str) else None
                if not call or not call.issued or call.deadline <= time.monotonic():
                    return 409, None
                answer = body.get("answer")
                if not isinstance(answer, dict) or answer.get("id") != call.message.get("id"):
                    return 400, None
                self.pending.pop(key)
                call.answer = answer
                call.ready.set()
                return 200, {"accepted": True}
            self.peer = peer
            self.last_poll = datetime.now().isoformat(timespec="seconds")
            self.seen = time.monotonic()
            self.error = ""
            for key, call in self.pending.items():
                if not call.issued and call.deadline > self.seen:
                    call.issued = True
                    return 200, dict(id=key, message=call.message, remaining=call.deadline - self.seen)
            return 204, None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=None):
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else b""
        self.send_response_only(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("Content-Type", "application/json")
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        channel = self.server.channel
        local = self.server.tls is None
        if local:
            if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                    or "Origin" in self.headers or self.path != "/mcp"):
                return self.reply(403)
            if self.command != "POST":
                return self.reply(405)
        elif self.command == "GET" and self.path == "/health":
            return self.reply(200, {"service": "better-tools-proxy"})
        elif (self.command, self.path) not in (("GET", "/bt/poll"), ("GET", "/bt/status"), ("POST", "/bt/result")):
            return self.reply(404)
        token = self.headers.get("Authorization", "").encode()
        with channel.lock:
            authorized = channel.allowed(token, local)
            if not authorized and not local:
                channel.error = "Неверный ключ Better Tools"
        if not authorized:
            return self.reply(401)
        body = None
        if self.command == "POST":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= LIMIT or "Transfer-Encoding" in self.headers:
                    return self.reply(413)
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    return self.reply(400)
            except (ValueError, RecursionError):
                return self.reply(400)
        if local:
            if body.get("jsonrpc") != "2.0" or not isinstance(body.get("method"), str):
                return self.reply(400)
            self.reply(*channel.request(token, body))
        else:
            self.reply(*channel.exchange(token, self.headers.get("X-BT-Peer", ""), self.path, body))

    do_GET = do_POST = dispatch


class Listener(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def __init__(self, address, channel, tls=None):
        self.channel = channel
        self.tls = tls
        self.slots = threading.BoundedSemaphore(40)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(False):
            return self.shutdown_request(request)
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(10)
            with self.tls.wrap_socket(request, server_side=True) if self.tls else request as stream:
                self.finish_request(stream, client_address)
        except OSError:
            pass
        finally:
            request.close()
            self.slots.release()

    def handle_error(self, request, client_address):
        pass


class Relay:
    def __init__(self, address, bind, cert, key, local_port, timeout=120):
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", address):
            raise ValueError("Требуется HTTPS-адрес без пути, например https://example.invalid:9443")
        port = urlsplit(address).port
        if port == 0 or not 0 <= local_port <= 65535:
            raise ValueError("Проверьте номера портов.")
        self.address = address
        self.channel = Channel(timeout)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key, password=lambda: b"")
        self.remote = Listener((str(ipaddress.IPv4Address(bind)), port or 443), self.channel, context)
        try:
            self.local = Listener(("127.0.0.1", local_port), self.channel)
        except Exception:
            self.remote.server_close()
            raise
        self.url = f"http://127.0.0.1:{self.local.server_port}/mcp"
        for server in (self.remote, self.local):
            threading.Thread(target=server.serve_forever, args=(.1,), daemon=True).start()

    def close(self):
        self.channel.rotate(False)
        for server in (self.local, self.remote):
            server.shutdown()
            server.server_close()


def main():
    import tkinter as tk
    from tkinter import ttk, filedialog

    root = tk.Tk()
    root.title("Better Tools · MCP Proxy")
    panel = ttk.Frame(root, padding=18)
    panel.grid(sticky="nsew")
    root.columnconfigure(0, weight=1)
    panel.columnconfigure(1, weight=1)
    relay = None
    fields = []
    for i, (title, default) in enumerate([
        ("HTTPS для Better Tools", "https://localhost:9443"),
        ("Локальный IPv4 для HTTPS", "127.0.0.1"),
        ("Сертификат PEM", ""), ("Закрытый ключ PEM", ""), ("Порт MCP для Codex", "19444")
    ]):
        ttk.Label(panel, text=title).grid(row=i, column=0, sticky="w", padx=(0, 10))
        entry = ttk.Entry(panel, width=48)
        entry.insert(0, default)
        entry.grid(row=i, column=1, sticky="ew", pady=4)
        fields.append(entry)
        if i in (2, 3):
            def choose(e=entry):
                if not relay and (path := filedialog.askopenfilename()):
                    e.delete(0, "end")
                    e.insert(0, path)
            ttk.Button(panel, text="…", width=4, command=choose).grid(row=i, column=2)
    state, notice = tk.StringVar(), tk.StringVar()
    ttk.Label(panel, textvariable=state, justify="left").grid(row=5, columnspan=3, sticky="w", pady=12)
    actions = ttk.Frame(panel)
    actions.grid(row=6, columnspan=3, sticky="w")
    keys = ttk.Frame(panel)
    keys.grid(row=7, columnspan=3, sticky="w", pady=8)
    ttk.Label(panel, textvariable=notice, wraplength=540).grid(row=8, columnspan=3, sticky="w")

    def update():
        if relay:
            info = relay.channel.status()
            status = "Better Tools на связи" if info["connected"] else "Нет опросов Better Tools"
            if not relay.channel.remote:
                status = "Ключи отозваны"
            state.set(f"MCP · {relay.url}\n{status} · Ожидают ответа {info['pending']}\n"
                      f"Последний опрос · {info['lastPoll'] or '—'}   {info['error']}")
        else:
            state.set("Прокси остановлен")
        root.after(500, update)

    def toggle():
        nonlocal relay
        notice.set("")
        if relay:
            relay.close()
            relay = None
        else:
            address, bind, cert, key, port = [e.get().strip() for e in fields]
            try:
                relay = Relay(address, bind, cert, key, int(port))
            except (ValueError, OverflowError):
                notice.set("Укажите HTTPS-адрес без пути, IPv4 и корректные порты.")
            except (ssl.SSLError, FileNotFoundError, IsADirectoryError):
                notice.set("Проверьте сертификат и соответствующий ключ PEM без пароля.")
            except OSError:
                notice.set("Проверьте доступ к файлам, локальный IP и занятость портов.")
        start.configure(text="Остановить" if relay else "Запустить")
        for e in fields:
            e.configure(state="readonly" if relay else "normal")
        for button in [*keys.winfo_children(), rotate, revoke]:
            button.configure(state="normal" if relay else "disabled")

    def replace(issue):
        relay.channel.rotate(issue)
        notice.set("Оба ключа заменены. Обновите подключения." if issue else "Оба ключа отозваны.")

    def copy(local):
        value = relay.channel.local if local else relay.channel.remote
        if value:
            root.clipboard_clear()
            root.clipboard_append(value)
            notice.set("Ключ скопирован. Очистите буфер обмена после настройки.")

    start = ttk.Button(actions, text="Запустить", command=toggle)
    rotate = ttk.Button(actions, text="Заменить ключи", command=lambda: replace(True), state="disabled")
    revoke = ttk.Button(actions, text="Отозвать", command=lambda: replace(False), state="disabled")
    for button in (start, rotate, revoke):
        button.pack(side="left", padx=(0, 6))
    for local, title in [(True, "Копировать ключ Codex"), (False, "Копировать ключ Better Tools")]:
        ttk.Button(keys, text=title, command=lambda flag=local: copy(flag), state="disabled").pack(side="left", padx=(0, 6))
    update()
    try:
        root.mainloop()
    finally:
        if relay:
            relay.close()


if __name__ == "__main__":
    main()
