"""Outgoing HTTPS transport for the workspace's ordinary stdio MCP adapter."""
import base64
from collections import deque
from datetime import datetime
import http.client
import json
import os
from pathlib import Path
import queue
import re
import shutil
import secrets
import ssl
import subprocess
import threading
import time
from urllib.parse import urlsplit

from reader_processes import start_service, stop_service
from workspace_mcp import client_config


LIMIT = 32 * 1024 * 1024


def endpoint(address):
    if not isinstance(address, str) or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/?", address):
        raise ValueError("Укажите HTTPS-адрес прокси без пути и пароля.")
    url = urlsplit(address)
    if url.port == 0:
        raise ValueError("Недопустимый порт HTTPS.")
    return url.hostname, url.port or 443


class Connection:
    def __init__(self, body, server):
        self.address = body.get("address")
        self.host, self.port = endpoint(self.address)
        self.token = body.get("token")
        if not isinstance(self.token, str) or not re.fullmatch("[0-9a-f]{64}", self.token):
            raise ValueError("Неверный формат ключа Better Tools.")
        ca = body.get("ca")
        if ca and (not isinstance(ca, str) or not Path(ca).is_absolute() or not Path(ca).is_file()):
            raise ValueError("Укажите полный путь к сертификату УЦ в формате PEM.")
        try:
            certificate = body.get("certificate")
            if certificate:
                if ca or not isinstance(certificate, str) or len(certificate) > 16384:
                    raise ValueError
                der = base64.b64decode(certificate, validate=True)
                if not der:
                    raise ValueError
                self.tls = ssl.create_default_context(cadata=der)
            else:
                self.tls = ssl.create_default_context(cafile=ca or None)
        except (OSError, ValueError):
            raise ValueError("Проверьте сертификат УЦ в формате PEM.") from None
        self.full = body.get("full") is True
        self.stop = threading.Event()
        self.status = "connecting"
        self.last_poll = None
        self.recent = deque(maxlen=1024)
        self.adapter_lock = threading.Lock()
        self.peer = server.proxy.peer
        node = os.environ.get("ONEC_NODE") or shutil.which("node")
        if not node:
            raise ValueError("Для подключения MCP нужен Node.js.")
        root = Path(server.workspace.state["workspacePath"])
        args = client_config(root, server.server_port)["mcpServers"]["better-tools"]["args"]
        args.append("--proxy-full" if self.full else "--proxy-metadata")
        self.command = [node, *args]
        self.start_adapter()
        threading.Thread(target=self.run, daemon=True).start()

    def start_adapter(self):
        self.process = start_service(self.command, env=dict(os.environ, ELECTRON_RUN_AS_NODE="1"),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        # A late answer or EOF from the previous adapter must never enter the new queue.
        self.responses = queue.Queue()
        threading.Thread(target=self.receive, args=(self.process.stdout, self.responses), daemon=True).start()

    @staticmethod
    def receive(stream, responses):
        try:
            with stream:
                for line in stream:
                    response = json.loads(line)
                    if "id" in response:
                        responses.put(response)
        finally:
            responses.put(None)

    def restart_adapter(self):
        with self.adapter_lock:
            stop_service(self.process)
            if not self.stop.is_set():
                self.start_adapter()

    def exchange(self, route, data=None):
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=8, context=self.tls)
        try:
            headers = {"Authorization": "Bearer " + self.token, "X-BT-Peer": self.peer,
                       "Content-Type": "application/json"}
            payload = json.dumps(data, ensure_ascii=False).encode() if data else None
            conn.request("POST" if data else "GET", "/bt/" + route, payload, headers)
            reply = conn.getresponse()
            raw = reply.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise ValueError
            return reply.status, json.loads(raw) if raw and reply.status == 200 else None
        finally:
            conn.close()

    def invoke(self, command):
        key = command["id"]
        if not re.fullmatch("[0-9a-f]{32}", key) or key in self.recent:
            raise ValueError
        self.recent.append(key)
        message = command["message"]
        timeout = min(float(command["remaining"]), 600)
        if timeout <= 0 or self.stop.is_set():
            return None
        self.status = "busy"
        self.process.stdin.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
        self.process.stdin.flush()
        if "id" not in message:
            return dict(id=key, answer={})
        end = time.monotonic() + timeout
        while not self.stop.is_set():
            response = self.responses.get(timeout=max(0, end - time.monotonic()))
            if response is None:
                raise BrokenPipeError
            if response.get("id") == message["id"]:
                return dict(id=key, answer=response)

    def run(self):
        answer = None
        try:
            while not self.stop.is_set():
                if self.process.poll() is not None:
                    self.status = "adapter"
                    break
                try:
                    code, command = self.exchange("result" if answer else "poll", answer)
                    if self.stop.is_set():
                        break
                    if code in (401, 403):
                        self.status = "unauthorized" if code == 401 else "occupied"
                        break
                    if answer and code in (200, 409):
                        answer = None
                        continue
                    if answer or code not in (200, 204):
                        self.status = "protocol"
                        break
                    self.last_poll = datetime.now().isoformat(timespec="seconds")
                    self.status = "connected"
                    if code == 200:
                        answer = self.invoke(command)
                    else:
                        self.stop.wait(.5)
                    continue
                except queue.Empty:
                    self.status = "timeout"
                    try:
                        self.restart_adapter()
                    except OSError:
                        self.status = "adapter"
                        break
                    continue
                except ssl.SSLError:
                    self.status = "certificate"
                except (OSError, http.client.HTTPException):
                    self.status = "network"
                except (ValueError, TypeError, KeyError, RecursionError):
                    self.status = "protocol"
                    break
                self.stop.wait(3)
        finally:
            self.stop.set()
            self.token = ""
            stop_service(self.process)

    def close(self):
        self.stop.set()
        with self.adapter_lock:
            stop_service(self.process)


class Proxy:
    def __init__(self):
        self.peer = secrets.token_hex(32)
        self.lock = threading.Lock()
        self.connection = None

    def control(self, body, server):
        with self.lock:
            op = body.get("op")
            if op == "start":
                if self.connection and not self.connection.stop.is_set():
                    raise ValueError("Подключение уже запущено.")
                self.connection = Connection(body, server)
            elif op == "stop":
                if self.connection:
                    self.connection.close()
                    self.connection = None
            elif op != "status":
                raise ValueError("Неизвестная операция.")
            c = self.connection
            if not c:
                return dict(running=False, status="stopped")
            return dict(running=not c.stop.is_set(), status=c.status, address=c.address,
                        full=c.full, lastPoll=c.last_poll)

    def close(self):
        self.control({"op": "stop"}, None)
